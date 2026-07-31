# -*- coding: utf-8 -*-
"""
choices_writer.py — 选择画面文本回写器（会话30，对话区之外的独立写回）

背景见 KNOWLEDGE_ARCHIVE.md §0 会话30 / TRANSLATION_GUIDE.md §8。
选择区(file 0x1CA104..0x1CB96E)格式 `FFFF 0000 <setid> [FFFF] <字形token…>`，
与 FF84 对话不同，sc_bin_writer.py 不处理它。本脚本按 choices_segments.json
的每个文本段做**等 token 数原位替换**：
  - zh 逐字 → alloc[char] 的字形 index；
  - 不足 ntok 补 0x0000(全角空格，渲染空白)；超 ntok → 判 overflow，保留原文并计数；
  - 段外的 FFFF/0000/setid/subid/・ 一律不动 → 偏移/结构零变动。
最后重算 SC.BIN 文件完整性 hash(双 64-bit 累加器，FUN_001A8400，与 run_pipeline ⑤ 同款)。

用法：
  # 把选择区中文写进对话补丁产物之上（推荐：在 SC 已含对话补丁的基础上叠加）
  python choices_writer.py choices_segments.json build/alloc.json \
      --sc build/SC_patched.BIN --out build/SC_patched.BIN
  # 自验（重解码每段比对 zh）
  python choices_writer.py choices_segments.json build/alloc.json --sc build/SC_patched.BIN --verify

注意：
- alloc.json 必须已覆盖所有选择区用到的中文字（见 §8 的 alloc 合并步骤），否则缺字段被判 overflow 保留日文。
- --out 与 --sc 同路径=就地改。hash 在写完所有段后重算一次。
- ntok>=1 且 zh 非空才写；结构残段(ntok<2 或 zh 空)跳过。
"""
import json, sys, struct, argparse, os
sys.stdout.reconfigure(encoding='utf-8')

SPACE = 0x0000


def recompute_hash(data: bytearray):
    """双 64-bit 累加器，初值 0x1111111111111111，遍历 body(除尾16B)，每16B累加两 u64，写回尾部。"""
    body = data[:-16]
    h_hi = h_lo = 0x1111111111111111
    for i in range(0, len(body), 16):
        h_hi = (h_hi + struct.unpack_from('<Q', body, i)[0]) & 0xFFFFFFFFFFFFFFFF
        h_lo = (h_lo + struct.unpack_from('<Q', body, i + 8)[0]) & 0xFFFFFFFFFFFFFFFF
    struct.pack_into('<QQ', data, len(data) - 16, h_hi, h_lo)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("segments", help="choices_segments.json（zh 已填）")
    ap.add_argument("alloc", help="alloc.json {char: index}（须覆盖所有选择区中文字）")
    ap.add_argument("--sc", required=True, help="输入 SC.BIN（建议用已含对话补丁的 SC_patched.BIN）")
    ap.add_argument("--out", help="输出 SC.BIN（默认=--sc 就地改）")
    ap.add_argument("--verify", action="store_true", help="只重解码自验，不写文件")
    ap.add_argument("--verbose", action="store_true",
                    help="输出全部 overflow/不符详情（默认最多显示20条）")
    args = ap.parse_args()

    segs = json.load(open(args.segments, encoding='utf-8'))
    alloc = json.load(open(args.alloc, encoding='utf-8'))
    data = bytearray(open(args.sc, 'rb').read())

    written = overflow = skipped = 0
    missing_chars = set()
    overflow_ids = []

    for s in segs:
        zh = s.get("zh", "")
        ntok = s["ntok"]
        if ntok < 2 or not zh.strip():
            skipped += 1
            continue
        off = int(s["off"], 16)
        # 编码：每个中文字/标点 → alloc 索引
        idxs = []
        ok = True
        for ch in zh:
            if ch == "\n":
                continue  # 选项一般单行；忽略意外换行
            if ch in alloc:
                idxs.append(alloc[ch])
            else:
                missing_chars.add(ch)
                ok = False
        if not ok or len(idxs) > ntok:
            overflow += 1
            overflow_ids.append((s["setid"], zh, len(idxs), ntok))
            continue
        idxs += [SPACE] * (ntok - len(idxs))   # 补全角空格
        if args.verify:
            # 重解码当前 SC（写之前先不动），这里只统计将写内容；真正自验在末尾单独跑
            pass
        else:
            for k, v in enumerate(idxs):
                struct.pack_into('<H', data, off + 2 * k, v)
        written += 1

    if missing_chars:
        chars = "".join(sorted(missing_chars))
        shown = chars if args.verbose else chars[:80]
        suffix = "" if len(shown) == len(chars) else f" ... 另有 {len(chars) - len(shown)} 字"
        print("!! alloc 缺字（这些段被判 overflow 保留日文）：", shown + suffix)
    if overflow_ids:
        print("overflow 段（保留原文）：")
        shown = overflow_ids if args.verbose else overflow_ids[:20]
        for sid, zh, n, cap in shown:
            print("   setid=%-4d 需%d>cap%d  %s" % (sid, n, cap, zh))
        if len(shown) < len(overflow_ids):
            print("   ... 另有 %d 条；用 --verbose 查看全部" % (len(overflow_ids) - len(shown)))

    if args.verify:
        # 重解码 SC 的每段，与 zh 比对（用 alloc 反查 + index0=空）
        rev = {v: k for k, v in alloc.items()}
        ok = bad = 0
        mismatches = []
        for s in segs:
            zh = s.get("zh", "")
            if s["ntok"] < 2 or not zh.strip():
                continue
            off = int(s["off"], 16)
            toks = [data[off + 2*k] | (data[off + 2*k + 1] << 8) for k in range(s["ntok"])]
            dec = "".join("" if t == SPACE else rev.get(t, "?<%d>" % t) for t in toks)
            if dec == zh:
                ok += 1
            else:
                bad += 1
                mismatches.append((s["setid"], zh, dec))
        shown = mismatches if args.verbose else mismatches[:20]
        for sid, zh, dec in shown:
            print("  ✗ setid=%-4d 期望 %r 解得 %r" % (sid, zh, dec))
        if len(shown) < len(mismatches):
            print("  ... 另有 %d 条；用 --verbose 查看全部" % (len(mismatches) - len(shown)))
        print("自验：%d 段逐字匹配，%d 段不符" % (ok, bad))
        return

    out = args.out or args.sc
    recompute_hash(data)
    open(out, 'wb').write(data)
    print("写入 %d 段，overflow %d，跳过(结构/空) %d -> %s" % (written, overflow, skipped, out))
    print("已重算 SC.BIN 完整性 hash。LT.BIN hash 由 inject 步骤负责。")


if __name__ == "__main__":
    main()
