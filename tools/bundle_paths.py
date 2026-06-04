# -*- coding: utf-8 -*-
"""
bundle_paths.py — 路径工具模块

为 v7_maintenance_bundle 中的脚本提供统一的路径定位：
- data_path(filename): 返回 data/ 目录下文件的绝对路径
- tool_path(filename): 返回 tools/ 目录下文件的绝对路径
- DATA_DIR: data 目录的绝对路径
- detect_font(): 自动探测系统中文字体路径
"""
import os
import sys

# 目录定位：tools/ 的上级就是 bundle 根目录
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
BUNDLE_ROOT = os.path.dirname(TOOLS_DIR)
DATA_DIR = os.path.join(BUNDLE_ROOT, "data")


def data_path(filename):
    """返回 data/ 目录下文件的绝对路径"""
    return os.path.join(DATA_DIR, filename)


def tool_path(filename):
    """返回 tools/ 目录下文件的绝对路径"""
    return os.path.join(TOOLS_DIR, filename)


def detect_font(names=None):
    """
    自动探测系统中文字体路径。
    返回第一个找到的字体文件路径，未找到返回 None。
    """
    if names is None:
        names = ["simhei.ttf", "simsun.ttc", "msyh.ttc", "msyhbd.ttc"]

    # Windows 字体目录
    if sys.platform == "win32":
        font_dir = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
    elif sys.platform == "darwin":
        font_dir = "/System/Library/Fonts"
    else:
        font_dir = "/usr/share/fonts"

    for name in names:
        path = os.path.join(font_dir, name)
        if os.path.isfile(path):
            return path

    # 尝试 PATH 中的 fc-list
    return None
