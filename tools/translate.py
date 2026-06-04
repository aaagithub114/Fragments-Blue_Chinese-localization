# -*- coding: utf-8 -*-
"""
translate.py — 规模化翻译工作台（会话22）

翻译内容本身只能由人/LLM 产出；本工具不做"自动翻译"，它是**把待译记录拆成可填的工作单 +
用二进制硬约束校验回填**的脚手架，让翻译能分块进行、错误能被机械拦截、产物直接喂给
run_pipeline.py。（会话26：export 修复后 sc_text_export_v2.json=15375 条，区1 id 0–8445 待译、
区2 id 8446–15374 旧译已覆盖；本工具按 export 动态读取，与区无关。）

下游契约（已从 build_alloc.py / sc_bin_writer.py 源码确认）：
  translation.json = { "<id>": "中文串(\\n 换行)", ... }   # 值是字符串；'_' 开头键被忽略
硬约束（来自 sc_bin_writer 等 token 就地替换）：
  ① 中文行数 == 原文行数（FFFE 切出的行数）。
  ② 每行中文字数 ≤ 该行原 token 数（caps[i]，逐行；非 layout 最大宽）。
  ③ 每个中文字/标点 = 1 token；标点走符号区(build_alloc 已并 punct_map)。
全部 15375 条文本区均"纯字形 index+FFFE"(0 条夹控制码) → 全可走 MVP。

三个子命令构成"拆单 → 人/LLM 翻译 → 校验合并"闭环：

  # 1) 拆单：导出分块工作单（每块 N 条，含日文行 + 每行 cap + 空 cn 槽）
  python translate.py template --chunk 50 --out-dir ../translation/chunks

  # 2) 翻译：在新上下文里逐块打开 chunk_XXXX.json，把每条 "cn" 的空串按行填中文
  #         （读 "jp" 各行 + "caps" 上限；行数必须等于 caps 长度；每行 ≤ 对应 cap）

  # 3) 校验+合并：检查所有已填块，违规列出，合规者合并成 translation.json
  python translate.py validate ../translation/chunks            # 只报错不写
  python translate.py merge    ../translation/chunks --out translation.json

  # 进度/字集统计（估算新造字形数）
  python translate.py stats --chunks ../translation/chunks
  python translate.py stats translation.json
"""
import json, sys, os, argparse, glob

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')

from bundle_paths import data_path
EXPORT = data_path("sc_text_export_v2.json")
MAPPATH = data_path("glyph_map_full.json")
PUNCTMAP = data_path("punct_map.json")
FFFE = 0xFFFE


def split_lines(raw):
    """raw_int16 按 FFFE 切行 → [[tok,...], ...]（不含 FFFE）。"""
    lines, cur = [], []
    for v in raw:
        if v == FFFE:
            lines.append(cur); cur = []
        else:
            cur.append(v)
    if cur:
        lines.append(cur)
    return lines


def load_export():
    return json.load(open(EXPORT, encoding='utf-8'))


def load_reverse():
    """char->index（glyph_map + punct），用于 stats 估算 C_new。与 build_alloc 同口径。"""
    m = json.load(open(MAPPATH, encoding='utf-8'))
    rev = {}
    for idx, ch in sorted(((int(k), v) for k, v in m.items())):
        if ch not in (None, "", "　") and ch not in rev:
            rev[ch] = idx
    try:
        for ch, idx in json.load(open(PUNCTMAP, encoding='utf-8')).items():
            rev.setdefault(ch, idx)
    except FileNotFoundError:
        pass
    return rev


# ── template ──────────────────────────────────────────────────────────
def cmd_template(args):
    exp = load_export()
    if args.ids:
        want = {s.strip() for s in args.ids.split(",") if s.strip()}
        exp = [r for r in exp if str(r["id"]) in want]
    recs = []
    for r in exp:
        raw = r["raw_int16"]
        lines = split_lines(raw)
        caps = [len(x) for x in lines]
        if sum(caps) == 0:          # 空文本（纯换行/空）跳过，不需翻译
            continue
        # 日文行用 export 的 text 字段切；若行数与 caps 不符则以 caps 占位
        jp = (r.get("text") or "").split("\n")
        if len(jp) != len(caps):
            jp = (jp + [""] * len(caps))[:len(caps)]
        recs.append({
            "id": str(r["id"]),
            "speaker": r.get("speaker", ""),
            "choice": bool(r.get("choice")),
            "layout": r["layout"],
            "caps": caps,
            "jp": jp,
            "cn": ["" for _ in caps],   # ← 待填：逐行中文，行数固定 = len(caps)
        })
    os.makedirs(args.out_dir, exist_ok=True)
    n = args.chunk
    nchunks = (len(recs) + n - 1) // n
    for c in range(nchunks):
        part = recs[c*n:(c+1)*n]
        p = os.path.join(args.out_dir, f"chunk_{c+1:04d}.json")
        json.dump(part, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # 清单：所有 id + 是否选项，便于追踪覆盖
    manifest = {"total": len(recs), "chunk_size": n, "chunks": nchunks,
                "ids": [r["id"] for r in recs]}
    json.dump(manifest, open(os.path.join(args.out_dir, "_manifest.json"), 'w',
              encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f"拆单完成：{len(recs)} 条可译 → {nchunks} 块(每块{n}) → {args.out_dir}")
    print(f"  跳过空文本若干；选项(choice)记录 {sum(r['choice'] for r in recs)} 条已标记")


# ── validate ──────────────────────────────────────────────────────────
def validate_records(recs, rev=None):
    """返回 (ok, incomplete, errors[])。errors 项=(id,行号或'-',原因)。"""
    ok = incomplete = 0
    errors = []
    for r in recs:
        caps, cn = r["caps"], r.get("cn", [])
        rid = r["id"]
        if len(cn) != len(caps):
            errors.append((rid, "-", f"行数不符(原{len(caps)}/译{len(cn)})")); continue
        blank = [i for i, s in enumerate(cn) if s == ""]
        bad = False
        for i, (cap, s) in enumerate(zip(caps, cn)):
            if len(s) > cap:
                errors.append((rid, i, f"行溢出({len(s)}>{cap}): {s}")); bad = True
            if rev is not None:
                for ch in s:
                    if ch not in rev:
                        pass  # C_new 由 build_alloc 分配，不算错；此处不报
        if bad:
            continue
        if blank:
            incomplete += 1
        else:
            ok += 1
    return ok, incomplete, errors


def load_chunks(path):
    """path 可为目录(读 chunk_*.json)或单文件。返回 records 列表。"""
    recs = []
    if os.path.isdir(path):
        for p in sorted(glob.glob(os.path.join(path, "chunk_*.json"))):
            recs.extend(json.load(open(p, encoding='utf-8')))
    else:
        recs = json.load(open(path, encoding='utf-8'))
    return recs


def cmd_validate(args):
    recs = load_chunks(args.path)
    rev = load_reverse()
    ok, incomplete, errors = validate_records(recs, rev)
    print(f"校验 {len(recs)} 条：合规且已填 {ok} | 未填完 {incomplete} | 违规 {len(errors)}")
    for rid, ln, why in errors[:200]:
        print(f"  ✗ #{rid} 行{ln}: {why}")
    if len(errors) > 200:
        print(f"  …余 {len(errors)-200} 条违规")
    raise SystemExit(1 if errors else 0)


# ── merge ─────────────────────────────────────────────────────────────
def cmd_merge(args):
    recs = load_chunks(args.path)
    ok, incomplete, errors = validate_records(recs)
    if errors:
        print(f"!! 有 {len(errors)} 条违规，先 validate 修复再 merge")
        for rid, ln, why in errors[:50]:
            print(f"  ✗ #{rid} 行{ln}: {why}")
        raise SystemExit(1)
    trans = {}
    skipped = 0
    for r in recs:
        cn = r.get("cn", [])
        if any(s == "" for s in cn):       # 未填完的整条跳过（不回写）
            skipped += 1; continue
        trans[r["id"]] = "\n".join(cn)
    trans["_note"] = f"translate.py merge：{len(trans)} 条已译（共 {len(recs)} 工作单，{skipped} 未填完跳过）"
    json.dump(trans, open(args.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    real = len([k for k in trans if not k.startswith("_")])
    print(f"合并 → {args.out}：{real} 条已译，{skipped} 未填完跳过")
    print("下一步：python run_pipeline.py %s --out-dir build" % os.path.basename(args.out))


# ── stats ─────────────────────────────────────────────────────────────
def cmd_stats(args):
    rev = load_reverse()
    if args.chunks:
        recs = load_chunks(args.chunks)
        ok, incomplete, errors = validate_records(recs, rev)
        filled = [r for r in recs if r.get("cn") and all(s != "" for s in r["cn"])]
        chars = set("".join("".join(r["cn"]) for r in filled))
        total_export = len([r for r in load_export()
                             if sum(len(x) for x in split_lines(r["raw_int16"])) > 0])
        print(f"工作单 {len(recs)} 条；已填完 {len(filled)} / 可译总数 {total_export}"
              f"（覆盖 {len(filled)*100//max(1,total_export)}%）")
    else:
        trans = json.load(open(args.translation, encoding='utf-8'))
        items = {k: v for k, v in trans.items() if not k.startswith("_")}
        chars = set("".join(items.values())) - {"\n"}
        print(f"translation.json：{len(items)} 条")
    cn_new = sorted(ch for ch in chars if ch != "\n" and ch not in rev)
    print(f"唯一字符 {len([c for c in chars if c!=chr(10)])}：复用 {len([c for c in chars if c!=chr(10)])-len(cn_new)}"
          f" | 需新造字形 {len(cn_new)}")
    if cn_new:
        print("  新造字示例:", "".join(cn_new[:60]) + ("…" if len(cn_new) > 60 else ""))


def main():
    ap = argparse.ArgumentParser(description="规模化翻译工作台（拆单/校验/合并/统计）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pt = sub.add_parser("template", help="从 export 导出分块翻译工作单")
    pt.add_argument("--chunk", type=int, default=50)
    pt.add_argument("--out-dir", default=os.path.join(ROOT, "..", "translation", "chunks"))
    pt.add_argument("--ids", help="只导出这些 id（逗号分隔），默认全部")
    pt.set_defaults(func=cmd_template)

    pv = sub.add_parser("validate", help="校验已填工作单（行数/逐行 cap）")
    pv.add_argument("path", help="chunks 目录或单个 chunk 文件")
    pv.set_defaults(func=cmd_validate)

    pm = sub.add_parser("merge", help="合规工作单合并成 translation.json")
    pm.add_argument("path", help="chunks 目录或单文件")
    pm.add_argument("--out", default=os.path.join(ROOT, "translation.json"))
    pm.set_defaults(func=cmd_merge)

    ps = sub.add_parser("stats", help="覆盖/字集统计（估新造字形数）")
    ps.add_argument("translation", nargs="?", help="translation.json（与 --chunks 二选一）")
    ps.add_argument("--chunks", help="chunks 目录（统计填写进度）")
    ps.set_defaults(func=cmd_stats)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
