#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_pkg.py — 一键提取 Wallpaper Engine 场景包 (.pkg) 中的图片、动图与视频。

特性:
    * 支持一次传入多个 .pkg（或文件夹，自动扫描其中所有 .pkg）
    * 每个 pkg 输出到独立子目录，分类为 图片/动图/视频
    * 图片: 静态纹理解码为 PNG/JPG
    * 动图: 多帧纹理导出帧序列，并合成为 GIF（可调尺寸/帧间隔）
    * 视频: 内嵌 mp4/webm 流式提取（不占用额外内存）
    * 默认跳过包内原始 .tex 资源，避免重复占用磁盘

用法:
    python extract_pkg.py scene.pkg
    python extract_pkg.py scene.pkg out_dir
    python extract_pkg.py a.pkg b.pkg --out 输出目录
    python extract_pkg.py 某文件夹 --out 输出目录
    python extract_pkg.py scene.pkg --no-gif --gif-width 640 --gif-delay 80

PKG 格式:
    版本(4B) + 魔数 "PKGV00xx"(8B) + 条目数(4B)
    + 索引: name_len(4B) + name + offset(4B, 相对数据区) + size(4B)
    + 数据区

依赖:
    pip install lz4 pillow texture2ddecoder
"""

import os
import sys
import glob
import struct
import argparse

MAGIC_PREFIX = b"PKGV00"

try:
    import lz4.block as _lz4
except ImportError:
    _lz4 = None
try:
    from PIL import Image as _Image
except ImportError:
    _Image = None


# ---------------- PKG 解析 ----------------
def parse_pkg_file(fp):
    """从已打开的文件对象解析索引，返回 (entries, data_off)。"""
    head = fp.read(16)
    if len(head) < 16 or head[4:10] != MAGIC_PREFIX:
        raise ValueError("不是有效的 PKG 文件（魔数不匹配）")
    count = struct.unpack("<I", head[12:16])[0]
    entries = []
    for _ in range(count):
        nl = struct.unpack("<I", fp.read(4))[0]
        name = fp.read(nl).decode("utf-8", "replace")
        off, size = struct.unpack("<II", fp.read(8))
        entries.append((name, off, size))
    return entries, fp.tell()


def safe_path(name):
    """包内路径转本地安全路径，阻止目录穿越。"""
    name = name.replace("/", os.sep).replace("\\", os.sep)
    parts = [p for p in name.split(os.sep) if p not in ("", ".", "..")]
    return os.path.join(*parts) if parts else "unnamed"


def unique_path(path):
    """若路径已存在则加 _1/_2 后缀。"""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(f"{stem}_{n}{ext}"):
        n += 1
    return f"{stem}_{n}{ext}"


# ---------------- TEX 解析 ----------------
def _cstr(blob, pos):
    end = blob.find(b"\0", pos)
    if end < 0:
        return blob[pos:].decode("ascii", "replace"), len(blob)
    return blob[pos:end].decode("ascii", "replace"), end + 1


def parse_tex_header(blob):
    """解析 TEX 头，返回 dict；失败返回 None。"""
    if len(blob) < 64 or blob[:8] != b"TEXV0005":
        return None
    p = 0
    _s, p = _cstr(blob, p)      # TEXV0005
    _s2, p = _cstr(blob, p)     # TEXI0001
    fmt, flags, tex_w, tex_h, img_w, img_h, unk = struct.unpack("<7i", blob[p:p + 28])
    p += 28
    container, p = _cstr(blob, p)
    if not container.startswith("TEXB000"):
        return None
    ver = int(container[-1])
    image_format = None
    is_video_flag = None
    if ver >= 3:
        image_format = struct.unpack("<i", blob[p:p + 4])[0]
        p += 4
    if ver >= 4:
        is_video_flag = struct.unpack("<i", blob[p:p + 4])[0]
        p += 4
    image_count = struct.unpack("<i", blob[p:p + 4])[0]
    p += 4
    return {
        "fmt": fmt, "flags": flags, "tex_w": tex_w, "tex_h": tex_h,
        "img_w": img_w, "img_h": img_h, "container": container,
        "version": ver, "image_format": image_format,
        "is_video_flag": is_video_flag, "image_count": image_count,
        "body_off": p,
    }


def parse_video_header(blob, hdr):
    """解析 image_count=-1 的视频头，返回 (video_start, video_size, width, height)。"""
    p = hdr["body_off"]
    mip_count, w, h, unk1, unk2, video_size = struct.unpack("<6i", blob[p:p + 24])
    return p + 24, video_size, w, h


def iter_mips(blob, hdr, max_images=None):
    """迭代 TEX 内每帧的 mip0: (image_index, w, h, is_lz4, dec_bytes, mip_bytes)。"""
    p = hdr["body_off"]
    count = hdr["image_count"]
    if count <= 0:
        return
    if max_images is not None:
        count = min(count, max_images)
    for img_idx in range(count):
        if p + 4 > len(blob):
            break
        mip_count = struct.unpack("<i", blob[p:p + 4])[0]
        p += 4
        if mip_count <= 0:
            continue
        if p + 20 > len(blob):
            break
        mw, mh, is_lz4, dec_bytes, byte_count = struct.unpack("<5i", blob[p:p + 20])
        p += 20
        if byte_count < 0 or p + byte_count > len(blob):
            break
        mip = blob[p:p + byte_count]
        p += byte_count
        # 跳过该帧剩余 mip
        for _ in range(mip_count - 1):
            if p + 20 > len(blob):
                break
            _mw, _mh, _il, _db, _bc = struct.unpack("<5i", blob[p:p + 20])
            p += 20
            if _bc < 0 or p + _bc > len(blob):
                break
            p += _bc
        yield img_idx, mw, mh, is_lz4, dec_bytes, mip


# ---------------- 图片解码 ----------------
def mip_to_image(mip, is_lz4, dec_bytes, image_format, fmt, w, h):
    """把 mip 字节转成 (PIL.Image, ext)。"""
    if _Image is None:
        return None
    # 内嵌 PNG / JPEG
    if image_format in (13, 2):
        import io
        try:
            img = _Image.open(io.BytesIO(mip))
            img.load()
            return img, (".png" if image_format == 13 else ".jpg")
        except Exception:
            return None
    raw = mip
    if is_lz4:
        if _lz4 is None:
            return None
        try:
            raw = _lz4.decompress(mip, uncompressed_size=dec_bytes)
        except Exception:
            return None
    try:
        if fmt == 0:
            img = _Image.frombytes("RGBA", (w, h), raw)
        elif fmt in (7, 6, 4):
            dxt = {7: 1, 6: 3, 4: 5}[fmt]
            img = _dxt_decode(raw, w, h, dxt)
        elif fmt == 8:
            img = _Image.frombytes("LA", (w, h), raw)
        elif fmt == 9:
            img = _Image.frombytes("L", (w, h), raw)
        elif fmt == 1:  # RGB24
            img = _Image.frombytes("RGB", (w, h), raw)
        else:
            return None
        if img is None:
            return None
        return img, ".png"
    except Exception:
        return None


def _dxt_decode(data, width, height, dxt_type):
    if _Image is None:
        return None
    try:
        import texture2ddecoder as td
        if dxt_type == 1:
            raw = td.decode_bc1(data, width, height)
            return _Image.frombytes("RGBA", (width, height), raw, "raw", "BGRA")
        if dxt_type == 5:
            raw = td.decode_bc3(data, width, height)
            return _Image.frombytes("RGBA", (width, height), raw, "raw", "BGRA")
    except Exception:
        pass
    # 纯 Python 回退 (DXT1)
    if dxt_type != 1:
        return None
    out = bytearray(width * height * 4)
    for by in range(0, height, 4):
        for bx in range(0, width, 4):
            idx = ((by // 4) * (width // 4) + (bx // 4)) * 8
            if idx + 8 > len(data):
                continue
            c0, c1 = struct.unpack("<HH", data[idx:idx + 4])
            def c565(c):
                r = (c >> 11) & 31; g = (c >> 5) & 63; b = c & 31
                return (r * 255 + 15) // 31, (g * 255 + 31) // 63, (b * 255 + 15) // 31
            col0, col1 = c565(c0), c565(c1)
            table = data[idx + 4:idx + 8]
            if c0 > c1:
                colors = [col0, col1,
                          tuple((2 * col0[i] + col1[i]) // 3 for i in range(3)),
                          tuple((col0[i] + 2 * col1[i]) // 3 for i in range(3))]
            else:
                colors = [col0, col1,
                          tuple((col0[i] + col1[i]) // 2 for i in range(3)),
                          (0, 0, 0)]
            for py in range(4):
                for px in range(4):
                    k = py * 4 + px
                    code = (table[k // 4] >> (2 * (k % 4))) & 3
                    r, g, b = colors[code]
                    ox, oy = bx + px, by + py
                    if ox < width and oy < height:
                        o = (oy * width + ox) * 4
                        out[o], out[o + 1], out[o + 2], out[o + 3] = r, g, b, 255
    return _Image.frombytes("RGBA", (width, height), bytes(out))


# ---------------- 视频类型识别 ----------------
def detect_video_ext(head):
    if head[4:8] == b"ftyp":
        return ".mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    if head[:3] == b"GIF":
        return ".gif"
    return ".mp4"


def copy_stream(fp, abs_start, size, dst_path, chunk=4 * 1024 * 1024):
    """流式复制数据（避免大文件载入内存）。"""
    fp.seek(abs_start)
    remaining = size
    with open(dst_path, "wb") as out:
        while remaining > 0:
            buf = fp.read(min(chunk, remaining))
            if not buf:
                break
            out.write(buf)
            remaining -= len(buf)
    return size - remaining


# ---------------- 处理单个 pkg ----------------
def process_pkg(pkg_path, out_dir, args):
    """处理一个 pkg，返回统计 dict。"""
    base = os.path.basename(pkg_path)
    stem_name = os.path.splitext(base)[0] or "pkg"
    pkg_out = os.path.join(out_dir, stem_name)
    img_dir = os.path.join(pkg_out, "图片")
    vid_dir = os.path.join(pkg_out, "视频")
    gif_dir = os.path.join(pkg_out, "动图")
    for d in (pkg_out, img_dir, vid_dir, gif_dir):
        os.makedirs(d, exist_ok=True)

    stat = {"pkg": base, "img": 0, "vid": 0, "gif": 0, "frames": 0, "skip": 0}
    print(f"\n========== 处理: {base} ==========")

    try:
        with open(pkg_path, "rb") as fp:
            entries, data_off = parse_pkg_file(fp)
            print(f"PKG 条目数: {len(entries)}  数据区起始: {data_off}")

            for name, rel_off, size in entries:
                abs_off = data_off + rel_off
                stem = os.path.splitext(os.path.basename(name))[0] or "unnamed"
                ext = os.path.splitext(name)[1].lower()

                if ext != ".tex":
                    continue

                # 只读 tex 头部（视频只需前面少量字节判断）
                fp.seek(abs_off)
                head_blob = fp.read(min(size, 262144))
                hdr = parse_tex_header(head_blob)
                if hdr is None:
                    print(f"  [跳过] 无法识别的 TEX: {name}")
                    stat["skip"] += 1
                    continue

                # ---- 视频纹理 ----
                if hdr["image_count"] == -1:
                    vstart, vsize, vw, vh = parse_video_header(head_blob, hdr)
                    if vstart < 0 or vsize <= 0 or vstart + vsize > size + 4096:
                        vsize = size - vstart
                    fp.seek(abs_off + vstart)
                    vhead = fp.read(64)
                    vext = detect_video_ext(vhead)
                    vdst = unique_path(os.path.join(vid_dir, stem + vext))
                    written = copy_stream(fp, abs_off + vstart, vsize, vdst)
                    stat["vid"] += 1
                    print(f"  [视频] {os.path.basename(vdst)}  {vw}x{vh}  "
                          f"{written / 1024 / 1024:.2f} MB  -> 视频/")
                    continue

                # ---- 多帧动图 ----
                if hdr["image_count"] > 1:
                    frames = []
                    frame_dir = os.path.join(gif_dir, stem + "_帧")
                    os.makedirs(frame_dir, exist_ok=True)
                    for idx, w, h, is_lz4, dec, mip in iter_mips(head_blob, hdr):
                        res = mip_to_image(mip, is_lz4, dec, hdr["image_format"],
                                           hdr["fmt"], w, h)
                        if res is None:
                            continue
                        img, iext = res
                        fpath = os.path.join(frame_dir, f"{idx:04d}{iext}")
                        img.save(fpath)
                        frames.append(img)
                        stat["frames"] += 1
                    if frames:
                        stat["gif"] += 1
                        print(f"  [动图] {stem}: {len(frames)} 帧 -> 动图/{stem}_帧/")
                        if not args.no_gif:
                            gif_path = unique_path(os.path.join(gif_dir, stem + ".gif"))
                            saved = list(frames)
                            if args.gif_width > 0 and saved[0].width > args.gif_width:
                                ratio = args.gif_width / saved[0].width
                                saved = [im.resize((args.gif_width, max(1, int(im.height * ratio))))
                                         for im in saved]
                            try:
                                saved[0].save(gif_path, save_all=True, append_images=saved[1:],
                                              duration=args.gif_delay, loop=0, optimize=False)
                                print(f"       -> GIF: 动图/{os.path.basename(gif_path)}")
                            except Exception as e:
                                print(f"       [警告] GIF 合成失败: {e}")
                    continue

                # ---- 静态图片 ----
                for idx, w, h, is_lz4, dec, mip in iter_mips(head_blob, hdr, max_images=1):
                    res = mip_to_image(mip, is_lz4, dec, hdr["image_format"],
                                       hdr["fmt"], w, h)
                    if res is None:
                        print(f"  [跳过] 图片解码失败: {name}")
                        stat["skip"] += 1
                        break
                    img, iext = res
                    ipath = unique_path(os.path.join(img_dir, stem + iext))
                    img.save(ipath)
                    stat["img"] += 1
                    print(f"  [图片] {os.path.basename(ipath)} {img.width}x{img.height} -> 图片/")
    except Exception as e:
        print(f"  [错误] 处理 {base} 失败: {e}")

    print(f"  小结: 图片 {stat['img']} | 视频 {stat['vid']} | "
          f"动图组 {stat['gif']} (帧 {stat['frames']}) | 跳过 {stat['skip']}")
    return stat


def collect_pkgs(targets):
    """把输入(文件/文件夹/通配符)展开为 pkg 文件列表。"""
    pkgs = []
    for t in targets:
        if os.path.isdir(t):
            pkgs.extend(sorted(glob.glob(os.path.join(t, "*.pkg"))))
            pkgs.extend(sorted(glob.glob(os.path.join(t, "**", "*.pkg"), recursive=True)))
        elif os.path.isfile(t):
            pkgs.append(t)
        else:
            pkgs.extend(sorted(glob.glob(t)))
    # 去重保序
    seen, out = set(), []
    for p in pkgs:
        ap = os.path.abspath(p)
        if ap not in seen:
            seen.add(ap)
            out.append(ap)
    return out


# ---------------- 主流程 ----------------
def main():
    ap = argparse.ArgumentParser(description="一键提取 Wallpaper Engine .pkg 中的图片/动图/视频")
    ap.add_argument("targets", nargs="+", help="一个或多个 .pkg 文件 / 文件夹 / 通配符")
    ap.add_argument("--out", default="extracted", help="输出根目录(默认 extracted)")
    ap.add_argument("--no-gif", action="store_true", help="多帧动图只导出帧序列，不合成 GIF")
    ap.add_argument("--gif-width", type=int, default=800, help="合成 GIF 的最大宽度(默认800)")
    ap.add_argument("--gif-delay", type=int, default=100, help="GIF 帧间隔毫秒(默认100)")
    args = ap.parse_args()

    if _Image is None or _lz4 is None:
        print("缺少依赖，请先安装: pip install lz4 pillow texture2ddecoder")
        sys.exit(1)

    pkgs = collect_pkgs(args.targets)
    if not pkgs:
        print("未找到任何 .pkg 文件。请传入 .pkg 文件、文件夹或通配符路径。")
        sys.exit(1)

    print(f"共找到 {len(pkgs)} 个 pkg 文件")
    os.makedirs(args.out, exist_ok=True)

    totals = {"img": 0, "vid": 0, "gif": 0, "frames": 0, "skip": 0}
    for p in pkgs:
        s = process_pkg(p, args.out, args)
        for k in totals:
            totals[k] += s.get(k, 0)

    print("\n========== 全部完成 ==========")
    print(f"处理 {len(pkgs)} 个 pkg | 图片 {totals['img']} | 视频 {totals['vid']} | "
          f"动图组 {totals['gif']} (帧 {totals['frames']}) | 跳过 {totals['skip']}")
    print(f"输出目录: {os.path.abspath(args.out)}")


if __name__ == "__main__":
    main()
