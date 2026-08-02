# -*- coding: utf-8 -*-
"""
run_pipeline.py — 离线汉化管线收口（会话22）

一条命令把已验证的离线五步串起来：
  translation.json
    ① build_alloc.py            → alloc.json + new_glyphs.json   (字集分析+槽分配)
    ② chinese_glyph_injector inject-map → LT_patched.BIN [+PR]   (新字形注入)
    ③ sc_bin_writer.py          → SC_patched.BIN                 (等token就地回写)
    ④ 通用闭环自验(本脚本内)    → 重解码 SC_patched 逐条比对译文
    ⑤ 更新文件完整性 hash       → LT/SC/PR 尾部 16 字节 hash 重算

设计：①②③ 用 subprocess 原样调用各已验证脚本（不重写其逻辑），④ 在本脚本内做
通用化重解码（verify_opening.py 写死开头4条，这里推广到任意 translation）。
所有产物写到 --out-dir（默认脚本目录），不污染 Game1 原文件。

用法：
  python run_pipeline.py translation_opening.json
  python run_pipeline.py translation.json --out-dir build --pr --font "C:/Windows/Fonts/simsun.ttc"

退出码：全部逐字匹配=0；有 overflow(保留原文)或 mismatch=1；步骤失败=2。
"""
import json, sys, os, argparse, subprocess, struct
from bundle_paths import data_path, tool_path, DATA_DIR, detect_font

sys.stdout.reconfigure(encoding='utf-8')

ROOT   = os.path.dirname(os.path.abspath(__file__))
PY     = sys.executable
SCPATH = data_path("v5_SC.BIN")
EXPORT = data_path("sc_text_export_v2.json")
MAPPATH = data_path("glyph_map_full.json")
FFFE, SPACE = 0xFFFE, 0

# 与 build_alloc.py 同源（尾段 3456..3498 的人工识别映射）。复用同一份避免漂移。
sys.path.insert(0, ROOT)
from build_alloc import TAIL_MAP  # noqa: E402


def run(step, cmd):
    """跑一个子步骤，回显其 stdout，失败即抛。"""
    print(f"\n{'='*60}\n[{step}] {' '.join(os.path.basename(c) if c.endswith('.py') else c for c in cmd)}\n{'='*60}")
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
    if r.stdout:
        print(r.stdout.rstrip())
    if r.returncode != 0:
        if r.stderr:
            print(r.stderr.rstrip(), file=sys.stderr)
        raise SystemExit(f"!! [{step}] 失败 (exit {r.returncode})")


def verify(translation, alloc_path, export_path, sc_patched):
    """
    通用闭环自验：从 SC_patched 重解码每条记录的文本区，与译文逐字比对。
    返回 (ok, skipped, bad, missing, lines[])。
      ok      = 逐字匹配（成功回写）
      skipped = 区字节与原文相同（sc_bin_writer 因溢出/缺字保留了原文 → 仍是日文）
      bad     = 既不等于译文也不等于原文（异常，需排查）
      missing = 译文有但 export 无此 id
    """
    gm = json.load(open(MAPPATH, encoding='utf-8'))
    idx2char = {int(k): v for k, v in gm.items()}
    idx2char.update(TAIL_MAP)
    alloc = json.load(open(alloc_path, encoding='utf-8'))
    idx2char_alloc = {v: k for k, v in alloc.items()}   # index->中文字（含新造字+标点替换）

    def decode_idx(i):
        if i == SPACE:
            return ""
        if i in idx2char_alloc:                 # 优先：本次分配的中文字
            return idx2char_alloc[i]
        if i in idx2char:                       # 退回：字库原映射（说明该 token 未被改）
            return idx2char[i]
        return "?<%d>" % i

    exp = {str(r["id"]): r for r in json.load(open(export_path, encoding='utf-8'))}
    data = open(sc_patched, 'rb').read()

    ok = skipped = bad = 0
    missing = []
    lines = []
    for rid, cn in translation.items():
        if rid.startswith("_"):
            continue
        if rid not in exp:
            missing.append(rid)
            continue
        rec = exp[rid]
        raw = rec["raw_int16"]
        bs = int(rec["offset"], 16) + 8
        toks = [data[bs + k*2] | (data[bs + k*2 + 1] << 8) for k in range(len(raw))]
        # 按 FFFE 切行，解码
        segs, cur = [], []
        for v in toks:
            if v == FFFE:
                segs.append(cur); cur = []
            else:
                cur.append(v)
        if cur:
            segs.append(cur)
        decoded = "\n".join("".join(decode_idx(i) for i in s) for s in segs)
        if decoded == cn:
            ok += 1
        elif toks == raw:
            skipped += 1
            lines.append(("skip", rid, decoded))
        else:
            bad += 1
            lines.append(("bad", rid, decoded, cn))
    return ok, skipped, bad, missing, lines


def main():
    ap = argparse.ArgumentParser(description="离线汉化管线收口（build_alloc→inject-map→sc_bin_writer→自验）")
    ap.add_argument("translation", help="translation.json {id: 中文text(可含\\n)}")
    ap.add_argument("--out-dir", default=os.path.join(DATA_DIR, "build"), help="产物目录")
    ap.add_argument("--sc", default=SCPATH, help="原 SC.BIN 路径")
    ap.add_argument("--export", default=EXPORT, help="sc_text_export_v2.json")
    ap.add_argument("--font", default=None, help="字形 TTF（默认自动探测）")
    ap.add_argument("--pr", action="store_true", help="同时生成 PR_patched.BIN（菜单字体）")
    ap.add_argument("--elf", default=None, help="ELF 翻译文件（列表格式），字符纳入分配")
    ap.add_argument("--elf-bin", default=None,
                    help="原版 ELF 二进制路径（build_alloc 预留 EXTRA 曲名表槽位；缺省自动探测 data/ 或 Game1/）")
    ap.add_argument("--speakers", default=None,
                    help="讲话人译名表 speaker_names.json：其用字纳入分配，并在 ③ 之后回写名牌块")
    ap.add_argument("--verbose", action="store_true",
                    help="输出子步骤逐记录详情（默认仅输出汇总和有限失败详情）")
    args = ap.parse_args()
    args.font = args.font or detect_font(["simhei.ttf", "simsun.ttc", "msyh.ttc"])
    if not args.font:
        raise SystemExit("!! 未指定 --font，且未自动找到可用中文字体")

    od = os.path.abspath(args.out_dir)
    os.makedirs(od, exist_ok=True)
    trans_path = os.path.abspath(args.translation)
    sc_path = os.path.abspath(args.sc)
    export_path = os.path.abspath(args.export)
    alloc   = os.path.join(od, "alloc.json")
    newg    = os.path.join(od, "new_glyphs.json")
    lt_out  = os.path.join(od, "LT_patched.BIN")
    pr_out  = os.path.join(od, "PR_patched.BIN")
    sc_out  = os.path.join(od, "SC_patched.BIN")

    inj = tool_path("chinese_glyph_injector.py")

    # ① 字集分析 + 槽分配（--elf 让 ELF 独有字也纳入分配）
    alloc_cmd = [PY, tool_path("build_alloc.py"), trans_path,
                 "--out-alloc", alloc, "--out-new", newg,
                 # 全量管线：SC/选择/ELF 全部回写（闭环自验保证），回收已回写的原日文槽，
                 # 为 EXTRA 曲名表槽位预留腾出容量。
                 "--reclaim-translated"]
    if args.elf:
        alloc_cmd += ["--elf", os.path.abspath(args.elf)]
    if args.elf_bin:
        alloc_cmd += ["--elf-bin", os.path.abspath(args.elf_bin)]
    else:
        cand = os.path.join(os.path.dirname(DATA_DIR), "Game1", "SLPM_662.03")
        if os.path.isfile(cand):
            alloc_cmd += ["--elf-bin", cand]
    # 讲话人名牌：无论是否给译名，build_alloc 都会扫描原版 SC.BIN 预留未译名牌的槽位。
    alloc_cmd += ["--sc-bin", sc_path]
    if args.speakers:
        alloc_cmd += ["--speakers", os.path.abspath(args.speakers)]
    if args.verbose:
        alloc_cmd.append("--verbose")
    run("①alloc", alloc_cmd)

    # ② 字形注入（LT 必出；PR 可选）
    # 🔴 必须用 --alloc(全槽覆盖)而非 --new(只注入新字形)：glyph_map 对 C_reuse 槽位大面积错误
    #    (会话28: index 498 标"开"实渲"姶")，只注入新字形会让 reuse 的中文字沿用错误日文字模。
    #    --alloc 把 alloc 中所有槽位(含 reuse)用 TTF 重渲，保证每个中文字渲染正确。详见
    #    KNOWLEDGE_ARCHIVE 记忆 glyph-map-wrong-and-fix / session28-status。
    run("②inject-LT", [PY, inj, "inject-map", "--alloc", alloc,
                       "--font", args.font, "--out", lt_out])
    if args.pr:
        run("②inject-PR", [PY, inj, "inject-map", "--alloc", alloc,
                           "--font", args.font, "--out", pr_out, "--pr"])

    # ③ SC 等 token 就地回写
    sc_cmd = [PY, tool_path("sc_bin_writer.py"), trans_path, alloc,
              "--sc", sc_path, "--export", export_path, "--out", sc_out]
    if args.verbose:
        sc_cmd.append("--verbose")
    run("③sc-write", sc_cmd)

    # ③b 讲话人名牌回写（FFF0…FFFF 第三处上屏文本流，见 sc_speaker.py）
    if args.speakers:
        spk_cmd = [PY, tool_path("sc_speaker_writer.py"),
                   os.path.abspath(args.speakers), alloc,
                   "--sc", sc_out, "--orig-sc", sc_path, "--out", sc_out]
        if args.verbose:
            spk_cmd.append("--verbose")
        run("③b speaker", spk_cmd)

    # ④ 通用闭环自验
    print(f"\n{'='*60}\n[④verify] 重解码 SC_patched 逐条比对译文\n{'='*60}")
    trans = json.load(open(trans_path, encoding='utf-8'))
    total = len([k for k in trans if not k.startswith("_")])
    ok, skipped, bad, missing, lines = verify(trans, alloc, export_path, sc_out)
    shown_lines = lines if args.verbose else lines[:20]
    for kind, *rest in shown_lines:
        if kind == "skip":
            rid, dec = rest
            print(f"  ~ #{rid} 保留原文(溢出/缺字): {dec.replace(chr(10),' / ')}")
        else:
            rid, dec, cn = rest
            print(f"  ✗ #{rid} 异常\n     期望: {cn!r}\n     解码: {dec!r}")
    if len(shown_lines) < len(lines):
        print(f"  ... 另有 {len(lines) - len(shown_lines)} 条；用 --verbose 查看全部")
    if missing:
        shown_missing = missing if args.verbose else missing[:20]
        print(f"  ! export 缺 id {len(missing)} 条: {shown_missing}")
        if len(shown_missing) < len(missing):
            print(f"  ... 另有 {len(missing) - len(shown_missing)} 条；用 --verbose 查看全部")
    print(f"\n闭环结果: {ok}/{total} 逐字匹配"
          + (f"  | {skipped} 保留原文" if skipped else "")
          + (f"  | {bad} 异常" if bad else "")
          + (f"  | {len(missing)} 缺id" if missing else ""))

    # ⑤ 更新文件完整性 hash（双 64-bit 累加器，FUN_001A8400）
    print(f"\n{'='*60}\n[⑤hash] 更新文件完整性 hash\n{'='*60}")
    for p in [lt_out, sc_out] + ([pr_out] if args.pr else []):
        with open(p, 'rb+') as f:
            data = bytearray(f.read())
            body = data[:-16]
            h_hi = h_lo = 0x1111111111111111
            for i in range(0, len(body), 16):
                h_hi = (h_hi + struct.unpack_from('<Q', body, i)[0]) & 0xFFFFFFFFFFFFFFFF
                h_lo = (h_lo + struct.unpack_from('<Q', body, i+8)[0]) & 0xFFFFFFFFFFFFFFFF
            f.seek(-16, 2)
            f.write(struct.pack('<QQ', h_hi, h_lo))
        print(f"  hash 更新: {os.path.basename(p)}")

    print(f"\n产物 → {od}")
    print(f"  alloc.json / new_glyphs.json")
    print(f"  LT_patched.BIN" + ("  PR_patched.BIN" if args.pr else ""))
    print(f"  SC_patched.BIN")
    print("\n下一步：替换 ISO 内 DATA/LT.BIN(+PR.BIN)/SC.BIN，或用 inject_intro_ram.py 走 RAM 上屏复验。")

    raise SystemExit(0 if (bad == 0 and skipped == 0 and not missing) else 1)


if __name__ == "__main__":
    main()
