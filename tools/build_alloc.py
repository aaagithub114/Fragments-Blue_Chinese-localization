# -*- coding: utf-8 -*-
"""
build_alloc.py — 中文字集分析 + 槽分配（阶段②）

输入：translation*.json（{id: 中文text}，text 内可含 \n）
     glyph_map_full.json（{index: char} 校正映射）+ 脚本内 TAIL_MAP
     sc_text_export_v2.json（取 raw_int16 统计全脚本"已用槽集"）
输出：alloc.json     {char: index}   覆盖 C_reuse(复用现有同形字形) + C_new(新分配空槽)
     new_glyphs.json [[index, char], ...]  需用中文字体渲染并注入的新字形

分类逻辑：
  C_reuse：char 已在字库(同形 JP 汉字/符号) → 直接用其现有 index，字库不改。
  C_new  ：字库无此形(简体专有字/中文标点等) → 分配一个**真正未使用**的空槽。
           空槽 = {0..3498} − 全脚本已用槽。
           ★ 为何要"真正未使用"：小样是中日混排，其余记录仍显示日文；
             若复用假名/在用汉字槽，会连带改坏其它日文记录。全量翻译时此约束更保守、仍安全。

用法：
  python build_alloc.py translation_sample.json
  python build_alloc.py translation_sample.json --out-alloc alloc.json --out-new new_glyphs.json
"""
import json, io, sys, argparse
from bundle_paths import data_path
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

MAPPATH = data_path("glyph_map_full.json")
EXPORT = data_path("sc_text_export_v2.json")
PUNCTMAP = data_path("punct_map.json")
MAX_INDEX = 3498   # 渲染器有效 index 0..3498

TAIL_MAP = {3456:"—",3457:"箋",3458:"筐",3459:"綺",3460:"蛛",3461:"墟",3462:"軋",3463:"嘲",3464:"曖",3465:"眩",3466:"柩",3467:"埃",3468:"鬱",3469:"拗",3470:"囁",3471:"踵",3472:"籠",3473:"几",3474:"憑",3475:"謳",3476:"辣",3477:"嗚",3478:"焉",3479:"滲",3480:"津",3481:"遏",3482:"彷",3483:"佛",3484:"挪",3485:"揄",3486:"慎",3487:"嗅",3488:"丼",3489:"瞞",3490:"磔",3491:"峙",3492:"儚",3493:"遽",3494:"茫",3495:"枷",3496:"噪",3497:"踪",3498:"杞"}


def load_reverse_map():
    """char -> 最小 index。合并 glyph_map_full + TAIL_MAP。"""
    m = json.load(open(MAPPATH, encoding='utf-8'))
    idx2char = {int(k): v for k, v in m.items()}
    idx2char.update(TAIL_MAP)
    rev = {}
    for idx, ch in sorted(idx2char.items()):
        if ch in (None, "", "　"):       # 跳过全角空格/空
            continue
        if ch not in rev:
            rev[ch] = idx                # 第一个(最小)index 优先
    # 并入中文标点对照表(会话21)：把中文惯用码点(— · 等字库无的)映到符号区同形 index，
    # 否则会被误判为 C_new 去新造一个重复标点字形。
    try:
        pm = json.load(open(PUNCTMAP, encoding='utf-8'))
        for ch, idx in pm.items():
            rev.setdefault(ch, idx)
    except FileNotFoundError:
        pass
    return rev, idx2char


def used_slots():
    """全脚本已用字形槽集合（raw_int16 中 0..MAX_INDEX 的值）。"""
    data = json.load(open(EXPORT, encoding='utf-8'))
    used = set()
    for r in data:
        for v in r.get("raw_int16", []):
            if 0 <= v <= MAX_INDEX:
                used.add(v)
    return used


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("translation")
    ap.add_argument("--out-alloc", default=data_path("alloc.json"))
    ap.add_argument("--out-new", default=data_path("new_glyphs.json"))
    ap.add_argument("--no-reserve-zero", dest="reserve_zero", action="store_false",
                    default=True,
                    help="允许把 index 0 分配给中文字（默认禁止，见 pool 注释）")
    ap.add_argument("--elf", default=None,
                    help="ELF 翻译文件（列表格式），扫描其字符纳入分配")
    ap.add_argument("--verbose", action="store_true",
                    help="输出完整字符表和复用抽查（默认仅输出汇总）")
    args = ap.parse_args()

    trans = json.load(open(args.translation, encoding='utf-8'))
    rev, idx2char = load_reverse_map()
    used = used_slots()

    # 唯一中文字集（去掉 \n 和说明键）
    chars = set()
    for k, v in trans.items():
        if k.startswith("_"):
            continue
        for ch in v:
            if ch != "\n":
                chars.add(ch)

    # 并入 ELF 译文中的字符（避免 ELF 独有字漏分配）
    if args.elf:
        elf_data = json.load(open(args.elf, encoding='utf-8'))
        if isinstance(elf_data, list):
            for item in elf_data:
                for line in item.get("cn", []):
                    for ch in line:
                        if ch != "\n":
                            chars.add(ch)
        elif isinstance(elf_data, dict):
            for k, v in elf_data.items():
                if k.startswith("_"):
                    continue
                for ch in str(v):
                    if ch != "\n":
                        chars.add(ch)

    # ── 第1遍：分出 C_reuse / C_new，收集 reuse 占用的 index ──
    reuse_list, new_list = [], []
    reuse_idx = set()
    for ch in sorted(chars):
        if ch in rev:
            reuse_list.append(ch)
            reuse_idx.add(rev[ch])
        else:
            new_list.append(ch)

    # 空槽池：真正未使用的槽，全量中文翻译后所有非脚本槽可安全回收。
    # 优先级：汉字区(491..3455) > 尾段(3456..3498) > 假名区(208..490) > 符号区(0..207)。
    # ★ 须排除 reuse_idx：C_reuse 字形已有 index，C_new 不能分配到同一 index。
    # 🔴 index 0 必须硬排除：回写器用它做等 token 补白（sc_bin_writer/choices_writer 的
    #    SPACE=0），槽 0 一旦被写入字模，全部补白位会渲染成那个字。会话33 实测 v9 的
    #    LT 槽0=孪，导致选项行尾出现 5/2/4 个「孪」。仅靠 used 集合排除不可靠——那取决
    #    于 export 是否恰好含 index 0。
    reserved = {0} if args.reserve_zero else set()

    def pool(lo, hi):
        return [i for i in range(lo, hi + 1)
                if i not in used and i not in reuse_idx and i not in reserved]
    free = pool(491, 3455) + pool(3456, 3498) + pool(208, 490) + pool(0, 207)
    free_iter = iter(free)

    # ── 第2遍：定稿 alloc ──
    alloc = {}
    new_glyphs = []
    for ch in reuse_list:
        alloc[ch] = rev[ch]
    for ch in new_list:
        try:
            idx = next(free_iter)
        except StopIteration:
            print(f"!! 空槽耗尽，无法为 '{ch}' 分配", file=sys.stderr)
            sys.exit(2)
        alloc[ch] = idx
        new_glyphs.append([idx, ch])

    json.dump(alloc, open(args.out_alloc, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(new_glyphs, open(args.out_new, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    print(f"唯一中文字: {len(chars)}")
    print(f"  C_reuse(复用现有字形): {len(reuse_list)}")
    print(f"  C_new(需造新字形):     {len(new_list)}")
    print(f"全脚本已用槽: {len(used)}  空槽池: {len(free)}  余量: {len(free)-len(new_list)}")
    print(f"输出: {args.out_alloc} / {args.out_new}")
    if args.verbose:
        print(f"C_reuse 字符: {''.join(reuse_list)}")
        print(f"C_new 字符: {''.join(new_list)}")
        print("复用抽查:", [(c, alloc[c], idx2char.get(alloc[c])) for c in reuse_list[:8]])


if __name__ == "__main__":
    main()
