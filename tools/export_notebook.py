#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出 ELF 笔记/回忆录文本块（0x109890-0x10C860）为记录列表。

结构：连续流 [字形token...][FFFF][0000填充...]，每条目 ≤8 字形。
输出与 elf_text_translated.json 相同的记录结构（id/offset/caps/jp/cn/raw_int16），
可直接并入 ELF 翻译管线。用法：python tools/export_notebook.py
"""
import json, struct, sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ELF = Path("Game1/SLPM_662.03")
GLYPH_MAP = Path("data/glyph_map_full.json")
BLOCK_START = 0x109898
OUT = Path("data/notebook_export.json")

gm = json.loads(GLYPH_MAP.read_text(encoding="utf-8"))
data = ELF.read_bytes()


def is_glyph(v: int) -> bool:
    return 0 < v < 3500


entries = []
i = BLOCK_START
n = len(data)
while i < n - 4:
    v = struct.unpack_from("<H", data, i)[0]
    if v == 0:
        i += 2
        continue
    if v == 0xFFFF:
        i += 2
        continue
    if not is_glyph(v):
        break
    toks = []
    while i < n - 4:
        w = struct.unpack_from("<H", data, i)[0]
        if w == 0xFFFF:
            break
        if not is_glyph(w):
            break
        toks.append(w)
        i += 2
    entries.append((i - len(toks) * 2, toks))
    # 跳过 FFFF（若存在）
    if struct.unpack_from("<H", data, i)[0] == 0xFFFF:
        i += 2

# 记录 id 从 1000 起（避免与现有 ELF 记录 id 冲突）
records = []
seen = set()
for idx, (off, toks) in enumerate(entries):
    jp = "".join(gm.get(str(t), "?") for t in toks)
    rec = {
        "id": 1000 + idx,
        "offset": f"0x{off:07X}",
        "caps": [len(toks)],
        "jp": [jp],
        "cn": [jp],
        "raw_int16": toks + [0xFFFF],
    }
    records.append(rec)
    seen.add(jp)

OUT.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
uniq = len(seen)
print(f"导出 {len(records)} 条（去重 {uniq}） → {OUT}")
print(f"范围: {records[0]['offset']} ~ {records[-1]['offset']}")
# 列出所有唯一标题供翻译
for jp in sorted(seen):
    print(jp)
