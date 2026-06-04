# FRAGMENTS BLUE (SLPM_662.03) 汉化工具包

PS2 冒险游戏 FRAGMENTS BLUE 的中文汉化工具。

## ⚠️ 重要说明

本仓库**不包含游戏数据文件**（受版权保护）。你需要自己从游戏光盘提取以下文件到 `data/` 目录：

| 文件 | 大小 | 说明 |
|------|------|------|
| `SLPM_662.03` | 1.1 MB | 游戏 ELF 主程序 |
| `LT.BIN` | 496 KB | 对话字库（3512 字形） |
| `PR.BIN` | 336 KB | 菜单字库（2375 字形） |
| `v5_SC.BIN` | 1.9 MB | 剧本脚本（从 ISO 中的 `SC.BIN` 复制并重命名） |

提取方法：
1. 用 `dd` 或 ISO 工具从光盘镜像提取 `DATA/` 目录下的文件
2. `SC.BIN` 需重命名为 `v5_SC.BIN`

## 目录结构

```
v7_maintenance_bundle/
├── data/                          # 数据文件
│   ├── alloc.json                 # 槽分配映射
│   ├── glyph_map_full.json        # 字形映射表（3423 字）
│   ├── punct_map.json             # 中文标点映射
│   ├── translation_full.json      # 完整译文
│   ├── choices_segments.json      # 选择画面文本
│   ├── elf_text_translated.json   # ELF 文本翻译
│   ├── elf_text_export_v2.json    # ELF 文本导出
│   ├── sc_text_export_v2.json     # SC.BIN 文本导出
│   └── new_glyphs.json            # 新造字形列表
├── tools/                         # Python 工具脚本
│   ├── bundle_paths.py            # 路径工具模块
│   ├── build_alloc.py             # 字集分析 + 槽分配
│   ├── chinese_glyph_injector.py  # 字形注入
│   ├── sc_bin_writer.py           # SC.BIN 回写
│   ├── elf_text_writer.py         # ELF 文本 patch
│   ├── choices_writer.py          # 选择画面回写
│   ├── export_text_v2.py          # 文本导出
│   ├── export_choices.py          # 选择文本导出
│   ├── make_iso.py                # ISO 构建
│   ├── run_pipeline.py            # 完整管线
│   ├── translate.py               # 翻译工作台
│   ├── build_punct_map.py         # 标点映射生成
│   └── glyph_decoder.py           # 字形解码工具
└── docs/                          # 文档
    └── KNOWLEDGE_ARCHIVE.md       # 硬知识归档
```

## 环境要求

- Python 3.13+
- Pillow（字形渲染）

## 快速开始

### 1. 准备数据文件

从游戏光盘提取 `LT.BIN`、`PR.BIN`、`SLPM_662.03` 到 `data/` 目录。将 `SC.BIN` 重命名为 `v5_SC.BIN` 后放入 `data/`。

### 2. 运行完整管线

```bash
python tools/run_pipeline.py data/translation_full.json
```

或分步执行：

```bash
# 分配字形槽
python tools/build_alloc.py

# 注入字形到 LT.BIN
python tools/chinese_glyph_injector.py inject-map --alloc data/alloc.json

# 回写 SC.BIN
python tools/sc_bin_writer.py

# 构建 ISO
python tools/make_iso.py
```

## 工具说明

| 工具 | 用途 |
|------|------|
| `run_pipeline.py` | 离线管线收口，一条命令执行全部步骤 |
| `build_alloc.py` | 字集分析 + 槽分配，输出 `alloc.json` + `new_glyphs.json` |
| `chinese_glyph_injector.py` | 从 TTF 渲染中文字形并注入 LT.BIN |
| `sc_bin_writer.py` | SC.BIN 等 token 数就地替换 |
| `elf_text_writer.py` | ELF 文本段 patch |
| `choices_writer.py` | 选择画面文本回写 |
| `export_text_v2.py` | SC.BIN 文本导出（全量 15375 条） |
| `export_choices.py` | 选择文本导出（209 段） |
| `make_iso.py` | ISO 就地扇区覆盖构建 |
| `translate.py` | 翻译工作台（拆单/校验/合并） |
| `build_punct_map.py` | 中文标点映射生成 |
| `glyph_decoder.py` | 字形解码/渲染工具 |

## 技术细节

详见 `docs/KNOWLEDGE_ARCHIVE.md`。

## 许可

本项目采用 [MIT License](LICENSE)。

工具代码可自由使用、修改和分发。游戏数据文件（LT.BIN、PR.BIN、SC.BIN、SLPM_662.03）不包含在本仓库中，版权归原作者。
