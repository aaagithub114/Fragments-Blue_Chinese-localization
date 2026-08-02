# -*- coding: utf-8 -*-
"""
build_alloc.py — 中文字集分析 + 槽分配（阶段②）

输入：translation*.json（{id: 中文text}，text 内可含 \\n）
     glyph_map_full.json（{index: char} 校正映射）+ 脚本内 TAIL_MAP
     sc_text_export_v2.json（取 raw_int16 统计全脚本"已用槽集"）
     --elf-bin 原版 ELF（预留 EXTRA 曲名表槽位，默认自动探测 data/ 或 Game1/）
输出：alloc.json     {char: index}   覆盖 C_reuse(复用现有同形字形) + C_new(新分配空槽)
     new_glyphs.json [[index, char], ...]  需用中文字体渲染并注入的新字形

分类逻辑：
  C_reuse：char 已在字库(同形 JP 汉字/符号) → 直接用其现有 index，字库不改。
  C_new  ：字库无此形(简体专有字/中文标点等) → 分配一个**真正未使用**的空槽。
           空槽 = {0..3498} − 全脚本已用槽。
           ★ 为何要"真正未使用"：小样是中日混排，其余记录仍显示日文；
             若复用假名/在用汉字槽，会连带改坏其它日文记录。全量翻译时此约束更保守、仍安全。

🔴 EXTRA 曲名表预留（2026/07/31 截图乱码根因）：
   原版 ELF 0x111C58–0x111EF0 是 EXTRA/Album 菜单的字符串表（24 首曲名 + ＮｏＤａｔａ +
   符号串），运行时**直接按字形槽号渲染**，不回写、保持日文原文。若中文字被分到这些槽
   （例如 齐→186、鱼→169、骄→159、黑→182），屏幕上就会出现 pi齐rr齐tt齐、鱼○骄黑七黑。
   因此这些槽一律硬排除：C_new 不落槽，C_reuse 的**同形复用也强制改分新槽**（保证原字模
   不被 --alloc 全槽重渲覆盖）。

🔴 --reclaim-translated（全量回收模式）：
   全量翻译（SC 15375 条 + 选择 207 段 + ELF 117 条全部回写，由 run_pipeline 闭环自验保证）
   之后，SC/选择/ELF 中原日文槽不再被引用，唯一仍按日文显示的 LT 槽只剩 EXTRA 表。
   此时 used 收敛为 {EXTRA ∪ 0}，原日文槽回收进空槽池，才能给 EXTRA 预留腾出容量。
   默认（保守）模式仍按整份剧本已用槽计算，用于小样/中日混排场景。

🔴 讲话人名牌预留（2026/08/02 名牌乱字根因）：
   上面"原日文槽不再被引用"的前提**曾经是错的**：SC.BIN 的 FFF0…FFFF 讲话人名牌块是
   第三处上屏文本流，既不在 sc_text_export_v2.json 的 raw_int16 里（used_slots() 看不见），
   也没有任何回写器处理。全量回收把 沢/騎/須/駿/馬/気/間/険/機/懐/達 的槽改分给中文字后，
   3479 处名牌渲染成乱字（矢沢百花→矢讴百花、須藤駿馬→络藤玷飞）。
   现在一律扫描原版 SC.BIN 的名牌块：有中文译名（--speakers，由 sc_speaker_writer 回写）
   的块可回收，其余块的槽位在两种模式下都强制预留。

用法：
  python build_alloc.py translation_sample.json
  python build_alloc.py translation_full.json --elf data/elf_text_translated.json \
      --reclaim-translated --elf-bin Game1/SLPM_662.03
"""
import json, io, os, sys, argparse, struct
from bundle_paths import data_path, BUNDLE_ROOT
import sc_speaker
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

MAPPATH = data_path("glyph_map_full.json")
EXPORT = data_path("sc_text_export_v2.json")
PUNCTMAP = data_path("punct_map.json")
MAX_INDEX = 3498   # 渲染器有效 index 0..3498

# EXTRA 曲名表区间（原版 ELF 文件偏移，运行时验证过的字符串表）
ELF_EXTRA_START = 0x111C58
ELF_EXTRA_END   = 0x111EF0   # 24 首曲名(0x111C58–0x111E9A) + ＮｏＤａｔａ(0x111EA0) + 符号串(0x111EB0–0x111EF0)

# 章节选择标题表（0x109880–0x109C70，字形索引数组，FFFF 分隔）
# 这些标题是日文固定文本，不翻译，但槽被重分配后会渲染乱字。
# 参见 docs/KNOWLEDGE_ARCHIVE.md §2.2「三处上屏文本流」之后续。
ELF_CHAPTER_TITLE_START = 0x109880
ELF_CHAPTER_TITLE_END   = 0x109C70

TAIL_MAP = {3456:"—",3457:"箋",3458:"筐",3459:"綺",3460:"蛛",3461:"墟",3462:"軋",3463:"嘲",3464:"曖",3465:"眩",3466:"柩",3467:"埃",3468:"鬱",3469:"拗",3470:"囁",3471:"踵",3472:"籠",3473:"几",3474:"憑",3475:"謳",3476:"辣",3477:"嗚",3478:"焉",3479:"滲",3480:"津",3481:"遏",3482:"彷",3483:"佛",3484:"挪",3485:"揄",3486:"慎",3487:"嗅",3488:"丼",3489:"瞞",3490:"磔",3491:"峙",3492:"儚",3493:"遽",3494:"茫",3495:"枷",3496:"噪",3497:"踪",3498:"杞"}


def load_reverse_map():
    """char -> 最小 index。合并 glyph_map_full + TAIL_MAP。"""
    m = json.load(open(MAPPATH, encoding='utf-8'))
    idx2char = {int(k): v for k, v in m.items()}
    idx2char.update(TAIL_MAP)
    rev = {}
    for idx, ch in sorted(idx2char.items()):
        if ch in (None, "", "　"):       # 跳过全角空格/空
            continue
        if ch not in rev:
            rev[ch] = idx                # 第一个(最小)index 优先
    # 并入中文标点对照表(会话21)：把中文惯用码点(— · 等字库无的)映到符号区同形 index，
    # 否则会被误判为 C_new 去新造一个重复标点字形。
    try:
        pm = json.load(open(PUNCTMAP, encoding='utf-8'))
        for ch, idx in pm.items():
            rev.setdefault(ch, idx)
    except FileNotFoundError:
        pass
    return rev, idx2char


def used_slots():
    """全脚本已用字形槽集合（raw_int16 中 0..MAX_INDEX 的值）。"""
    data = json.load(open(EXPORT, encoding='utf-8'))
    used = set()
    for r in data:
        for v in r.get("raw_int16", []):
            if 0 <= v <= MAX_INDEX:
                used.add(v)
    return used


def elf_extra_slots(path):
    """原版 ELF EXTRA 区间内出现的字形槽号集合（0..MAX_INDEX）。"""
    with open(path, 'rb') as f:
        data = f.read()
    slots = set()
    for o in range(ELF_EXTRA_START, min(ELF_EXTRA_END, len(data) - 1), 2):
        v = struct.unpack_from('<H', data, o)[0]
        if 0 <= v <= MAX_INDEX:
            slots.add(v)
    return slots


def elf_chapter_title_slots(path):
    """ELF 章节选择标题表（0x109880–0x109C70）所有字形槽号。

    这些标题是日文固定文本（「故郷へ」「紙飛行機」「衝撃的な出会い」等），
    不翻译，但槽被重分配后会渲染成乱字。必须永久预留。
    """
    with open(path, 'rb') as f:
        data = f.read()
    slots = set()
    for o in range(ELF_CHAPTER_TITLE_START, min(ELF_CHAPTER_TITLE_END, len(data) - 1), 2):
        v = struct.unpack_from('<H', data, o)[0]
        if 0 <= v <= MAX_INDEX:
            slots.add(v)
    return slots


def find_elf_bin():
    """探测原版 ELF 二进制：data/SLPM_662.03 → Game1/SLPM_662.03。"""
    for cand in (data_path("SLPM_662.03"),
                 os.path.join(BUNDLE_ROOT, "Game1", "SLPM_662.03")):
        if os.path.isfile(cand):
            return cand
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("translation")
    ap.add_argument("--out-alloc", default=data_path("alloc.json"))
    ap.add_argument("--out-new", default=data_path("new_glyphs.json"))
    ap.add_argument("--no-reserve-zero", dest="reserve_zero", action="store_false",
                    default=True,
                    help="允许把 index 0 分配给中文字（默认禁止，见 pool 注释）")
    ap.add_argument("--elf", default=None,
                    help="ELF 翻译文件（列表格式），扫描其字符纳入分配")
    ap.add_argument("--elf-bin", default=None,
                    help="原版 ELF 二进制路径，用于预留 EXTRA 曲名表槽位（缺省自动探测 data/ 或 Game1/）")
    ap.add_argument("--reclaim-translated", action="store_true",
                    help="全量翻译模式：SC/选择/ELF 已全部回写，原日文槽除 EXTRA 表外不再被引用，可回收")
    ap.add_argument("--speakers", default=None,
                    help="讲话人译名表 speaker_names.json {日文名:中文名}，其用字纳入分配、"
                         "其名牌槽位可回收（由 sc_speaker_writer.py 回写）")
    ap.add_argument("--sc-bin", default=None,
                    help="原版 SC.BIN 路径，用于扫描讲话人名牌块并预留未译名牌的槽位"
                         "（缺省自动探测 data/v5_SC.BIN 或 Game1/DATA/SC.BIN）")
    ap.add_argument("--verbose", action="store_true",
                    help="输出完整字符表和复用抽查（默认仅输出汇总）")
    args = ap.parse_args()

    trans = json.load(open(args.translation, encoding='utf-8'))
    rev, idx2char = load_reverse_map()
    script_used = used_slots()

    # ── EXTRA 曲名表槽位预留 ──
    extra = set()
    if args.elf_bin:
        if not os.path.isfile(args.elf_bin):
            print(f"!! --elf-bin 不存在: {args.elf_bin}", file=sys.stderr)
            sys.exit(2)
        extra = elf_extra_slots(args.elf_bin)
    else:
        cand = find_elf_bin()
        if cand:
            extra = elf_extra_slots(cand)
        else:
            print("!! 未找到原版 ELF，无法预留 EXTRA 曲名表槽位（可传 --elf-bin）",
                  file=sys.stderr)

    # ── 讲话人名牌槽位预留（第三处上屏文本流，见文件头注释）──
    speaker_names = {}
    if args.speakers:
        speaker_names = {k: v for k, v in
                         json.load(open(args.speakers, encoding='utf-8')).items()
                         if not k.startswith("_")}
    sc_bin = args.sc_bin or sc_speaker.find_sc_bin()
    speaker_keep = set()
    if sc_bin and os.path.isfile(sc_bin):
        speaker_keep = sc_speaker.reserved_slots(open(sc_bin, 'rb').read(),
                                                 set(speaker_names), idx2char)
    else:
        print("!! 未找到原版 SC.BIN，无法预留讲话人名牌槽位（可传 --sc-bin）",
              file=sys.stderr)

    # ── ELF 固定文本预留（章节标题表等，日文不翻译，槽不能挪用）──
    elf_bin_path = args.elf_bin or find_elf_bin()
    elf_fixed_keep = set()
    if elf_bin_path and os.path.isfile(elf_bin_path):
        elf_fixed_keep = elf_chapter_title_slots(elf_bin_path)
        # 将来可在此追加其他 ELF 固定文本区的槽位扫描
    else:
        print("!! 未找到原版 ELF，无法预留章节标题槽位（可传 --elf-bin）",
              file=sys.stderr)

    if args.reclaim_translated:
        # 全量翻译：SC 对话/选择/ELF 全部回写后，原日文槽除 EXTRA 表与未译名牌外不再被引用。
        used = {0} | set(extra) | speaker_keep | elf_fixed_keep
    else:
        used = script_used | set(extra) | speaker_keep | elf_fixed_keep

    # 唯一中文字集（去掉 \n 和说明键）
    chars = set()
    for k, v in trans.items():
        if k.startswith("_"):
            continue
        for ch in v:
            if ch != "\n":
                chars.add(ch)

    # 并入 ELF 译文中的字符（避免 ELF 独有字漏分配）
    if args.elf:
        elf_data = json.load(open(args.elf, encoding='utf-8'))
        if isinstance(elf_data, list):
            for item in elf_data:
                for line in item.get("cn", []):
                    for ch in line:
                        if ch != "\n":
                            chars.add(ch)
        elif isinstance(elf_data, dict):
            for k, v in elf_data.items():
                if k.startswith("_"):
                    continue
                for ch in str(v):
                    if ch != "\n":
                        chars.add(ch)

    # 并入讲话人中文译名用字（名牌由 sc_speaker_writer.py 回写，缺字会被判 overflow 保留日文）
    for zh in speaker_names.values():
        for ch in zh:
            if ch != "\n":
                chars.add(ch)

    # ── 第1遍：分出 C_reuse / C_new，收集 reuse 占用的 index ──
    # 🔴 原槽落在 EXTRA 预留区的字符（即使字库同形）也强制进 C_new：保证 EXTRA 槽位
    #    不在 alloc.json 中，注入器 --alloc 全槽重渲时不会覆盖这些槽的原始日文字模。
    reuse_list, new_list = [], []
    reuse_idx = set()
    for ch in sorted(chars):
        if ch in rev and rev[ch] not in extra:
            reuse_list.append(ch)
            reuse_idx.add(rev[ch])
        else:
            new_list.append(ch)

    # 空槽池：真正未使用的槽，全量中文翻译后所有非脚本槽可安全回收。
    # 优先级：汉字区(491..3455) > 尾段(3456..3498) > 假名区(208..490) > 符号区(0..207)。
    # ★ 须排除 reuse_idx：C_reuse 字形已有 index，C_new 不能分配到同一 index。
    # 🔴 index 0 必须硬排除：回写器用它做等 token 补白（sc_bin_writer/choices_writer 的
    #    SPACE=0），槽 0 一旦被写入字模，全部补白位会渲染成那个字。会话33 实测 v9 的
    #    LT 槽0=孪，导致选项行尾出现 5/2/4 个「孪」。仅靠 used 集合排除不可靠——那取决
    #    于 export 是否恰好含 index 0。
    reserved = {0} if args.reserve_zero else set()

    def pool(lo, hi):
        return [i for i in range(lo, hi + 1)
                if i not in used and i not in reuse_idx and i not in reserved
                and i not in extra]   # EXTRA 预留槽硬排除（used 未包含时也生效）
    free = pool(491, 3455) + pool(3456, 3498) + pool(208, 490) + pool(0, 207)
    free_iter = iter(free)

    # ── 第2遍：定稿 alloc ──
    alloc = {}
    new_glyphs = []
    for ch in reuse_list:
        alloc[ch] = rev[ch]
    for ch in new_list:
        try:
            idx = next(free_iter)
        except StopIteration:
            hint = ("（EXTRA 曲名表预留占用了部分空槽；全量翻译场景可加 --reclaim-translated "
                    "回收已回写的原日文槽）" if extra else "")
            print(f"!! 空槽耗尽，无法为 '{ch}' 分配 {hint}", file=sys.stderr)
            sys.exit(2)
        alloc[ch] = idx
        new_glyphs.append([idx, ch])

    json.dump(alloc, open(args.out_alloc, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(new_glyphs, open(args.out_new, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    print(f"唯一中文字: {len(chars)}")
    print(f"  C_reuse(复用现有字形): {len(reuse_list)}")
    print(f"  C_new(需造新字形):     {len(new_list)}")
    print(f"全脚本已用槽: {len(script_used)}  空槽池: {len(free)}  余量: {len(free)-len(new_list)}")
    if extra:
        mode = "全量回收模式" if args.reclaim_translated else "保守模式"
        print(f"EXTRA 曲名表预留槽: {len(extra)}（{mode}）")
    print(f"讲话人名牌预留槽: {len(speaker_keep)}"
          f"（已提供译名 {len(speaker_names)} 个）")
    print(f"ELF 固定文本预留槽: {len(elf_fixed_keep)}（章节标题表）")
    print(f"输出: {args.out_alloc} / {args.out_new}")
    if args.verbose:
        print(f"C_reuse 字符: {''.join(reuse_list)}")
        print(f"C_new 字符: {''.join(new_list)}")
        print("复用抽查:", [(c, alloc[c], idx2char.get(alloc[c])) for c in reuse_list[:8]])


if __name__ == "__main__":
    main()
