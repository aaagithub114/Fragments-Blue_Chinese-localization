# -*- coding: utf-8 -*-
"""
sc_bin_writer.py — 译文回写 SC.BIN（阶段④，MVP=等长就地替换）

策略（KA §5 会话19 决策）：主指针表 6285 项指向正文任意字形位置、用途未运行时验证，
任何字节长度变化都须重建整张指针表(高风险)。故 MVP 采用**字节零变动的就地替换**：
  - 用 sc_text_export_v2.json 给出的每条 offset(FF84 token 偏移)+ raw_int16(文本区 token)。
  - 文本区字节起点 = offset + 8 (FF84 + 3 个 u16 参数)。
  - 原文本区按 FFFE 切成若干"行槽"，每行槽容量 = 原行 token 数。
  - 中文按 \n 切行，逐行填入对应行槽：中文字查 alloc→index，不足用 index 0(全角空格)补满该行槽。
  - 行数必须一致、每行中文长度 ≤ 原行槽容量；否则记为 overflow，**保留原文不动**。
  - FFFE 位置、FFFB、FFF0、尾串等所有控制码原位不变 → 字节布局与原文件完全一致 → 指针表无需改。
  - 重算 FF84 三参数 [最宽行字数, 行数, 末行字数]，写回 offset+2/4/6。

这等价于会话14已运行时验证可行的"改字形索引即上屏"，只是批量化。

用法：
  python sc_bin_writer.py translation_sample.json alloc.json --out SC_sample.BIN
"""
import json, io, sys, argparse
from bundle_paths import data_path
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

SCPATH = data_path("v5_SC.BIN")
EXPORT = data_path("sc_text_export_v2.json")
FFFE, FF84 = 0xFFFE, 0xFF84
SPACE = 0  # 全角空格 index


def split_orig_lines(raw):
    """原文本区 token 按 FFFE 切行；返回每行 token 数列表（不含 FFFE）+ 末尾是否带 FFFE。"""
    lines, cur = [], []
    for v in raw:
        if v == FFFE:
            lines.append(cur); cur = []
        else:
            cur.append(v)
    if cur:
        lines.append(cur)  # 无尾 FFFE 的残余行
    return lines


def build_region(orig_lines, cn_lines, alloc):
    """
    逐行槽填中文，返回新 token 列表（与原文本区**等长**）或 None(overflow)。
    orig_lines: [[tok,...], ...] 每个是 FFFE 之间的原 token 段。
    cn_lines:   ["中文行", ...]
    """
    if len(cn_lines) != len(orig_lines):
        return None, f"行数不符(原{len(orig_lines)}/译{len(cn_lines)})"
    new = []
    real_lens = []
    for oline, cline in zip(orig_lines, cn_lines):
        cap = len(oline)
        toks = []
        for ch in cline:
            if ch not in alloc:
                return None, f"字'{ch}'未分配"
            toks.append(alloc[ch])
        if len(toks) > cap:
            return None, f"行溢出(容量{cap}/中文{len(toks)})"
        real_lens.append(len(toks))
        toks += [SPACE] * (cap - len(toks))   # 补全角空格至原行容量
        new.append(toks)
    # 重组：行间插回 FFFE（与原结构一致：每行后跟 FFFE）
    region = []
    for i, toks in enumerate(new):
        region.extend(toks)
        region.append(FFFE)
    return (region, real_lens), None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("translation")
    ap.add_argument("alloc")
    ap.add_argument("--sc", default=SCPATH)
    ap.add_argument("--export", default=EXPORT)
    ap.add_argument("--out", default=data_path("SC_patched.BIN"))
    ap.add_argument("--verbose", action="store_true",
                    help="逐条输出写入及全部失败详情（默认仅输出汇总和前20条失败）")
    args = ap.parse_args()

    trans = json.load(open(args.translation, encoding='utf-8'))
    alloc = json.load(open(args.alloc, encoding='utf-8'))
    exp = {str(r["id"]): r for r in json.load(open(args.export, encoding='utf-8'))}
    data = bytearray(open(args.sc, 'rb').read())

    done, overflow, missing = [], [], []
    for rid, cn in trans.items():
        if rid.startswith("_"):
            continue
        if rid not in exp:
            missing.append(rid); continue
        rec = exp[rid]
        raw = rec["raw_int16"]
        byte_start = int(rec["offset"], 16) + 8   # FF84(2) + 3参数(6)
        orig_lines = split_orig_lines(raw)
        cn_lines = cn.split("\n")
        res, err = build_region(orig_lines, cn_lines, alloc)
        if res is None:
            overflow.append((rid, err)); continue
        region, real_lens = res
        # 等长校验（绝对不能改变字节数）
        if len(region) != len(raw):
            overflow.append((rid, f"区长不符({len(region)}!={len(raw)})")); continue
        # 写文本区
        for k, v in enumerate(region):
            o = byte_start + k * 2
            data[o] = v & 0xFF
            data[o+1] = (v >> 8) & 0xFF
        # 重算并写 FF84 三参数：[最宽行字数, 行数, 末行字数]
        ff84 = int(rec["offset"], 16)
        p0 = max(real_lens) if real_lens else 0
        p1 = len(real_lens)
        p2 = real_lens[-1] if real_lens else 0
        for j, pv in enumerate((p0, p1, p2)):
            data[ff84+2 + j*2] = pv & 0xFF
            data[ff84+2 + j*2 + 1] = (pv >> 8) & 0xFF
        done.append((rid, rec["layout"], [p0, p1, p2]))

    open(args.out, 'wb').write(data)
    assert len(data) == 1966080, f"文件大小变了! {len(data)}"
    print(f"写入 {len(done)} 条 → {args.out}（文件大小不变 {len(data)}）")
    if args.verbose:
        for rid, old_l, new_l in done:
            print(f"  #{rid} FF84 {old_l}→{new_l}")
    if overflow:
        print(f"\n溢出/跳过 {len(overflow)}（保留原文）:")
        shown = overflow if args.verbose else overflow[:20]
        for rid, e in shown:
            print(f"  #{rid}: {e}")
        if len(shown) < len(overflow):
            print(f"  ... 另有 {len(overflow) - len(shown)} 条；用 --verbose 查看全部")
    if missing:
        shown = missing if args.verbose else missing[:20]
        print(f"\n未在 export 找到 {len(missing)} 条: {shown}")
        if len(shown) < len(missing):
            print(f"  ... 另有 {len(missing) - len(shown)} 条；用 --verbose 查看全部")


if __name__ == "__main__":
    main()
