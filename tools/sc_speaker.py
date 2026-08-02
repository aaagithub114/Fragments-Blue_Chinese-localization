# -*- coding: utf-8 -*-
"""
sc_speaker.py — SC.BIN 讲话人名牌块（FFF0…FFFF）扫描器（共享模块）

🔴 2026/08/02 根因：名牌块是**第三处渲染文本流**，此前无人回写。
   SC.BIN 的 token 流里有三种会上屏的字形序列：
     ① FF84 布局头之后的对话正文  → sc_bin_writer.py 回写（export 的 raw_int16 覆盖）
     ② 0x1CA104.. 的选择区段      → choices_writer.py 回写
     ③ FFF0 <rec_id> <字形…> FFFF 的**讲话人名牌**  → 本模块 + sc_speaker_writer.py
   ③ 既不在 sc_text_export_v2.json 的 raw_int16 里（导出器只把它渲染成 speaker 字段），
   也不被任何回写器触碰。于是 build_alloc.py --reclaim-translated 认定"原日文槽已无人
   引用"并整体回收，把 沢/騎/須/駿/馬/気… 的槽位改分给中文字，名牌就渲染成乱字
   （矢沢百花 → 矢讴百花，芹沢優騎 → 芹讴優囔，須藤駿馬 → 络藤玷飞）。

结构（0x1DC94 实测）：
    FFF0 <rec_id> <glyph…> FFFF
  rec_id 恒占 1 token；其后到 FFFF 之间全部是名牌字形 token。
  少数块（12 处）内混有 >=0xFF00 的控制码，不是名牌，标记 renderable=False，
  只登记槽位供预留，绝不改写。

用法（模块）：
    blocks = scan_blocks(open("Game1/DATA/SC.BIN","rb").read())
    name   = decode(blocks[0], idx2char)
"""
import os
from bundle_paths import data_path, BUNDLE_ROOT

# 与 export_text_v2.py 同源：文本区1 首个 FFF0 记录头，避开两张指针表与 0x3F48 伪记录。
TEXT_START = 0x1395A
FFF0, FFFF = 0xFFF0, 0xFFFF
MAX_INDEX = 3498


def find_sc_bin():
    """探测原版 SC.BIN：data/v5_SC.BIN → Game1/DATA/SC.BIN。"""
    for cand in (data_path("v5_SC.BIN"),
                 os.path.join(BUNDLE_ROOT, "Game1", "DATA", "SC.BIN")):
        if os.path.isfile(cand):
            return cand
    return None


def scan_blocks(data):
    """扫描全部 FFF0 名牌块。

    返回 [{"off": 首字形 token 的文件偏移,
           "ntok": 字形 token 数,
           "rec_id": 记录号,
           "slots": [槽号…],
           "renderable": bool}]
    renderable=False 表示块内含控制码，不是名牌，禁止改写（槽位仍需预留）。
    """
    n = len(data)
    blocks = []
    o = TEXT_START
    while o + 1 < n:
        if data[o] | (data[o + 1] << 8) != FFF0:
            o += 2
            continue
        rec_id = data[o + 2] | (data[o + 3] << 8)
        p = o + 4                      # 跳过 FFF0 与 rec_id
        slots, renderable = [], True
        while p + 1 < n:
            v = data[p] | (data[p + 1] << 8)
            if v == FFFF:
                break
            if v > MAX_INDEX:
                renderable = False     # 混入控制码 → 非名牌块
            slots.append(v)
            p += 2
        if slots:
            blocks.append({"off": o + 4, "ntok": len(slots), "rec_id": rec_id,
                           "slots": slots, "renderable": renderable})
        o = p + 2                      # 跳过 FFFF
    return blocks


def decode(block, idx2char):
    """按原版字形映射把块解成日文名。未知槽渲染成 {槽号}。"""
    return "".join(idx2char.get(v, "{%d}" % v) for v in block["slots"])


def reserved_slots(data, translated_names, idx2char):
    """返回**不会被回写**的名牌槽位集合 —— build_alloc 的回收保护线。

    translated_names: 已有中文译名的日文名集合；这些块会被 sc_speaker_writer 改写，
                      其原日文槽可以安全回收。其余块的槽位必须预留。
    """
    keep = set()
    for b in scan_blocks(data):
        if b["renderable"] and decode(b, idx2char) in translated_names:
            continue
        keep.update(v for v in b["slots"] if 0 <= v <= MAX_INDEX)
    return keep
