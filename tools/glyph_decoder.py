#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LT.BIN字形解码工具 — 统一正确版本

🔴 会话16(2026/06/01)运行时更正：字形 index i 的字模在文件偏移 i×144，无头部偏移。
   渲染器活算式 src = base(0x4B56C0=文件起始) + index×144，断点实证(index 2812→扉)。
   旧"header=126"是错的(它把每字模读偏126字节=21行→实为真字形N+1下移3行+顶部混入字形N尾巴)。
   126 仅因是行宽6的整数倍而让"水平wrap=0%"达标，掩盖了垂直位移——又一次"单一指标≠模型正确"。

正确格式：
- Header: 0 bytes（字形从偏移0起，index i → 偏移 i×144）
- Glyph data: 3512 × 144 bytes（index 即 SC.BIN 字形索引，与 glyph_map_full.json 同键）
- Format: 24×24 pixels, 2bpp LSB-first
- Row order: natural u0,u1,u2

用法:
  python glyph_decoder.py render 209 --output a.png      # index 209 = あ
  python glyph_decoder.py montage 208-290 --output hiragana.png
  python glyph_decoder.py export 0-3511 --output all_glyphs/
  python glyph_decoder.py verify --header-size 0          # 0 为运行时验证的真值
"""
import struct
import sys
import os
import argparse
from pathlib import Path
from bundle_paths import data_path

# 修复Windows控制台编码问题
sys.stdout.reconfigure(encoding='utf-8')

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("Error: Pillow not installed. Run: pip install Pillow")
    sys.exit(1)

# ══════════════════════════════════════════════════════════════════
# 常量 — 会话16运行时更正的正确值
# ══════════════════════════════════════════════════════════════════
HEADER_SIZE = 0            # 🔴 真值=0（index i → 偏移 i×144）。旧126/128均错，见文件头注释
GLYPH_COUNT = 3512
BYTES_PER_GLYPH = 144
GLYPH_WIDTH = 24
GLYPH_HEIGHT = 24

LT_BIN_PATH = data_path("LT.BIN")


def read_glyph_bytes(data, index):
    """读取指定索引的字形原始字节（144字节）"""
    if index < 0 or index >= GLYPH_COUNT:
        raise ValueError(f"Glyph index {index} out of range [0, {GLYPH_COUNT})")

    offset = HEADER_SIZE + index * BYTES_PER_GLYPH
    if offset + BYTES_PER_GLYPH > len(data):
        raise ValueError(f"Glyph {index} exceeds file size")

    return data[offset:offset + BYTES_PER_GLYPH]


def decode_glyph_pixels(glyph_bytes):
    """
    解码144字节字形数据为24×24像素数组

    格式：每行3个ushort（u0,u1,u2），自然顺序，LSB-first
    每个ushort编码8个像素，每像素2bit（0-3灰度）

    返回：24×24的二维数组，值为0-3
    """
    if len(glyph_bytes) != BYTES_PER_GLYPH:
        raise ValueError(f"Expected {BYTES_PER_GLYPH} bytes, got {len(glyph_bytes)}")

    pixels = []
    for row in range(GLYPH_HEIGHT):
        row_pixels = []
        for ushort_idx in range(3):  # u0, u1, u2 自然顺序
            byte_offset = row * 6 + ushort_idx * 2
            ushort_val = glyph_bytes[byte_offset] | (glyph_bytes[byte_offset + 1] << 8)

            # 解码8个像素（LSB-first）
            for pixel_idx in range(8):
                gray_level = (ushort_val >> (pixel_idx * 2)) & 0x3
                row_pixels.append(gray_level)

        pixels.append(row_pixels)

    return pixels


def pixels_to_image(pixels, scale=1):
    """将像素数组转换为PIL Image（灰度图）"""
    img = Image.new('L', (GLYPH_WIDTH, GLYPH_HEIGHT), 255)

    for y in range(GLYPH_HEIGHT):
        for x in range(GLYPH_WIDTH):
            # 0=白, 1=浅灰, 2=深灰, 3=黑
            gray_value = 255 - pixels[y][x] * 85
            img.putpixel((x, y), gray_value)

    if scale > 1:
        img = img.resize((GLYPH_WIDTH * scale, GLYPH_HEIGHT * scale), Image.NEAREST)

    return img


def render_glyph(data, index, scale=5):
    """渲染单个字形为PIL Image"""
    glyph_bytes = read_glyph_bytes(data, index)
    pixels = decode_glyph_pixels(glyph_bytes)
    return pixels_to_image(pixels, scale)


def make_montage(data, start, end, cols=10, scale=5, label_font_size=12):
    """生成字形拼图"""
    n = end - start + 1
    rows = (n + cols - 1) // cols

    glyph_size = GLYPH_WIDTH * scale
    label_height = label_font_size + 4
    cell_width = glyph_size + 6
    cell_height = glyph_size + label_height + 4

    canvas_width = cols * cell_width + 4
    canvas_height = rows * cell_height + 4

    canvas = Image.new('RGB', (canvas_width, canvas_height), (240, 240, 240))
    draw = ImageDraw.Draw(canvas)

    for i in range(n):
        index = start + i
        col = i % cols
        row = i // cols

        x = 4 + col * cell_width
        y = 4 + row * cell_height

        # 绘制索引标签
        draw.text((x, y), str(index), fill=(200, 0, 0))

        # 渲染字形
        try:
            glyph_img = render_glyph(data, index, scale).convert('RGB')
            canvas.paste(glyph_img, (x, y + label_height))
            draw.rectangle([x, y + label_height, x + glyph_size, y + label_height + glyph_size],
                          outline=(180, 180, 180))
        except Exception as e:
            # 渲染失败时显示错误
            draw.rectangle([x, y + label_height, x + glyph_size, y + label_height + glyph_size],
                          fill=(255, 200, 200), outline=(255, 0, 0))
            draw.text((x + 2, y + label_height + 2), f"Error\n{index}", fill=(255, 0, 0))

    return canvas


def verify_header_size(data, test_sizes=[126, 128, 130]):
    """
    验证header大小 — 通过统计字形水平居中度和边缘溢出率

    正确的header应该让字形：
    1. 水平居中（质心接近11.5）
    2. 无边缘溢出（左右边缘同时有墨水的比例接近0）
    """
    print("验证LT.BIN header大小...")
    print(f"文件大小: {len(data)} bytes")
    print()
    print("Header  平均质心偏移  边缘溢出率  有效字形数")
    print("------  ------------  ----------  ----------")

    results = {}
    for header_size in test_sizes:
        total_deviation = 0.0
        edge_overflow = 0
        valid_glyphs = 0

        for index in range(GLYPH_COUNT):
            offset = header_size + index * BYTES_PER_GLYPH
            if offset + BYTES_PER_GLYPH > len(data):
                break

            glyph_bytes = data[offset:offset + BYTES_PER_GLYPH]
            pixels = decode_glyph_pixels(glyph_bytes)

            # 统计有墨水的像素
            ink_positions = []
            has_left_edge = False
            has_right_edge = False

            for y in range(GLYPH_HEIGHT):
                for x in range(GLYPH_WIDTH):
                    if pixels[y][x] > 0:
                        ink_positions.append(x)
                        if x == 0:
                            has_left_edge = True
                        if x == 23:
                            has_right_edge = True

            if not ink_positions:
                continue

            valid_glyphs += 1

            # 计算质心偏移
            centroid = sum(ink_positions) / len(ink_positions)
            total_deviation += abs(centroid - 11.5)

            # 检查边缘溢出
            if has_left_edge and has_right_edge:
                edge_overflow += 1

        avg_deviation = total_deviation / valid_glyphs if valid_glyphs > 0 else 0
        overflow_rate = (edge_overflow / valid_glyphs * 100) if valid_glyphs > 0 else 0

        results[header_size] = {
            'deviation': avg_deviation,
            'overflow': overflow_rate,
            'count': valid_glyphs
        }

        marker = " [BEST]" if header_size == HEADER_SIZE else ""
        print(f"{header_size:6d}  {avg_deviation:12.3f}  {overflow_rate:9.1f}%  {valid_glyphs:10d}{marker}")

    print()
    best = min(results.items(), key=lambda x: (x[1]['overflow'], x[1]['deviation']))
    print(f"居中启发式'推荐': {best[0]} bytes")
    print("🔴 注意：此居中启发式不可信！它分不开 header=0 与 126（都 wrap=0%、质心≈0.41，")
    print("   因 126 是行宽 6 的整数倍）。运行时活断点证明真值=0（offset=index×144）。")
    print(f"   当前常量 HEADER_SIZE={HEADER_SIZE}（运行时验证的真值）。详见 §0 会话16。")

    return results


def export_glyphs(data, start, end, output_dir, scale=5):
    """批量导出字形为PNG文件"""
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    for index in range(start, end + 1):
        try:
            img = render_glyph(data, index, scale)
            img.save(output_path / f"glyph_{index:04d}.png")
            if (index - start + 1) % 100 == 0:
                print(f"已导出 {index - start + 1}/{end - start + 1} 个字形...")
        except Exception as e:
            print(f"导出字形 {index} 失败: {e}")

    print(f"完成！已导出 {end - start + 1} 个字形到 {output_dir}")


def main():
    parser = argparse.ArgumentParser(description='LT.BIN字形解码工具（正确版本）')
    parser.add_argument('--ltbin', default=LT_BIN_PATH, help='LT.BIN文件路径')

    subparsers = parser.add_subparsers(dest='command', help='子命令')

    # render命令
    render_parser = subparsers.add_parser('render', help='渲染单个字形')
    render_parser.add_argument('index', type=int, help='字形索引')
    render_parser.add_argument('--output', '-o', required=True, help='输出PNG文件')
    render_parser.add_argument('--scale', type=int, default=5, help='缩放倍数')

    # montage命令
    montage_parser = subparsers.add_parser('montage', help='生成字形拼图')
    montage_parser.add_argument('range', help='字形范围，如 "208-290" 或 "0-99"')
    montage_parser.add_argument('--output', '-o', required=True, help='输出PNG文件')
    montage_parser.add_argument('--cols', type=int, default=10, help='列数')
    montage_parser.add_argument('--scale', type=int, default=5, help='缩放倍数')

    # export命令
    export_parser = subparsers.add_parser('export', help='批量导出字形')
    export_parser.add_argument('range', help='字形范围，如 "0-3511"')
    export_parser.add_argument('--output', '-o', required=True, help='输出目录')
    export_parser.add_argument('--scale', type=int, default=5, help='缩放倍数')

    # verify命令
    verify_parser = subparsers.add_parser('verify', help='验证header大小')
    verify_parser.add_argument('--header-size', type=int, nargs='+',
                              default=[0, 126, 128], help='要测试的header大小（0为运行时真值）')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    # 读取LT.BIN
    with open(args.ltbin, 'rb') as f:
        data = f.read()

    if args.command == 'render':
        img = render_glyph(data, args.index, args.scale)
        img.save(args.output)
        print(f"已保存字形 {args.index} 到 {args.output}")

    elif args.command == 'montage':
        start, end = map(int, args.range.split('-'))
        img = make_montage(data, start, end, args.cols, args.scale)
        img.save(args.output)
        print(f"已保存拼图 ({start}-{end}) 到 {args.output}")

    elif args.command == 'export':
        start, end = map(int, args.range.split('-'))
        export_glyphs(data, start, end, args.output, args.scale)

    elif args.command == 'verify':
        verify_header_size(data, args.header_size)


if __name__ == '__main__':
    main()
