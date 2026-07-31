# -*- coding: utf-8 -*-
"""
elf_text_writer.py — 将翻译注入 ELF 二进制中的文本块。

ELF 的 0x113D00-0x115000 区域有 29 个文本块（日间回顾/旁白），
格式与 SC.BIN 相同（int16 字形索引 + FFFE 换行）。
策略：等 token 数就地替换（与 sc_bin_writer.py 同理）。
"""
import json, sys, argparse
from bundle_paths import data_path
sys.stdout.reconfigure(encoding='utf-8')

ELF_PATH = data_path("SLPM_662.03")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("translation", nargs="?", default=data_path("elf_text_translated.json"),
                    help="ELF 翻译文件，默认 data/elf_text_translated.json")
    ap.add_argument("alloc", nargs="?", default=data_path("alloc.json"),
                    help="alloc.json {char:index}，默认 data/alloc.json")
    ap.add_argument("--elf", default=ELF_PATH)
    ap.add_argument("--export", default=data_path("elf_text_export_v2.json"))
    ap.add_argument("--out", default=data_path("SLPM_662.03_patched"))
    ap.add_argument("--verbose", action="store_true",
                    help="输出全部溢出详情（默认最多显示20条）")
    args = ap.parse_args()

    trans = json.load(open(args.translation, encoding='utf-8'))
    alloc = json.load(open(args.alloc, encoding='utf-8'))
    exp = json.load(open(args.export, encoding='utf-8'))
    data = bytearray(open(args.elf, 'rb').read())

    FFFE = 0xFFFE
    done, overflow = 0, []

    for rec in trans:
        cn_text = '\n'.join(rec.get('cn', []))
        cn_lines = cn_text.split('\n')
        orig_tokens = list(rec['raw_int16'])
        # Strip trailing FFFF control code
        while orig_tokens and orig_tokens[-1] == 0xFFFF:
            orig_tokens.pop()

        # Parse original lines
        orig_lines, cur = [], []
        for v in orig_tokens:
            if v == FFFE:
                orig_lines.append(cur); cur = []
            else:
                cur.append(v)
        if cur:
            orig_lines.append(cur)

        if len(cn_lines) != len(orig_lines):
            overflow.append((rec['id'], rec['offset'],
                f"行数不符(原{len(orig_lines)}/译{len(cn_lines)})"))
            continue

        # Build new token stream
        new_tokens = []
        skip = False
        for oline, cline in zip(orig_lines, cn_lines):
            toks = []
            for ch in cline:
                if ch not in alloc:
                    overflow.append((rec['id'], rec['offset'], f"字'{ch}'未分配"))
                    skip = True
                    break
                toks.append(alloc[ch])
            if skip:
                break
            if len(toks) > len(oline):
                overflow.append((rec['id'], rec['offset'],
                    f"行溢出(容量{len(oline)}/中文{len(toks)})"))
                skip = True
                break
            # Pad with space (index 0)
            toks += [0] * (len(oline) - len(toks))
            new_tokens.extend(toks)
            new_tokens.append(FFFE)

        if skip:
            continue

        # Remove trailing FFFE if original didn't have one
        if orig_tokens[-1] != FFFE and new_tokens[-1] == FFFE:
            new_tokens.pop()

        if len(new_tokens) != len(orig_tokens):
            overflow.append((rec['id'], rec['offset'],
                f"token数不符({len(new_tokens)}!={len(orig_tokens)})"))
            continue

        # Write to ELF
        off = int(rec['offset'], 16)
        for i, v in enumerate(new_tokens):
            data[off + i*2] = v & 0xFF
            data[off + i*2 + 1] = (v >> 8) & 0xFF
        done += 1

    open(args.out, 'wb').write(data)
    print(f"写入 {done} 条 → {args.out}")
    if overflow:
        print(f"溢出/跳过 {len(overflow)}:")
        shown = overflow if args.verbose else overflow[:20]
        for rid, off, e in shown:
            print(f"  #{rid} @{off}: {e}")
        if len(shown) < len(overflow):
            print(f"  ... 另有 {len(overflow) - len(shown)} 条；用 --verbose 查看全部")


if __name__ == '__main__':
    main()
