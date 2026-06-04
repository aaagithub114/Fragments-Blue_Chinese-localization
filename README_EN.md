# FRAGMENTS BLUE (SLPM_662.03) Localization Toolkit

Chinese localization tools for the PS2 adventure game FRAGMENTS BLUE.

## ⚠️ Important

This repository **does not include game data files** (copyright protected). You need to extract the following files from the game disc into the `data/` directory:

| File | Size | Description |
|------|------|-------------|
| `SLPM_662.03` | 1.1 MB | Game ELF executable |
| `LT.BIN` | 496 KB | Dialogue font (3512 glyphs) |
| `PR.BIN` | 336 KB | Menu font (2375 glyphs) |
| `v5_SC.BIN` | 1.9 MB | Script file (copy `SC.BIN` from ISO and rename) |

Extraction method:
1. Use `dd` or an ISO tool to extract files from the `DATA/` directory in the disc image
2. Rename `SC.BIN` to `v5_SC.BIN`

## Directory Structure

```
v7_maintenance_bundle/
├── data/                          # Data files
│   ├── alloc.json                 # Slot allocation mapping
│   ├── glyph_map_full.json        # Glyph mapping table (3423 chars)
│   ├── punct_map.json             # Chinese punctuation mapping
│   ├── translation_full.json      # Full translation
│   ├── choices_segments.json      # Choice screen text
│   ├── elf_text_translated.json   # ELF text translation
│   ├── elf_text_export_v2.json    # ELF text export
│   ├── sc_text_export_v2.json     # SC.BIN text export
│   └── new_glyphs.json            # New glyph list
├── tools/                         # Python scripts
│   ├── bundle_paths.py            # Path utility module
│   ├── build_alloc.py             # Character set analysis + slot allocation
│   ├── chinese_glyph_injector.py  # Glyph injection
│   ├── sc_bin_writer.py           # SC.BIN writer
│   ├── elf_text_writer.py         # ELF text patcher
│   ├── choices_writer.py          # Choice screen writer
│   ├── export_text_v2.py          # Text exporter
│   ├── export_choices.py          # Choice text exporter
│   ├── make_iso.py                # ISO builder
│   ├── run_pipeline.py            # Full pipeline runner
│   ├── translate.py               # Translation workbench
│   ├── build_punct_map.py         # Punctuation mapping generator
│   └── glyph_decoder.py           # Glyph decoder/renderer
└── docs/                          # Documentation
    └── KNOWLEDGE_ARCHIVE.md       # Technical knowledge base
```

## Requirements

- Python 3.13+
- Pillow (for glyph rendering)

## Quick Start

### 1. Prepare Data Files

Extract `LT.BIN`, `PR.BIN`, `SLPM_662.03` from the game disc into the `data/` directory. Rename `SC.BIN` to `v5_SC.BIN` and place it in `data/`.

### 2. Run the Full Pipeline

```bash
python tools/run_pipeline.py data/translation_full.json
```

Or run step by step:

```bash
# Analyze character set and allocate slots
python tools/build_alloc.py

# Inject glyphs into LT.BIN
python tools/chinese_glyph_injector.py inject-map --alloc data/alloc.json

# Write back to SC.BIN
python tools/sc_bin_writer.py

# Build ISO
python tools/make_iso.py
```

## Tool Reference

| Tool | Purpose |
|------|---------|
| `run_pipeline.py` | Pipeline orchestrator, runs all steps in one command |
| `build_alloc.py` | Character set analysis + slot allocation, outputs `alloc.json` + `new_glyphs.json` |
| `chinese_glyph_injector.py` | Renders Chinese glyphs from TTF and injects into LT.BIN |
| `sc_bin_writer.py` | SC.BIN in-place token replacement |
| `elf_text_writer.py` | ELF text segment patcher |
| `choices_writer.py` | Choice screen text writer |
| `export_text_v2.py` | SC.BIN text exporter (all 15375 records) |
| `export_choices.py` | Choice text exporter (209 segments) |
| `make_iso.py` | ISO sector-overwrite builder |
| `translate.py` | Translation workbench (split/validate/merge) |
| `build_punct_map.py` | Chinese punctuation mapping generator |
| `glyph_decoder.py` | Glyph decoder/renderer tool |

## Technical Details

See `docs/KNOWLEDGE_ARCHIVE.md`.

## License

This project is licensed under the [MIT License](LICENSE).

Tool code may be freely used, modified, and distributed. Game data files (LT.BIN, PR.BIN, SC.BIN, SLPM_662.03) are not included in this repository and remain the property of the original copyright holders.
