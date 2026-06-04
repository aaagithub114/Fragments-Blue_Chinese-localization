# -*- coding: utf-8 -*-
"""
SC.BIN 文本导出器 v2 — 完整控制码解析。
基于 FUN_001aa360 反编译 + SC.BIN 数据结构分析。

SC.BIN 文本区 (0x100000+) 的 token 流结构：
  [FF65 name_id param] [FFF0 id [speaker...] FFFF]  ← 可选头部
  [FF84 max_cols rows last_cols] [text tokens...] [FFFB] [tail_format...]  ← 一条记录
  ...重复...

选择块格式（FFFD…FFFB）—— 注意：块内嵌着与普通记录同格式的对话，不可整块丢弃：
  [FFFD] [choice_cmds 前导参数...] [FFF0…FFFF speaker] [FF84 layout] [对话] [FFFB]
  解析时仅标记进入选择块(choice_depth)，让 FFF0/FF65/FF84 处理器照常解析嵌入记录，
  这些记录在输出中带 "choice": true。前导参数不在 FF84 文本区内，被主循环安全忽略。
  （34 个 FFFD 块中 33 个含对话，1 个为退化命令标记 `FFFD FF5F 外＆ FF9A FFFB` 无文本。）

控制码（FUN_001aa360 反编译确认）：
  0xFF84 [max_cols, rows, last_cols]  — 布局头（3 参数）
  0xFFFE                              — 换行
  0xFFF0 <id> [speaker...] 0xFFFF     — 记录头（变长块）
  0xFF65 <name_id> <param>            — 名字表标记（固定 3 token）
  0xFFFD                              — 选择菜单开始
  0xFFFB                              — 记录尾部标记
  0xFFC0 <p1> <p2>                    — 未知（2 参数）
  0xFFBE / 0xFFBD / 0xFFBF / 0xFFC1 / 0xFFC2 — 未知（各 1 参数）
  0xFF9E                              — 无参数（跳 2 token）
  0xFF7F / 0xFF5F / 0xFF9A / 0xFFF6  — 选择菜单内命令
  0xFF8A / 0xFF85 / 0xFF86            — 尾部格式参数
"""
import json, sys
from bundle_paths import data_path
from collections import Counter
sys.stdout.reconfigure(encoding='utf-8')

MAPPATH = data_path("glyph_map_full.json")
SCPATH = data_path("v5_SC.BIN")
OUT = data_path("sc_text_export_v2.json")

MAP = json.load(open(MAPPATH, encoding='utf-8'))
s2c = {int(k): v for k, v in MAP.items()}
SC = open(SCPATH, 'rb').read()
N = len(SC)

# 尾段字形映射（3456-3498，游戏特有字符）
# 🔴 2026/06/02 运行时复核（PCSX2 确认 RAM==disk + 字模渲染 + 剧本词语境双重验证）：
#    早期肉眼识别有 9 处错（混淆形近字），已按字模+实际词语境改正：
#    3464 暖→曖(曖昧) 3466 枢→柩(柩を運ぶ,葬礼) 3468 薹→鬱(鬱積) 3470 噺→囁(囁く)
#    3475 邏→謳(謳い文句) 3485 捨→揄(揶揄,剧本未用) 3488 井→丼(牛丼)
#    3490 碟→磔(磔刑) 3492 傖→儚(儚く)。其余 34 字字模/语境均吻合。
#    3486=慎(剧本未用,慎/惧 形近未细辨,低置信)。
TAIL_MAP = {
    3456: "—", 3457: "箋", 3458: "筐", 3459: "綺", 3460: "蛛",
    3461: "墟", 3462: "軋", 3463: "嘲", 3464: "曖", 3465: "眩",
    3466: "柩", 3467: "埃", 3468: "鬱", 3469: "拗", 3470: "囁",
    3471: "踵", 3472: "籠", 3473: "几", 3474: "憑", 3475: "謳",
    3476: "辣", 3477: "嗚", 3478: "焉", 3479: "滲", 3480: "津",
    3481: "遏", 3482: "彷", 3483: "佛", 3484: "挪", 3485: "揄",
    3486: "慎", 3487: "嗅", 3488: "丼", 3489: "瞞", 3490: "磔",
    3491: "峙", 3492: "儚", 3493: "遽", 3494: "茫", 3495: "枷",
    3496: "噪", 3497: "踪", 3498: "杞",
}

# 🔴 会话26 修正：原值 0x100000 漏掉文本区1（0x1395A–0xFFFA6，8447 条 FF84 记录，
#   含游戏开场「切り抜かれた空を見る。」@0x13960）。该区不被主/副指针表(@0x8E98/@0x13108)
#   引用、由游戏顺序读取；指针表只指向 0x100000+ 的文本区2。两区在 0xFFFA6→0x100016 无缝相接、
#   0x1395A 起到文件尾全程无 >0x800 间隙（无内嵌指针表），故从 0x1395A 线性扫描安全。
#   起点取文本区1首个 FFF0 记录头(@0x1395A)，避开 0x3F48 的伪记录(数据表)与两张指针表。
TEXT_START = 0x1395A
FF84, FFFB, FFFE, FFF0, FF65, FFFD, FFFF = 0xFF84, 0xFFFB, 0xFFFE, 0xFFF0, 0xFF65, 0xFFFD, 0xFFFF

def u16(o): return SC[o] | (SC[o+1] << 8)
def is_glyph(v): return v in s2c or v in TAIL_MAP
def render(v):
    if v in s2c: return s2c[v]
    if v in TAIL_MAP: return TAIL_MAP[v]
    if v >= 0xFF00: return f"{{C{v&0xFF:02X}}}"
    return f"{{?{v}}}"

# ─── 读取全文本区 int16 流 ───────────────────────────────────
toks = []
o = TEXT_START
while o + 1 < N:
    toks.append((o, u16(o))); o += 2

# ─── 主解析 ───────────────────────────────────────────────────
records = []
i = 0
n = len(toks)
current_header = {}  # 当前头部信息（FF65/FFF0 解析结果）
choice_depth = 0     # 当前是否处于 FFFD…FFFB 选择块内（>0 即在块内）

while i < n:
    off, v = toks[i]

    # ── FFFB 记录尾：兼作选择块结束 ──
    if v == FFFB:
        if choice_depth > 0:
            choice_depth -= 1
        i += 1
        continue

    # ── FF65 头部标记 ──
    if v == FF65:
        current_header["name_id"] = toks[i+1][1] if i+1 < n else None
        current_header["param"] = toks[i+2][1] if i+2 < n else None
        i += 3
        # FF65 后面通常紧跟 FFF0
        if i < n and toks[i][1] == FFF0:
            # 跳过 FFF0 块
            rec_id = toks[i+1][1] if i+1 < n else None
            speaker = []
            hi = i + 2
            while hi < n and toks[hi][1] != FFFF:
                sv = toks[hi][1]
                if is_glyph(sv):
                    speaker.append(render(sv))
                hi += 1
            current_header["id"] = rec_id
            current_header["speaker"] = "".join(speaker) or None
            i = hi + 1  # 跳过 FFFF
        continue

    # ── 独立 FFF0 块 ──
    if v == FFF0:
        rec_id = toks[i+1][1] if i+1 < n else None
        speaker = []
        hi = i + 2
        while hi < n and toks[hi][1] != FFFF:
            sv = toks[hi][1]
            if is_glyph(sv):
                speaker.append(render(sv))
            hi += 1
        current_header = {
            "id": rec_id,
            "speaker": "".join(speaker) or None,
        }
        i = hi + 1
        continue

    # ── FFFD 选择菜单开始：不再整块丢弃 ──
    # 选择块结构为 [FFFD] [选择命令前导参数...] [FFF0…FFFF speaker] [FF84 layout] [对话] [FFFB]，
    # 块内嵌着与普通记录同格式的对话。仅标记进入选择块，让后续 FFF0/FF65/FF84 处理器正常解析；
    # 前导参数不在任何 FF84 文本区内，会被主循环末尾的 i+=1 安全忽略。
    if v == FFFD:
        choice_depth += 1
        i += 1
        continue

    # ── FF84 布局头：开始一条文本记录 ──
    if v == FF84:
        params = [toks[i+k][1] if i+k < n else 0 for k in range(1, 4)]

        # 文本区：FF84+4 到下一个 FFFB/FF84/FFFD
        j = i + 4
        raw = []
        text_lines = [[]]
        has_ctrl = False
        has_oob = False

        while j < n:
            tv = toks[j][1]
            if tv in (FFFB, FF84, FFFD):
                break
            raw.append(tv)
            if tv == FFFE:
                text_lines.append([])
            elif tv >= 0xFF00:
                text_lines[-1].append(f"{{C{tv&0xFF:02X}}}")
                has_ctrl = True
            else:
                text_lines[-1].append(render(tv))
                if tv > 3499 and tv not in TAIL_MAP:
                    has_oob = True
            j += 1

        text = "\n".join("".join(ln) for ln in text_lines).rstrip("\n")

        # 使用当前头部信息
        sp = current_header.get("speaker")
        rec_id = current_header.get("id")
        name_id = current_header.get("name_id")

        flags = []
        if has_ctrl: flags.append("inline_ctrl")
        if has_oob: flags.append("oob_value")
        if sp and (len(sp) > 7 or "{" in sp): flags.append("suspect_speaker")

        records.append({
            "id": rec_id,
            "name_id": name_id,
            "speaker": sp,
            "layout": params,
            "text": text,
            "offset": f"0x{off:06X}",
            "raw_int16": raw,
            "flags": flags,
            "choice": choice_depth > 0,  # 源自 FFFD…FFFB 选择块内的对话
        })

        # 重置头部（每条记录消耗一次头部）
        current_header = {}
        i = j
        continue

    i += 1

# 过滤空记录
clean = [r for r in records if r["text"].strip()]
json.dump(clean, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

# 统计
print(f"导出 {len(clean)} 条文本记录 -> {OUT}")
named = sum(1 for r in clean if r['speaker'])
flagged = Counter()
for r in clean:
    for f in r['flags']: flagged[f] += 1
print(f"  含说话人: {named}/{len(clean)}")
print(f"  Flag 分布: {dict(flagged)}")
print(f"  纯净可翻译: {sum(1 for r in clean if not r['flags'])}")
print(f"  选择块内对话(choice=True): {sum(1 for r in clean if r.get('choice'))}")

# 抽样
print("\n抽样:")
for r in clean[:5]:
    sp = f"[{r['speaker']}] " if r['speaker'] else ""
    print(f"  #{r['id']} {sp}{r['text'][:50].replace(chr(10),' / ')}")
