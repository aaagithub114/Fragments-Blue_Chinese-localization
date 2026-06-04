# -*- coding: utf-8 -*-
"""选择画面文本导出器 v2 —— 统一文本段模型。
选择区 0x1CA104..0x1CB96E。按 FFFF 分段，段类型：
  [0000, setid]            纯记录头（正文在下一段）
  [0000, setid, 正文...]   头+正文粘连（单行选项常见）
  [0005(・), subid, ...]    项目符号条目（跳转数据，非正文）
  [subid, 正文...]/[正文]   选项正文（多选项块中前缀一个 subid 字形，需保留）
产出扁平 text segment 列表：每段 {seg_off, ntok, jp}，回写按此 offset 写同 ntok 个字形。
"""
import json, sys
from bundle_paths import data_path
sys.stdout.reconfigure(encoding='utf-8')

SCPATH = data_path("v5_SC.BIN")
MAPPATH = data_path("glyph_map_full.json")
OUT = data_path("choices_segments.json")

TAIL_MAP = {
    3456:"—",3457:"箋",3458:"筐",3459:"綺",3460:"蛛",3461:"墟",3462:"軋",3463:"嘲",
    3464:"曖",3465:"眩",3466:"柩",3467:"埃",3468:"鬱",3469:"拗",3470:"囁",3471:"踵",
    3472:"籠",3473:"几",3474:"憑",3475:"謳",3476:"辣",3477:"嗚",3478:"焉",3479:"滲",
    3480:"津",3481:"遏",3482:"彷",3483:"佛",3484:"挪",3485:"揄",3486:"慎",3487:"嗅",
    3488:"丼",3489:"瞞",3490:"磔",3491:"峙",3492:"儚",3493:"遽",3494:"茫",3495:"枷",
    3496:"噪",3497:"踪",3498:"杞",
}
MAP = json.load(open(MAPPATH, encoding='utf-8'))
s2c = {int(k): v for k, v in MAP.items()}
SC = open(SCPATH, 'rb').read()

def u16(o): return SC[o] | (SC[o+1] << 8)
def render(v):
    if v in s2c: return s2c[v]
    if v in TAIL_MAP: return TAIL_MAP[v]
    if v >= 0xFF00: return "{C%02X}" % (v & 0xFF)
    return "{?%d}" % v

START, END = 0x1CA104, 0x1CB96E
BULLET = 0x0005

# 按 FFFF 把区域切成段，记录每段首 token 的字节偏移
segs = []           # (tok_start_off, [tokens])
o = START
cur_off = None
cur = []
while o < END:
    v = u16(o)
    if v == 0xFFFF:
        if cur:
            segs.append((cur_off, cur))
        cur = []; cur_off = o + 2
    else:
        if cur_off is None:
            cur_off = o
        cur.append(v)
    o += 2
if cur:
    segs.append((cur_off, cur))

text_segments = []
last_bullet_subid = None
setid = None
for off, toks in segs:
    if not toks:
        continue
    if toks[0] == 0x0000 and len(toks) >= 2:
        setid = toks[1]
        last_bullet_subid = None
        if len(toks) == 2:
            continue                      # 纯头部
        body = toks[2:]
        body_off = off + 4                # 跳过 0000,setid
        text_segments.append((body_off, body, setid, None))
        continue
    if toks[0] == BULLET:
        last_bullet_subid = toks[1] if len(toks) > 1 else None
        continue                          # 项目符号条目，非正文
    # 选项正文，可能前缀 subid
    body = toks; body_off = off; subid = None
    if last_bullet_subid is not None and toks[0] == last_bullet_subid:
        subid = toks[0]; body = toks[1:]; body_off = off + 2
    text_segments.append((body_off, body, setid, subid))

out = []
for body_off, body, setid, subid in text_segments:
    jp = "".join(render(t) for t in body)
    out.append({
        "off": "0x%06X" % body_off,
        "setid": setid,
        "ntok": len(body),
        "raw": body,
        "jp": jp,
        "zh": "",
    })

json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print("文本段 %d 段 -> %s" % (len(out), OUT))
ctrl = [r for r in out if any(t >= 0xFF00 for t in r["raw"])]
print("仍含控制码的段(应为0):", len(ctrl))
for r in ctrl:
    print("   !", r["off"], r["jp"])
print("\n抽样(前6 + 复杂块):")
for r in out[:6]:
    print("  setid=%-4s ntok=%-3d %s" % (r["setid"], r["ntok"], r["jp"]))
print("  --- id=333 块 ---")
for r in out:
    if r["setid"] == 333:
        print("  ntok=%-3d %s" % (r["ntok"], r["jp"]))
print("  --- id=889 块 ---")
for r in out:
    if r["setid"] == 889:
        print("  ntok=%-3d %s" % (r["ntok"], r["jp"]))
