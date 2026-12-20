#!/usr/bin/env python3
"""Make a browser-viewable JPEG of one photo (for HEIC/HEIF, which browsers can't show).

Usage: make_view.py <source file> <output.jpg>
Reads the source only; writes the output (a cache file inside this project).
Run with the project's .venv python, which has pillow-heif.
"""
import sys
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

src, dst = sys.argv[1], sys.argv[2]
with Image.open(src) as im:
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((2400, 2400))
    im.save(dst + ".tmp", "JPEG", quality=88)
import os
os.replace(dst + ".tmp", dst)
