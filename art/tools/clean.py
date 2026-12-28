"""Remove scan specks from the black areas of a line-art logo, leaving halftone shading alone.

Usage: python art/tools/clean.py <in.png> <out.png> <diff.png> [max_area] [max_density]
Run it on a scanned logo before render.py; clean vector art does not need it.
A speck is a small cluster of light pixels with little else light around it; halftone
dots sit in dense patterns, and shapes are large, so neither qualifies. Faint grey left
in areas that are otherwise black is set to black too. diff.png marks removed specks red
and cleared haze blue, over the original.
"""
import base64
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

src, dst, diff = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
max_area = int(sys.argv[4]) if len(sys.argv) > 4 else 40
max_density = float(sys.argv[5]) if len(sys.argv) > 5 else 0.25

JS = r"""async ([src, maxArea, maxDensity]) => {
  const img = new Image(); img.src = src; await img.decode();
  const W = img.naturalWidth, H = img.naturalHeight, N = W * H;
  const c = new OffscreenCanvas(W, H), x = c.getContext("2d");
  x.drawImage(img, 0, 0);
  const id = x.getImageData(0, 0, W, H), d = id.data;
  const orig = new Uint8ClampedArray(d);

  const LIT = 0.35, HAZE_RADIUS = 4, HAZE_DENSITY = 0.08;
  const lum = new Float32Array(N), lit = new Uint8Array(N);
  for (let p = 0; p < N; p++) {
    const i = p * 4;
    lum[p] = d[i + 3] ? (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]) / 255 : 0;
    lit[p] = d[i + 3] > 0 && lum[p] > LIT ? 1 : 0;
  }

  // Integral image of the lit mask, for "how much is light in this box".
  const integral = (mask) => {
    const s = new Float64Array((W + 1) * (H + 1));
    for (let yy = 0; yy < H; yy++) {
      let row = 0;
      for (let xx = 0; xx < W; xx++) { row += mask[yy * W + xx]; s[(yy + 1) * (W + 1) + xx + 1] = s[yy * (W + 1) + xx + 1] + row; }
    }
    return (x0, y0, x1, y1) => {   // inclusive box, clamped
      x0 = Math.max(0, x0); y0 = Math.max(0, y0); x1 = Math.min(W - 1, x1); y1 = Math.min(H - 1, y1);
      const sum = s[(y1 + 1) * (W + 1) + x1 + 1] - s[y0 * (W + 1) + x1 + 1] - s[(y1 + 1) * (W + 1) + x0] + s[y0 * (W + 1) + x0];
      return { sum, area: (x1 - x0 + 1) * (y1 - y0 + 1) };
    };
  };
  const box = integral(lit);

  // 8-connected clusters of light pixels.
  const label = new Int32Array(N).fill(-1);
  const removed = new Uint8Array(N);
  let specks = 0, speckPixels = 0;
  const stack = [];
  for (let start = 0; start < N; start++) {
    if (!lit[start] || label[start] !== -1) continue;
    const members = []; let x0 = W, y0 = H, x1 = -1, y1 = -1;
    label[start] = start; stack.push(start);
    while (stack.length) {
      const p = stack.pop(); members.push(p);
      const px = p % W, py = (p / W) | 0;
      if (px < x0) x0 = px; if (px > x1) x1 = px; if (py < y0) y0 = py; if (py > y1) y1 = py;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const qx = px + dx, qy = py + dy;
        if (qx < 0 || qy < 0 || qx >= W || qy >= H) continue;
        const q = qy * W + qx;
        if (lit[q] && label[q] === -1) { label[q] = start; stack.push(q); }
      }
    }
    if (members.length > maxArea) continue;
    const R = 6, around = box(x0 - R, y0 - R, x1 + R, y1 + R);
    const density = (around.sum - members.length) / (around.area - members.length);
    if (density >= maxDensity) continue;
    specks++; speckPixels += members.length;
    for (const p of members) removed[p] = 1;
  }

  // Remove the specks, then clear faint grey wherever almost nothing nearby is light.
  const kept = new Uint8Array(N);
  for (let p = 0; p < N; p++) kept[p] = lit[p] && !removed[p] ? 1 : 0;
  const keptBox = integral(kept);
  let hazePixels = 0;
  const hazed = new Uint8Array(N);
  for (let p = 0; p < N; p++) {
    const i = p * 4;
    if (!d[i + 3]) continue;
    if (removed[p]) { d[i] = d[i + 1] = d[i + 2] = 0; continue; }
    if (lit[p] || lum[p] < 0.02) continue;
    const px = p % W, py = (p / W) | 0;
    const near = keptBox(px - HAZE_RADIUS, py - HAZE_RADIUS, px + HAZE_RADIUS, py + HAZE_RADIUS);
    if (near.sum / near.area < HAZE_DENSITY) { d[i] = d[i + 1] = d[i + 2] = 0; hazed[p] = 1; hazePixels++; }
  }
  x.putImageData(id, 0, 0);

  // Diff: the original, removed specks in red, cleared haze in blue.
  const dc = new OffscreenCanvas(W, H), dx = dc.getContext("2d");
  const dd = new ImageData(new Uint8ClampedArray(orig), W, H);
  for (let p = 0; p < N; p++) {
    const i = p * 4;
    if (removed[p]) { dd.data[i] = 255; dd.data[i + 1] = 0; dd.data[i + 2] = 0; dd.data[i + 3] = 255; }
    else if (hazed[p]) { dd.data[i] = 0; dd.data[i + 1] = 90; dd.data[i + 2] = 255; dd.data[i + 3] = 255; }
  }
  dx.putImageData(dd, 0, 0);

  const toB64 = async (canvas) => {
    const buf = new Uint8Array(await (await canvas.convertToBlob({ type: "image/png" })).arrayBuffer());
    let s = ""; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    return btoa(s);
  };
  return { out: await toB64(c), diff: await toB64(dc), stats: { specks, speckPixels, hazePixels, size: [W, H] } };
}"""

uri = "data:image/png;base64," + base64.b64encode(src.read_bytes()).decode()
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chromium", headless=True)
    result = browser.new_page().evaluate(JS, [uri, max_area, max_density])
    browser.close()
dst.write_bytes(base64.b64decode(result["out"]))
diff.write_bytes(base64.b64decode(result["diff"]))
print(json.dumps(result["stats"]))
