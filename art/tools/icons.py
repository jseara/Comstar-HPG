"""Shrink CRT renders into WebP icons for the chat's icon slot.

Usage: python art/tools/icons.py <out-dir> <long-side> <quality> <name>=<png> [<name>=<png> ...]
  e.g.  python art/tools/icons.py site/icons 320 0.86 red-wolf-crt=out/red-wolf-amber-icon.png
Writes <out-dir>/<name>.webp. The shipped icons are 320 px at quality 0.86.
Halves in steps before the last resize, so each step averages pixel pairs and the baked-in
4 px scanlines blend away instead of beating into stripes; the page draws its own.
"""
import base64
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

out_dir, long_side, quality = Path(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
jobs = [arg.split("=", 1) for arg in sys.argv[4:]]

JS = """async ([src, longSide, quality]) => {
  const img = new Image(); img.src = src; await img.decode();
  let canvas = new OffscreenCanvas(img.naturalWidth, img.naturalHeight);
  canvas.getContext("2d").drawImage(img, 0, 0);
  const scale = longSide / Math.max(img.naturalWidth, img.naturalHeight);
  const W = Math.round(img.naturalWidth * scale), H = Math.round(img.naturalHeight * scale);
  while (canvas.width / 2 >= W) {
    const half = new OffscreenCanvas(Math.round(canvas.width / 2), Math.round(canvas.height / 2));
    const x = half.getContext("2d"); x.imageSmoothingQuality = "high";
    x.drawImage(canvas, 0, 0, half.width, half.height);
    canvas = half;
  }
  const last = new OffscreenCanvas(W, H), x = last.getContext("2d");
  x.imageSmoothingQuality = "high";
  x.drawImage(canvas, 0, 0, W, H);
  const buf = new Uint8Array(await (await last.convertToBlob({ type: "image/webp", quality })).arrayBuffer());
  let s = ""; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return { b64: btoa(s), W, H };
}"""

out_dir.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chromium", headless=True)
    page = browser.new_page()
    for name, path in jobs:
        src = "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode()
        result = page.evaluate(JS, [src, long_side, quality])
        dst = out_dir / f"{name}.webp"
        dst.write_bytes(base64.b64decode(result["b64"]))
        print(dst.name, result["W"], result["H"], dst.stat().st_size)
