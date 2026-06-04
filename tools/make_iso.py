#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段⑤：装回容器 —— PS2 ISO 松散文件就地替换。

策略：MVP 等 token 数回写使 LT/SC/PR 文件大小零变动 → 直接覆盖 ISO 内对应
扇区，不重建 ISO9660、不移动 LBA、不动目录记录。这是大小不变前提下风险最低的
重打包方式（避开了"文件大小改变后重打包是否破坏连续性"这一未决风险）。

用法：
  python make_iso.py <orig.iso> <out.iso> --patch LT.BIN=路径 [--patch SC.BIN=路径 ...]

每个 --patch 的替换文件大小必须与 ISO 内该文件完全一致，否则中止。
完成后逐文件 md5 复验。
"""
import argparse, hashlib, os, shutil, struct, sys

SS = 2048  # ISO9660 logical sector size


def read_sector(f, lba, n=1):
    f.seek(lba * SS)
    return f.read(n * SS)


def parse_dir(f, lba, length):
    data = read_sector(f, lba, (length + SS - 1) // SS)
    out, i = [], 0
    while i < length:
        rl = data[i]
        if rl == 0:                       # padding → 跳到下一扇区
            i = ((i // SS) + 1) * SS
            continue
        rec = data[i:i + rl]
        ext = struct.unpack_from("<I", rec, 2)[0]
        size = struct.unpack_from("<I", rec, 10)[0]
        flags = rec[25]
        nl = rec[32]
        name = rec[33:33 + nl].decode("latin1").split(";")[0]
        out.append((name, ext, size, flags))
        i += rl
    return out


def locate_files(iso, wanted):
    """返回 {DATA下文件名: (lba, size)}。遍历根目录及其一级子目录。"""
    found = {}
    with open(iso, "rb") as f:
        pvd = read_sector(f, 16)
        if pvd[1:6] != b"CD001":
            sys.exit("不是有效的 ISO9660（PVD CD001 缺失）")
        root = pvd[156:190]
        rlba = struct.unpack_from("<I", root, 2)[0]
        rsz = struct.unpack_from("<I", root, 10)[0]
        stack = parse_dir(f, rlba, rsz)
        # 一级子目录
        for name, lba, size, flags in list(stack):
            if (flags & 2) and name not in (".", ".."):
                stack += parse_dir(f, lba, size)
        for name, lba, size, flags in stack:
            if not (flags & 2) and name in wanted:
                found[name] = (lba, size)
    return found


def md5(b):
    return hashlib.md5(b).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("orig")
    ap.add_argument("out")
    ap.add_argument("--patch", action="append", default=[],
                    metavar="NAME=PATH", help="ISO内DATA文件名=替换文件路径")
    a = ap.parse_args()

    patches = {}
    for p in a.patch:
        name, _, path = p.partition("=")
        if not path:
            sys.exit(f"--patch 格式错误: {p}")
        patches[name] = path

    loc = locate_files(a.orig, set(patches))
    missing = set(patches) - set(loc)
    if missing:
        sys.exit(f"ISO 内未找到: {missing}")

    # 大小校验（就地覆盖的硬前提）
    for name, path in patches.items():
        lba, size = loc[name]
        fsz = os.path.getsize(path)
        if fsz != size:
            sys.exit(f"{name}: 替换文件 {fsz}B != ISO内 {size}B —— 大小必须一致，"
                     f"变长需重建 ISO，本工具不支持。")
        print(f"{name}: LBA={lba} off={lba*SS} size={size}  <- {path}  OK")

    print(f"复制 {a.orig}\n  -> {a.out}")
    shutil.copyfile(a.orig, a.out)

    with open(a.out, "r+b") as f:
        for name, path in patches.items():
            lba, size = loc[name]
            data = open(path, "rb").read()
            f.seek(lba * SS)
            f.write(data)
            print(f"写入 {name} @ off {lba*SS} ({size}B)")

    # 复验
    print("=== 复验 ===")
    ok = True
    with open(a.out, "rb") as f:
        for name, path in patches.items():
            lba, size = loc[name]
            f.seek(lba * SS)
            got = f.read(size)
            want = open(path, "rb").read()
            same = md5(got) == md5(want)
            ok &= same
            print(f"{name}: {'OK' if same else 'FAIL'}  ({md5(got)[:8]})")
    print("ALL PASSED" if ok else "VERIFY FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
