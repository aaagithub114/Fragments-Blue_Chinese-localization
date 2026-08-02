# -*- coding: utf-8 -*-
"""
sc_speaker_writer.py — SC.BIN 讲话人名牌回写器（第三处渲染文本流）

背景与结构见 sc_speaker.py 顶部注释。名牌块 `FFF0 <rec_id> <字形…> FFFF` 既不在
sc_text_export_v2.json 的 raw_int16 里，也不被 sc_bin_writer / choices_writer 触碰，
是 2026/08/02「矢沢百花 → 矢讴百花」名牌乱字的直接来源。

按 speaker_names.json（{日文名: 中文名}）做**等 token 数原位替换**：
  - 中文名逐字 → alloc[char] 的字形 index；
  - 不足 ntok 补 0x0000（槽 0 保留原全角空格字模，渲染空白）；
  - 超 ntok → 判 overflow，保留日文并计数；
  - FFF0/rec_id/FFFF 一律不动 → 偏移/结构零变动。
最后重算 SC.BIN 完整性 hash（双 64-bit 累加器，FUN_001A8400，与 choices_writer 同款）。

用法：
  python tools/sc_speaker_writer.py data/speaker_names.json build/alloc.json \
      --sc build/SC_final.BIN --out build/SC_final.BIN
  # 自验（重解码每块比对中文名）
  python tools/sc_speaker_writer.py data/speaker_names.json build/alloc.json \
      --sc build/SC_final.BIN --verify

注意：
- alloc.json 必须已覆盖所有中文名用字 —— build_alloc.py 需带 --speakers 才会纳入。
- 名牌块偏移由**原版 SC.BIN**扫描确定；--sc 传的补丁产物长度与原版一致，偏移通用。
  若 --sc 已被本脚本写过，日文名已消失，故块识别一律以 --orig-sc 的原版为准。
"""
import json, sys, struct, argparse, collections
sys.stdout.reconfigure(encoding='utf-8')

import sc_speaker
from build_alloc import TAIL_MAP
from bundle_paths import data_path

SPACE = 0x0000


def recompute_hash(data: bytearray):
    """双 64-bit 累加器，初值 0x1111111111111111，遍历 body(除尾16B)，每16B累加两 u64，写回尾部。"""
    body = data[:-16]
    h_hi = h_lo = 0x1111111111111111
    for i in range(0, len(body), 16):
        h_hi = (h_hi + struct.unpack_from('<Q', body, i)[0]) & 0xFFFFFFFFFFFFFFFF
        h_lo = (h_lo + struct.unpack_from('<Q', body, i + 8)[0]) & 0xFFFFFFFFFFFFFFFF
    struct.pack_into('<QQ', data, len(data) - 16, h_hi, h_lo)


def load_idx2char():
    m = json.load(open(data_path("glyph_map_full.json"), encoding='utf-8'))
    idx2char = {int(k): v for k, v in m.items()}
    idx2char.update(TAIL_MAP)
    return idx2char


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", help="speaker_names.json {日文名: 中文名}")
    ap.add_argument("alloc", help="alloc.json {char: index}")
    ap.add_argument("--sc", required=True, help="输入 SC.BIN（建议为已含对话/选择补丁的产物）")
    ap.add_argument("--orig-sc", default=None,
                    help="原版 SC.BIN（用于识别名牌块的日文名；缺省自动探测）")
    ap.add_argument("--out", help="输出 SC.BIN（默认=--sc 就地改）")
    ap.add_argument("--verify", action="store_true", help="只重解码自验，不写文件")
    ap.add_argument("--verbose", action="store_true", help="逐名输出统计")
    args = ap.parse_args()

    names = {k: v for k, v in json.load(open(args.names, encoding='utf-8')).items()
             if not k.startswith("_")}
    alloc = json.load(open(args.alloc, encoding='utf-8'))
    data = bytearray(open(args.sc, 'rb').read())

    orig_path = args.orig_sc or sc_speaker.find_sc_bin()
    if not orig_path:
        sys.exit("!! 未找到原版 SC.BIN（可传 --orig-sc）")
    orig = open(orig_path, 'rb').read()
    if len(orig) != len(data):
        sys.exit(f"!! 原版 SC.BIN 与 --sc 长度不一致（{len(orig)} vs {len(data)}）")

    idx2char = load_idx2char()
    blocks = sc_speaker.scan_blocks(orig)

    rev = {v: k for k, v in alloc.items()}
    written = overflow = untranslated = nonrender = 0
    per_name = collections.Counter()
    missing_chars = set()
    overflow_names = {}
    unknown = collections.Counter()

    for b in blocks:
        if not b["renderable"]:
            nonrender += 1
            continue
        jp = sc_speaker.decode(b, idx2char)
        zh = names.get(jp)
        if not zh:
            untranslated += 1
            unknown[jp] += 1
            continue
        idxs, ok = [], True
        for ch in zh:
            if ch in alloc:
                idxs.append(alloc[ch])
            else:
                missing_chars.add(ch)
                ok = False
        if not ok or len(idxs) > b["ntok"]:
            overflow += 1
            overflow_names[jp] = (zh, len(idxs), b["ntok"])
            continue
        idxs += [SPACE] * (b["ntok"] - len(idxs))
        if not args.verify:
            for k, v in enumerate(idxs):
                struct.pack_into('<H', data, b["off"] + 2 * k, v)
        written += 1
        per_name[jp] += 1

    if missing_chars:
        print("!! alloc 缺字（相关名牌保留日文）：", "".join(sorted(missing_chars)))
    for jp, (zh, need, cap) in overflow_names.items():
        print("overflow：%s -> %s 需 %d token > 容量 %d（保留日文）" % (jp, zh, need, cap))
    if unknown:
        print("未提供译名的名牌 %d 种 / %d 处：" % (len(unknown), sum(unknown.values())),
              "、".join(k for k, _ in unknown.most_common(10)))
    if args.verbose:
        for jp, c in per_name.most_common():
            print("   %-12s -> %-10s %5d 处" % (jp, names[jp], c))

    if args.verify:
        ok = bad = 0
        bads = []
        for b in blocks:
            if not b["renderable"]:
                continue
            jp = sc_speaker.decode(b, idx2char)
            zh = names.get(jp)
            if not zh:
                continue
            toks = [data[b["off"] + 2*k] | (data[b["off"] + 2*k + 1] << 8)
                    for k in range(b["ntok"])]
            dec = "".join("" if t == SPACE else rev.get(t, "?<%d>" % t) for t in toks)
            if dec == zh:
                ok += 1
            else:
                bad += 1
                if len(bads) < 20:
                    bads.append((jp, zh, dec))
        for jp, zh, dec in bads:
            print("  ✗ %s 期望 %r 解得 %r" % (jp, zh, dec))
        print("自验：%d 块逐字匹配，%d 块不符" % (ok, bad))
        return

    out = args.out or args.sc
    recompute_hash(data)
    open(out, 'wb').write(data)
    print("名牌块 %d（非名牌 %d）：写入 %d，overflow %d，无译名 %d -> %s"
          % (len(blocks), nonrender, written, overflow, untranslated, out))
    print("已重算 SC.BIN 完整性 hash。")


if __name__ == "__main__":
    main()
