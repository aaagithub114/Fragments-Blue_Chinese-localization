# -*- coding: utf-8 -*-
"""
中文字形生成+注入工具

🔴 会话16(2026/06/01)运行时更正：LT.BIN 无头部，字形 index i 在文件偏移 i×144。
   渲染器活算式 src = base(0x4B56C0) + index×144，断点实证(index 2812→扉)。
   旧"header=126"错(读偏126字节)，本工具 HEADER_SIZE 已改 0。
   ★ slot 编号 = SC.BIN/渲染器字形索引（与 glyph_map_full.json 同键）：208=ぁ 209=あ … 290=ん。
   会话15"注入slot208却改了あ"的off-by-one正是旧126偏移所致，现已消除：slot i 精确改 index i 的字形。

正确格式：
- Header: 0 bytes（offset = index×144）
- Glyph: 3512 × 144 bytes, 24×24 2bpp LSB-first
- Row order: natural u0,u1,u2

用法:
  python chinese_glyph_injector.py preview --chars "你好世界"
  python chinese_glyph_injector.py inject --chars "你好世界" --slots 208-290 --out LT_patched.BIN
  python chinese_glyph_injector.py inject-ram --chars "你好" --slots 208,209
"""
import struct
import sys
import os
import json
import argparse
from bundle_paths import data_path, detect_font

sys.stdout.reconfigure(encoding='utf-8')

# ══════════════════════════════════════════════════════════════════
# 常量 — 会话16运行时更正的正确值
# ══════════════════════════════════════════════════════════════════
HEADER_SIZE = 0            # 🔴 真值=0（offset = slot×144，slot=index）。旧126/128均错
GLYPH_COUNT = 3512
BYTES_PER_GLYPH = 144
GLYPH_WIDTH = 24
GLYPH_HEIGHT = 24

LT_BIN_PATH = data_path("LT.BIN")
PR_BIN_PATH = data_path("PR.BIN")
LT_RAM_BASE = 0x4B56C0     # LT.BIN在RAM中的基址
GLYPH_MAP_PATH = data_path("glyph_map_full.json")

# 可用于中文替换的假名槽位（游戏中不太可能用到的）
HIRAGANA_SLOTS = list(range(208, 291))   # 83 slots: ぁ-ん
KATAKANA_SLOTS = list(range(291, 377))   # 86 slots: ァ-ン
UNUSED_SLOTS = list(range(458, 491)) + list(range(3456, 3500))  # 77 slots

# 默认替换槽位：先用假名区，再用未使用区
DEFAULT_SLOTS = HIRAGANA_SLOTS + KATAKANA_SLOTS + UNUSED_SLOTS  # 246 slots total


def load_glyph_map():
    """
    加载字形映射表

    ✅ 会话16更正：映射表本身正确（键=渲染器字形索引 index，与渲染器 src=base+index×144 一致，
       已对 209=あ/253=の/254=は/2067=千/491=亜/2812=扉 等多锚点运行时验证）。
       此前 GLYPH_MAP_ERRORS 记的"slot208=っ"实为旧 header=126 解码偏移所致的假象，非映射错误。
    """
    with open(GLYPH_MAP_PATH, 'r', encoding='utf-8') as f:
        m = json.load(f)
    return {int(k): v for k, v in m.items()}


# ══════════════════════════════════════════════════════════════════
# 字形渲染 — 从TTF生成24×24 2bpp像素
# ══════════════════════════════════════════════════════════════════

def render_char_to_pixels(char, font_path, size=22):
    """渲染单个字符为24×24像素数组（值0-3）"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("ERROR: 需要Pillow库。pip install Pillow")
        sys.exit(1)

    # 加载字体
    try:
        font = ImageFont.truetype(font_path, size)
    except Exception as e:
        print(f"ERROR: 无法加载字体 {font_path}: {e}")
        return None

    # 创建临时图像渲染字符
    img = Image.new('L', (GLYPH_WIDTH + 8, GLYPH_HEIGHT + 8), 255)
    draw = ImageDraw.Draw(img)

    # 居中绘制
    bbox = draw.textbbox((0, 0), char, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    x_offset = (GLYPH_WIDTH + 8 - text_w) // 2 - bbox[0]
    y_offset = (GLYPH_HEIGHT + 8 - text_h) // 2 - bbox[1]
    draw.text((x_offset, y_offset), char, fill=0, font=font)

    # 裁剪到24×24
    crop_x = (GLYPH_WIDTH + 8 - GLYPH_WIDTH) // 2
    crop_y = (GLYPH_HEIGHT + 8 - GLYPH_HEIGHT) // 2
    img = img.crop((crop_x, crop_y, crop_x + GLYPH_WIDTH, crop_y + GLYPH_HEIGHT))

    # 转换为2bpp (0-3)
    pixels_2d = []
    px = img.load()
    for y in range(GLYPH_HEIGHT):
        row = []
        for x in range(GLYPH_WIDTH):
            gray = px[x, y]
            if gray > 192:
                row.append(0)
            elif gray > 128:
                row.append(1)
            elif gray > 64:
                row.append(2)
            else:
                row.append(3)
        pixels_2d.append(row)

    return pixels_2d


def build_notdef_template(font_path):
    """渲染一个必然缺失的 PUA 字符，得到该 TTF 的 .notdef 空框模板字节。

    中文字体（如 simhei）对不支持的字符会渲染成空框而不是空白；
    若注入时把这些空框写进 LT.BIN，游戏里该字符会显示成空心方块。
    返回模板字节用于比对；渲染失败返回 None（此时不启用跳过逻辑）。
    """
    pixels = render_char_to_pixels('\ue000', font_path)
    if pixels is None:
        return None
    return pixels_to_glyph_bytes(pixels)


def ensure_font(font_path):
    if font_path:
        return font_path
    auto = detect_font()
    if auto:
        return auto
    print("ERROR: 未指定 --font，且未自动找到可用中文字体。")
    print("请显式传入 --font <字体路径>")
    sys.exit(2)


def pixels_to_glyph_bytes(pixels_2d):
    """
    将24×24像素数组转换为144字节的LT.BIN格式

    格式：每行3个little-endian ushort，自然序u0,u1,u2
    每个ushort包含8个像素，LSB-first 2bpp
    """
    glyph_bytes = bytearray(BYTES_PER_GLYPH)

    for row in range(GLYPH_HEIGHT):
        for ushort_idx in range(3):  # u0, u1, u2 自然序
            val = 0
            for px in range(8):
                x = ushort_idx * 8 + px
                color = pixels_2d[row][x] & 0x3
                val |= color << (px * 2)
            # 写入位置：row * 6 + ushort_idx * 2
            struct.pack_into('<H', glyph_bytes, row * 6 + ushort_idx * 2, val)

    return bytes(glyph_bytes)


def glyph_bytes_to_pixels(glyph_bytes):
    """将144字节解码为24×24像素数组"""
    pixels_2d = []
    for row in range(GLYPH_HEIGHT):
        row_pixels = []
        for ushort_idx in range(3):
            val = struct.unpack_from('<H', glyph_bytes, row * 6 + ushort_idx * 2)[0]
            for px in range(8):
                color = (val >> (px * 2)) & 0x3
                row_pixels.append(color)
        pixels_2d.append(row_pixels)
    return pixels_2d


# ══════════════════════════════════════════════════════════════════
# 预览功能
# ══════════════════════════════════════════════════════════════════

def preview_chars(chars, font_path, output_path=None):
    """预览生成的中文字形"""
    try:
        from PIL import Image
    except ImportError:
        print("ERROR: 需要Pillow库")
        sys.exit(1)

    cols = min(len(chars), 16)
    rows = (len(chars) + cols - 1) // cols
    scale = 4
    cell_w = GLYPH_WIDTH * scale + 4
    cell_h = GLYPH_HEIGHT * scale + 20

    img = Image.new('RGB', (cols * cell_w, rows * cell_h), (240, 240, 240))

    for i, char in enumerate(chars):
        col = i % cols
        row = i // cols
        base_x = col * cell_w + 2
        base_y = row * cell_h + 2

        pixels_2d = render_char_to_pixels(char, font_path)
        if pixels_2d is None:
            continue

        # 绘制像素
        for gy in range(GLYPH_HEIGHT):
            for gx in range(GLYPH_WIDTH):
                color = pixels_2d[gy][gx]
                gray = 255 - color * 85
                for sy in range(scale):
                    for sx in range(scale):
                        px_x = base_x + gx * scale + sx
                        px_y = base_y + gy * scale + sy
                        img.putpixel((px_x, px_y), (gray, gray, gray))

        # 绘制标签
        from PIL import ImageDraw
        draw = ImageDraw.Draw(img)
        label = f"{char} U+{ord(char):04X}"
        draw.text((base_x, base_y + GLYPH_HEIGHT * scale + 2), label, fill=(80, 80, 80))

    if output_path:
        img.save(output_path)
        print(f"预览已保存: {output_path}")
    else:
        img.show()

    return img


# ══════════════════════════════════════════════════════════════════
# LT.BIN文件注入
# ══════════════════════════════════════════════════════════════════

def inject_to_ltbin(chars, slots, font_path, output_path, base_ltbin=None):
    """
    将中文字形注入LT.BIN文件

    Args:
        chars: 要注入的中文字符串
        slots: 目标槽位列表
        font_path: TTF字体路径
        output_path: 输出LT.BIN路径
        base_ltbin: 基础LT.BIN路径（默认使用游戏原文件）

    Returns:
        dict: {char: slot_index} 映射表
    """
    base_ltbin = base_ltbin or LT_BIN_PATH

    # 加载原始LT.BIN
    with open(base_ltbin, 'rb') as f:
        data = bytearray(f.read())

    print(f"加载 {base_ltbin}: {len(data)} bytes")

    if len(chars) > len(slots):
        print(f"WARNING: 字符数({len(chars)})超过槽位数({len(slots)})，将截断")
        chars = chars[:len(slots)]

    mapping = {}
    injected = 0

    for i, char in enumerate(chars):
        slot = slots[i]

        # 渲染字符
        pixels_2d = render_char_to_pixels(char, font_path)
        if pixels_2d is None:
            print(f"  跳过 '{char}': 渲染失败")
            continue

        # 转换为字节
        glyph_bytes = pixels_to_glyph_bytes(pixels_2d)

        # 写入LT.BIN
        offset = HEADER_SIZE + slot * BYTES_PER_GLYPH
        data[offset:offset + BYTES_PER_GLYPH] = glyph_bytes

        mapping[char] = slot
        injected += 1

        if (i + 1) % 50 == 0:
            print(f"  已处理 {i+1}/{len(chars)}...")

    # 保存
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    with open(output_path, 'wb') as f:
        f.write(data)

    print(f"注入完成: {injected} 个字形 → {output_path}")

    # 保存映射表
    map_path = output_path.replace('.BIN', '_mapping.json').replace('.bin', '_mapping.json')
    with open(map_path, 'w', encoding='utf-8') as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)
    print(f"映射表: {map_path}")

    return mapping


# ══════════════════════════════════════════════════════════════════
# inject-map：按 {index:char} / new_glyphs 表批量注入（阶段③）
# ══════════════════════════════════════════════════════════════════

def inject_map(new_glyphs_path, font_path, output_path, base_bin=None,
               header_size=0, glyph_count=GLYPH_COUNT, alloc_path=None):
    """
    按 new_glyphs.json([[index,char],...]) 或 alloc.json({char:index}) 渲染并写入字库副本。
    若提供 alloc_path，则注入 alloc 中所有槽位（含 C_reuse）。
    """
    base_bin = base_bin or LT_BIN_PATH
    with open(base_bin, 'rb') as f:
        data = bytearray(f.read())
    print(f"加载 {base_bin}: {len(data)} bytes (header={header_size}, 容量={glyph_count}字形)")

    if alloc_path:
        alloc = json.load(open(alloc_path, encoding='utf-8'))
        new_glyphs = [[idx, ch] for ch, idx in alloc.items()]
        print(f"alloc 模式: 注入全部 {len(new_glyphs)} 个槽位（含 C_reuse）")
    else:
        new_glyphs = json.load(open(new_glyphs_path, encoding='utf-8'))
    # 字体缺字模板：渲染结果与空框一致或全空 → 跳过，保留 base 字库原有字模
    # （原版 LT.BIN 槽 142 自带完美 ♪，注入 simhei 的 .notdef 空框反而破坏了它）
    notdef = build_notdef_template(font_path)
    injected, skipped = 0, []
    for index, char in new_glyphs:
        if index < 0 or index >= glyph_count:
            skipped.append((index, char, "越界"))
            continue
        pixels = render_char_to_pixels(char, font_path)
        if pixels is None:
            skipped.append((index, char, "渲染失败"))
            continue
        gb = pixels_to_glyph_bytes(pixels)
        if notdef is not None and (gb == notdef or not any(gb)):
            skipped.append((index, char, "字体缺字形(保留原字模)"))
            continue
        off = header_size + index * BYTES_PER_GLYPH
        data[off:off + BYTES_PER_GLYPH] = gb
        injected += 1

    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    with open(output_path, 'wb') as f:
        f.write(data)
    print(f"inject-map 完成: 注入 {injected} 个新字形 → {output_path}")
    if skipped:
        print(f"  跳过 {len(skipped)}: {skipped[:10]}")
    return injected


# ══════════════════════════════════════════════════════════════════
# RAM注入（通过PCSX2 MCP）
# ══════════════════════════════════════════════════════════════════

def inject_to_ram(chars, slots, font_path):
    """
    将中文字形直接注入PCSX2内存

    需要PCSX2 MCP服务器运行
    """
    print("=== RAM注入模式 ===")
    print(f"字符: {chars}")
    print(f"槽位: {slots}")

    results = []

    for i, char in enumerate(chars):
        if i >= len(slots):
            break

        slot = slots[i]

        # 渲染字符
        pixels_2d = render_char_to_pixels(char, font_path)
        if pixels_2d is None:
            print(f"  跳过 '{char}': 渲染失败")
            continue

        # 转换为字节
        glyph_bytes = pixels_to_glyph_bytes(pixels_2d)

        # 计算RAM地址
        ram_addr = LT_RAM_BASE + HEADER_SIZE + slot * BYTES_PER_GLYPH

        results.append({
            'char': char,
            'slot': slot,
            'ram_addr': f"0x{ram_addr:08X}",
            'hex_data': glyph_bytes.hex()
        })

        print(f"  '{char}' → slot {slot} @ 0x{ram_addr:08X}")

    print()
    print("=== 生成的注入命令 ===")
    print("使用 mcp__pcsx2__pcsx2_write_memory 写入以下数据:")
    print()

    for r in results:
        print(f"# {r['char']} → slot {r['slot']}")
        print(f"address: {r['ram_addr']}")
        print(f"data: {r['hex_data'][:64]}...")  # 只显示前32字节
        print()

    return results


# ══════════════════════════════════════════════════════════════════
# 槽位解析
# ══════════════════════════════════════════════════════════════════

def parse_slots(slot_spec):
    """
    解析槽位规范

    支持格式:
      "208-290"      → [208, 209, ..., 290]
      "208,209,210"  → [208, 209, 210]
      "hiragana"     → HIRAGANA_SLOTS
      "katakana"     → KATAKANA_SLOTS
      "unused"       → UNUSED_SLOTS
      "default"      → DEFAULT_SLOTS
    """
    if slot_spec == 'hiragana':
        return HIRAGANA_SLOTS
    elif slot_spec == 'katakana':
        return KATAKANA_SLOTS
    elif slot_spec == 'unused':
        return UNUSED_SLOTS
    elif slot_spec == 'default':
        return DEFAULT_SLOTS
    elif '-' in slot_spec and ',' not in slot_spec:
        start, end = map(int, slot_spec.split('-'))
        return list(range(start, end + 1))
    elif ',' in slot_spec:
        return [int(x.strip()) for x in slot_spec.split(',')]
    else:
        return [int(slot_spec)]


# ══════════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description='中文字形生成+注入工具')
    subparsers = parser.add_subparsers(dest='command', help='命令')

    # preview
    p_prev = subparsers.add_parser('preview', help='预览生成的字形')
    p_prev.add_argument('--chars', '-c', required=True, help='要预览的字符')
    p_prev.add_argument('--font', '-f', default=None, help='字体路径（默认自动探测）')
    p_prev.add_argument('--out', '-o', help='输出PNG路径（不指定则直接显示）')

    # inject
    p_inj = subparsers.add_parser('inject', help='注入到LT.BIN文件')
    p_inj.add_argument('--chars', '-c', required=True, help='要注入的字符')
    p_inj.add_argument('--slots', '-s', default='default', help='目标槽位 (208-290, hiragana, default等)')
    p_inj.add_argument('--font', '-f', default=None, help='字体路径（默认自动探测）')
    p_inj.add_argument('--out', '-o', required=True, help='输出LT.BIN路径')
    p_inj.add_argument('--base', '-b', help='基础LT.BIN路径')

    # inject-map
    p_map = subparsers.add_parser('inject-map', help='按 new_glyphs.json 或 alloc.json 批量注入字形')
    p_map.add_argument('--new', '-n', help='new_glyphs.json([[index,char],...])')
    p_map.add_argument('--alloc', '-a', help='alloc.json({char:index}) — 注入全部槽位含C_reuse')
    p_map.add_argument('--font', '-f', default=None, help='字体路径（默认自动探测）')
    p_map.add_argument('--out', '-o', required=True, help='输出字库路径')
    p_map.add_argument('--base', '-b', help='基础字库路径(默认 LT.BIN)')
    p_map.add_argument('--pr', action='store_true', help='目标为 PR.BIN(16字节头部,2375字形)')

    # inject-ram
    p_ram = subparsers.add_parser('inject-ram', help='生成RAM注入命令')
    p_ram.add_argument('--chars', '-c', required=True, help='要注入的字符')
    p_ram.add_argument('--slots', '-s', required=True, help='目标槽位')
    p_ram.add_argument('--font', '-f', default=None, help='字体路径（默认自动探测）')

    # info
    p_info = subparsers.add_parser('info', help='显示可用槽位信息')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    if args.command == 'info':
        print("=== 可用槽位信息 ===")
        print(f"Hiragana (ぁ-ん): {len(HIRAGANA_SLOTS)} slots, {HIRAGANA_SLOTS[0]}-{HIRAGANA_SLOTS[-1]}")
        print(f"Katakana (ァ-ン): {len(KATAKANA_SLOTS)} slots, {KATAKANA_SLOTS[0]}-{KATAKANA_SLOTS[-1]}")
        print(f"Unused:           {len(UNUSED_SLOTS)} slots")
        print(f"Total available:  {len(DEFAULT_SLOTS)} slots")
        print()
        print("槽位规范格式:")
        print("  208-290      范围")
        print("  208,209,210  列表")
        print("  hiragana     平假名区")
        print("  katakana     片假名区")
        print("  unused       未使用区")
        print("  default      全部可用区")
        return

    if args.command == 'preview':
        preview_chars(args.chars, ensure_font(args.font), args.out)

    elif args.command == 'inject':
        slots = parse_slots(args.slots)
        inject_to_ltbin(args.chars, slots, ensure_font(args.font), args.out, args.base)

    elif args.command == 'inject-map':
        if not args.new and not args.alloc:
            print("错误: 需要 --new 或 --alloc 参数", file=sys.stderr)
            return
        if args.pr:
            print(
                "错误: --pr 已停用。PR.BIN 不是字库，内部没有 144 字节字形槽。\n"
                "      它是 LZSS 压缩的 4bpp 预渲染 UI 文本图集（静态反汇编 0x001A7D10 验证）。\n"
                "      按旧路径注入会破坏压缩数据且不重算 hash。\n"
                "      正确工具: tools/pr_bin.py / tools/pr_render.py，详见 docs/KNOWLEDGE_ARCHIVE.md §2.3",
                file=sys.stderr,
            )
            return
        inject_map(args.new, ensure_font(args.font), args.out, args.base,
                   header_size=0, glyph_count=GLYPH_COUNT, alloc_path=args.alloc)

    elif args.command == 'inject-ram':
        slots = parse_slots(args.slots)
        inject_to_ram(args.chars, slots, ensure_font(args.font))


if __name__ == '__main__':
    main()
