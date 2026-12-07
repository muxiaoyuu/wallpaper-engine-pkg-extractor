# Wallpaper Engine PKG Extractor

一键提取 Wallpaper Engine 场景包（`.pkg`）中的**图片、动图、视频**。支持拖拽、批量处理，无需编译，双击即用。

One-click extract **images, animations (GIF), and videos** from Wallpaper Engine scene packages (`.pkg`). Drag-and-drop, batch processing, no compilation needed.

---

## 功能特性 / Features

| 功能 | 说明 |
|---|---|
| 🖼️ 图片提取 | 静态纹理自动解码为 PNG/JPG（支持 RGBA/RGB/DXT1/DXT5 等格式） |
| 🎞️ 动图提取 | 多帧纹理导出帧序列 + 合成 GIF（可调宽度与帧间隔） |
| 🎬 视频提取 | 内嵌 mp4/webm 流式提取，不占额外内存 |
| 🖱️ 拖拽批量 | 可一次拖入多个 `.pkg` 或整个文件夹 |
| 📁 自动分类 | 每个 pkg 输出到独立目录，内含 `图片/`、`动图/`、`视频/` 三个子目录 |
| 🚫 跳过原始资源 | 默认不导出包内原始 `.tex`，避免重复占用磁盘 |

---

## 使用方法 / Usage

### 方式一：一键（推荐）

1. 安装 [Python 3.8+](https://www.python.org/downloads/)
2. 把 `一键提取pkg.bat` 和 `extract_pkg.py` 放到同一目录
3. 二选一：
   - **双击** `一键提取pkg.bat` → 自动提取同目录下所有 `.pkg`
   - **把 `.pkg` 文件或文件夹拖到** `一键提取pkg.bat` 上 → 提取拖入的所有目标

脚本会自动安装依赖（lz4 / pillow / texture2ddecoder）。

### 方式二：命令行

```bash
pip install lz4 pillow texture2ddecoder

# 提取单个 pkg
python extract_pkg.py scene.pkg

# 指定输出目录
python extract_pkg.py scene.pkg out_dir

# 批量：多个文件
python extract_pkg.py a.pkg b.pkg c.pkg --out 输出目录

# 批量：整个文件夹（递归扫描）
python extract_pkg.py 某文件夹 --out 输出目录

# 调参：GIF 宽度 640、帧间隔 80ms、不合成 GIF
python extract_pkg.py scene.pkg --gif-width 640 --gif-delay 80 --no-gif
```

### 命令行参数 / Options

| 参数 | 说明 | 默认 |
|---|---|---|
| `targets` | 一个或多个 `.pkg` 文件 / 文件夹 / 通配符 | 必填 |
| `--out` | 输出根目录 | `extracted` |
| `--no-gif` | 多帧动图只导出帧序列，不合成 GIF | 关闭 |
| `--gif-width` | 合成 GIF 的最大宽度 | `800` |
| `--gif-delay` | GIF 帧间隔（毫秒） | `100` |

---

## 输出结构 / Output Structure

```
extracted/
└── <pkg文件名>/
    ├── 图片/    ← 静态图片 (.png / .jpg)
    ├── 动图/    ← 动图 (.gif + *_帧/ 帧序列)
    └── 视频/    ← 内嵌视频 (.mp4 / .webm)
```

---

## 原理 / How it works

Wallpaper Engine 的 `.pkg` 是自研容器格式：

```
版本(4B) + 魔数 "PKGV00xx"(8B) + 条目数(4B)
+ 索引: name_len(4B) + name + offset(4B) + size(4B)
+ 数据区
```

其中纹理以 `TEXV0005` 容器存储，`image_count` 字段区分三种类型：

| image_count | 类型 | 处理方式 |
|---|---|---|
| `1` | 静态图片 | 解码 mip0 → PNG/JPG |
| `> 1` | 多帧动图 | 逐帧解码 → 帧序列 + GIF |
| `-1` | 视频 | 读取内嵌 mp4/webm 字节流 |

---

## 依赖 / Dependencies

```
pip install lz4 pillow texture2ddecoder
```

- [lz4](https://pypi.org/project/lz4/) — LZ4 解压纹理
- [Pillow](https://pypi.org/project/Pillow/) — 图像编解码与 GIF 合成
- [texture2ddecoder](https://pypi.org/project/texture2ddecoder/) — DXT1/DXT5 贴图解码

---

## License

MIT License — 见 [LICENSE](LICENSE)。
