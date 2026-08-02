# CLAUDE.md

This file provides guidance to Claude Code when working with this repository.

## What this repository is

PS2 冒险游戏 **Pieta (ピエタ)** 的中文汉化（汉化）工具和数据文件。disc ID `SLPM_662.03`。通过编辑游戏数据文件实现静态 patch（非重编译）。

## 目录结构

```
├── data/              # 翻译数据 + 字库原始文件
│   ├── LT.BIN         # 对话字库（505,856 B，3512 字形，无头部）
│   ├── PR.BIN         # 菜单字库（342,016 B，2375 字形，16B 头部）
│   ├── SLPM_662.03    # 游戏 ELF
│   ├── alloc.json     # 字形槽分配 {char: index}
│   ├── glyph_map_full.json  # 字形索引→字符映射（3423 字）
│   ├── translation_full.json  # SC.BIN 对话翻译 {id: 中文}
│   ├── choices_segments.json  # 选择画面翻译
│   ├── speaker_names.json     # 讲话人名牌翻译 {日文名: 中文名}
│   ├── elf_text_translated.json  # ELF 文本翻译（列表格式）
│   ├── sc_text_export_v2.json   # SC.BIN 导出原文（管线用）
│   ├── elf_text_export_v2.json  # ELF 导出原文（管线用）
│   └── punct_map.json         # 中文标点映射
├── tools/             # Python 工具脚本（独立运行，无包管理）
│   ├── build_alloc.py         # 字集分析 + 槽分配
│   ├── chinese_glyph_injector.py  # TTF→LT.BIN 字形注入
│   ├── sc_bin_writer.py       # SC.BIN 等 token 回写
│   ├── choices_writer.py      # 选择画面回写
│   ├── sc_speaker.py          # 讲话人名牌块扫描（共享）
│   ├── sc_speaker_writer.py   # 讲话人名牌回写
│   ├── elf_text_writer.py     # ELF 文本 patch
│   ├── export_text_v2.py      # SC.BIN 文本导出
│   ├── export_choices.py      # 选择文本导出
│   ├── make_iso.py            # ISO 就地扇区覆盖构建
│   ├── run_pipeline.py        # 完整管线（alloc→inject→write→verify→hash）
│   └── translate.py           # 翻译拆 chunk / 合并
├── docs/
│   └── KNOWLEDGE_ARCHIVE.md   # 反工程硬知识（格式、地址、控制码）
└── CLAUDE.md
```

## 关键格式事实（详见 `docs/KNOWLEDGE_ARCHIVE.md`）

- **LT.BIN**：无头部，glyph index `i` 在偏移 `i×144`，24×24px 2bpp LSB-first，stride 144B。🔴 旧 "header=126/128" 已被运行时验证推翻。
- **SC.BIN**：两指针表（main @0x8E98 / sub @0x13108），FF84 记录存 int16 字形索引。等 token 回写是唯一安全的修改方式。
- **渲染管线**：`SC.BIN → int16 index → LT.BIN[index×144] → 像素渲染`，不经过 SJIS/Unicode。
- **校验机制**：文件尾部 16B 为双 64-bit 累加器 hash（`0x1111111111111111` + 每 16B），`FUN_001A8400` 校验。

## 工作原则

- **禁止推断**。格式/函数/映射的结论必须来自 Ghidra 反编译或 PCSX2 运行时验证。不得基于命名、上下文推测功能。
- **运行时验证优先**。涉及字形映射、字体格式、文本提取时，PCSX2 内存读取 > 静态推导。静态分析曾多次产生错误确定性。
- **知识归档**。新的反工程结论写入 `docs/KNOWLEDGE_ARCHIVE.md`，不要新建 per-session 报告。
- **工作语言**：中文。

## 构建流程

```bash
# 完整管线（SC 对话 + 讲话人名牌 + LT 字库）
python tools/run_pipeline.py data/translation_full.json --out-dir build \
  --sc Game1/DATA/SC.BIN --export data/sc_text_export_v2.json \
  --elf data/elf_text_translated.json --speakers data/speaker_names.json

# 选择画面回写（在 SC_patched 基础上）
python tools/choices_writer.py data/choices_segments.json build/alloc.json \
  --sc build/SC_patched.BIN --out build/SC_final.BIN

# ELF 文本 patch
python tools/elf_text_writer.py data/elf_text_translated.json build/alloc.json \
  --elf Game1/SLPM_662.03 --export data/elf_text_export_v2.json --out build/SLPM_662.03_patched

# 构建 ISO
python tools/make_iso.py <orig.iso> build/Pieta_ZH.iso \
  --patch "LT.BIN=build/LT_patched.BIN" \
  --patch "SC.BIN=build/SC_final.BIN" \
  --patch "SLPM_662.03=build/SLPM_662.03_patched"
```

⚠️ `run_pipeline.py` 必须加 `--elf data/elf_text_translated.json`，否则 ELF 独有字符（如 孪/津）不会被分配到字形槽位。
⚠️ 必须加 `--speakers data/speaker_names.json`。SC.BIN 的 `FFF0…FFFF` 讲话人名牌是第三处上屏文本流，
不在 `sc_text_export_v2.json` 的 `raw_int16` 里；不传该表时名牌保留日文，而 `--reclaim-translated`
会回收这些日文槽 → 名牌渲染成乱字（矢沢百花→矢讴百花）。详见 `docs/KNOWLEDGE_ARCHIVE.md` §2.2。
⚠️ 字形注入必须用 `--alloc`（全槽覆盖），不能用 `--new`（只注入新字），否则 C_reuse 槽会沿用错误日文字模。

## Git

- 默认分支 `master`，校对分支 `proofread`
- `Game1/` 目录 gitignored（含版权文件），不提交
- 原始 ISO 不在仓库中
