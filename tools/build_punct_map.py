# -*- coding: utf-8 -*-
"""
build_punct_map.py  (会话21)

生成中文标点 → LT.BIN 符号区字形 index 的对照表 punct_map.json。

背景：
  glyph_map_full.json 的符号区 index 0..145 即完整 JIS X 0208 第1-2区符号集
  （日文/全角标点 + 数学/制表符号）。中文标点的字形几乎全部是它的子集。

策略（每个中文标点分三类）：
  exact  —— 中文常用码点 == 符号区某 index 的码点 → 直接复用，字库不动。
  subst  —— 字形相同但中文惯用码点与符号区码点不同（如破折号 U+2014 vs 字库 U+2015，
            间隔号 U+00B7 vs 字库 U+30FB）→ 映射到同形 index，字库不动。
  miss   —— 符号区无同形 → 需新造字形（理论上不应出现；若出现需在 build_alloc 走 C_new）。

输出 punct_map.json：{ "中文标点": index, ... }（exact+subst 合并，供 sc_bin_writer/build_alloc 直接查）。
另打印分类报告 + 对开头测试文本做覆盖自检。
"""
import json, os, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from bundle_paths import data_path
MAP_PATH = data_path("glyph_map_full.json")
OUT_PATH = data_path("punct_map.json")

# 中文（简体）排版常用标点。第三列为说明；第二列为该标点在中文文本里的惯用 Unicode 码点。
CN_PUNCT = [
    ("。", 0x3002, "句号"),
    ("，", 0xFF0C, "逗号(全角)"),
    ("、", 0x3001, "顿号"),
    ("！", 0xFF01, "叹号"),
    ("？", 0xFF1F, "问号"),
    ("：", 0xFF1A, "冒号"),
    ("；", 0xFF1B, "分号"),
    ("“", 0x201C, "左双引号"),
    ("”", 0x201D, "右双引号"),
    ("‘", 0x2018, "左单引号"),
    ("’", 0x2019, "右单引号"),
    ("（", 0xFF08, "左圆括号(全角)"),
    ("）", 0xFF09, "右圆括号(全角)"),
    ("《", 0x300A, "左书名号"),
    ("》", 0x300B, "右书名号"),
    ("〈", 0x3008, "左单书名号"),
    ("〉", 0x3009, "右单书名号"),
    ("【", 0x3010, "左方头括号"),
    ("】", 0x3011, "右方头括号"),
    ("「", 0x300C, "左引号(日式/竖排)"),
    ("」", 0x300D, "右引号(日式/竖排)"),
    ("『", 0x300E, "左双引号(日式)"),
    ("』", 0x300F, "右双引号(日式)"),
    ("…", 0x2026, "省略号单元(中文写两个 ……)"),
    ("—", 0x2014, "破折号单元(中文写两个 ——)"),
    ("·", 0x00B7, "间隔号"),
    ("～", 0x301C, "波浪号"),
    ("／", 0xFF0F, "斜线(全角)"),
    ("＆", 0xFF06, "和号(全角)"),
    ("％", 0xFF05, "百分号(全角)"),
]

# 同形替换表：中文惯用码点 -> 字库符号区实际码点（字形相同，仅 Unicode 编码不同）。
SUBST = {
    0x2014: 0x2015,  # 破折号 EM DASH  -> 字库 HORIZONTAL BAR ―
    0x00B7: 0x30FB,  # 间隔号 MIDDLE DOT -> 字库 KATAKANA MIDDLE DOT ・
}

def main():
    gm = json.load(open(MAP_PATH, "r", encoding="utf-8"))
    # 码点 -> index（仅符号区 0..145）
    cp2idx = {}
    for i in range(0, 146):
        c = gm.get(str(i))
        if c:
            cp2idx[ord(c)] = i

    punct_map = {}
    rows = []  # (char, cp, kind, index, note)
    for ch, cp, desc in CN_PUNCT:
        if cp in cp2idx:
            idx = cp2idx[cp]
            rows.append((ch, cp, "exact", idx, desc))
            punct_map[ch] = idx
        elif cp in SUBST and SUBST[cp] in cp2idx:
            idx = cp2idx[SUBST[cp]]
            rows.append((ch, cp, "subst", idx,
                         "%s ←同形 U+%04X" % (desc, SUBST[cp])))
            punct_map[ch] = idx
        else:
            rows.append((ch, cp, "MISS", -1, desc + " 【符号区无同形，需新造】"))

    json.dump(punct_map, open(OUT_PATH, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # 报告（写文件，避免 Windows GBK 终端乱码）
    rep = []
    n_exact = sum(1 for r in rows if r[2] == "exact")
    n_subst = sum(1 for r in rows if r[2] == "subst")
    n_miss = sum(1 for r in rows if r[2] == "MISS")
    rep.append("中文标点对照表  exact=%d  subst=%d  MISS=%d  total=%d"
               % (n_exact, n_subst, n_miss, len(rows)))
    rep.append("char  U+cp    kind   index  note")
    for ch, cp, kind, idx, note in rows:
        rep.append("%s   U+%04X  %-5s  %4d   %s" % (ch, cp, kind, idx, note))

    # 覆盖自检：开头测试文本里出现的标点都应可解析
    TEST = (
        "切り抜かれた空を見る。\n"
        "扉を開けて最初に目に入るものは。\n"
        "それはいつも、切り抜かれた空だった。\n"
        "白い壁とカーテンと飾り気のないイス。\n"
        "決められた位置にあるキャビネットと小さな花瓶。\n"
        "いつ来ても生けられている名前も知らない花。\n"
        "そして、部屋の主であるベッドに横たわる彼女。"
    )
    JP_PUNCT = set("。、！？：；（）「」『』【】《》〈〉……———／・～")
    seen = sorted({c for c in TEST if c in JP_PUNCT})
    rep.append("\n测试文本中的标点: " + " ".join(seen))
    for c in seen:
        rep.append("  %s -> %s" % (c, punct_map.get(c, "未覆盖!")))

    open(data_path("_punct_map_report.txt"), "w",
         encoding="utf-8").write("\n".join(rep))
    print("wrote punct_map.json (%d entries) + _punct_map_report.txt"
          % len(punct_map))
    print("exact=%d subst=%d MISS=%d" % (n_exact, n_subst, n_miss))

if __name__ == "__main__":
    main()
