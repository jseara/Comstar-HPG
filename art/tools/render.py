"""Recolour shaded logos as mono-amber phosphor, with the same look as the ComStar render.

Usage: python art/tools/render.py <out-dir> <name>=<image> [<name>=<image> ...]
  e.g.  python art/tools/render.py out red-wolf=~/Downloads/wolf.png
For each name writes <name>-amber.png (transparent, glow, for a page),
<name>-amber-crt.png (dark glass, bloom, scanlines, vignette, curvature) and
<name>-amber-icon.png (the CRT framing and bloom on transparency, for the icon slot).

Each pixel becomes an emission level t in [0, 1] (per logo, below), and t runs along the
ComStar palette: off, dim ring, segments, text, star. The result is stored as light on
black: composited over black it gives exactly that emission, so dark parts are see-through.

The name picks the logo's entry in LEVEL. A new logo needs its own entry there, saying how bright
each of its colours should be. The ramp barely changes above about 0.6, so parts that should read
apart want levels below 0.6, or near 1 for the palest highlights; black outlines want 0.
A logo may also have a SHAPE entry, run after LEVEL, for what depends on whole areas rather than
single colours: filling, outlining, or clearing an area so it is see-through, glow included.

The source is first cropped to its visible part. The CRT and icon tiles are 1440 px squares
with the logo 1080 px on its long side. In the icon the logo's top sits 180 px down, an eighth,
whatever its shape, so a wide logo still lines up with the CHANNEL OPEN line; the CRT tile
centres it.
"""
import base64
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

out_dir = Path(sys.argv[1])
jobs = [arg.split("=", 1) for arg in sys.argv[2:]]

JS = r"""async ([name, src]) => {
  const img = new Image(); img.src = src; await img.decode();

  // Drop stray scraps (visible pieces under 0.1% of the largest), then crop to what is left, so
  // empty canvas round a logo does not shrink it in the tile.
  const sw = img.naturalWidth, sh = img.naturalHeight;
  const probe = new OffscreenCanvas(sw, sh), pc = probe.getContext("2d");
  pc.drawImage(img, 0, 0);
  const pid = pc.getImageData(0, 0, sw, sh), pd = pid.data;
  const piece = new Int32Array(sw * sh).fill(-1), sizes = [];
  for (let s = 0; s < sw * sh; s++) {
    if (piece[s] !== -1 || pd[s * 4 + 3] <= 8) continue;
    const k = sizes.length, stack = [s]; let n = 0; piece[s] = k;
    while (stack.length) {
      const p = stack.pop(); n++;
      const px = p % sw, py = (p / sw) | 0;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const qx = px + dx, qy = py + dy;
        if (qx < 0 || qy < 0 || qx >= sw || qy >= sh) continue;
        const q = qy * sw + qx;
        if (piece[q] === -1 && pd[q * 4 + 3] > 8) { piece[q] = k; stack.push(q); }
      }
    }
    sizes.push(n);
  }
  const keep = sizes.map((n) => n >= 0.001 * Math.max(...sizes));
  let sx0 = sw, sy0 = sh, sx1 = -1, sy1 = -1, scraps = 0;
  for (let p = 0; p < sw * sh; p++) {
    if (piece[p] === -1) continue;
    if (!keep[piece[p]]) { pd[p * 4 + 3] = 0; scraps++; continue; }
    const x = p % sw, y = (p / sw) | 0;
    if (x < sx0) sx0 = x; if (x > sx1) sx1 = x; if (y < sy0) sy0 = y; if (y > sy1) sy1 = y;
  }
  pc.putImageData(pid, 0, 0);
  const cw = sx1 - sx0 + 1, ch = sy1 - sy0 + 1;

  // Work at 1200 px on the long side at least, so small scans get smooth edges.
  const up = Math.max(1, 1200 / Math.max(cw, ch));
  const W = Math.round(cw * up), H = Math.round(ch * up);
  const base = new OffscreenCanvas(W, H), bx = base.getContext("2d");
  bx.imageSmoothingQuality = "high";
  bx.drawImage(probe, sx0, sy0, cw, ch, 0, 0, W, H);
  const id = bx.getImageData(0, 0, W, H), d = id.data;

  const clamp = (v) => Math.min(1, Math.max(0, v));
  const smooth = (a, b, v) => { const s = clamp((v - a) / (b - a)); return s * s * (3 - 2 * s); };
  const RAMP = [[0, [0, 0, 0]], [0.3, [150, 88, 5]], [0.6, [238, 150, 0]], [0.85, [255, 176, 0]], [1, [255, 208, 112]]];
  const emit = (t) => {
    t = clamp(t);
    for (let k = 1; k < RAMP.length; k++) {
      const [t1, c1] = RAMP[k], [t0, c0] = RAMP[k - 1];
      if (t <= t1) { const f = (t - t0) / (t1 - t0); return c0.map((v, j) => v + (c1[j] - v) * f); }
    }
    return RAMP[RAMP.length - 1][1];
  };

  // Colour parts of the wolf, shared by its LEVEL and SHAPE entries.
  const wolfParts = (r, g, b) => {
    const yellow = smooth(170, 220, g);
    const pink = (1 - yellow) * smooth(60, 100, b) * smooth(190, 220, r);
    const orange = (1 - yellow) * (1 - pink) * smooth(45, 75, g) * smooth(190, 220, r);
    return { yellow, pink, orange };
  };

  const LEVEL = {
    // Teal serpent and border glow bright; the grey leather is a faint plate, its bevel a little brighter.
    "serpent-shield": (r, g, b, lum) => {
      const teal = smooth(40, 110, (g + b) / 2 - r);
      const tealT = 0.82 + 0.08 * smooth(0.45, 0.75, lum);
      const greyT = 0.48 * smooth(0.15, 0.8, lum);
      return teal * tealT + (1 - teal) * greyT;
    },
    // The red disc glows, the black dragon is cut out of it, and its gloss shows as dim streaks.
    dragon: (r, g, b, lum) => {
      const red = smooth(25, 70, r - (g + b) / 2);
      const fieldT = 0.55 + 0.25 * smooth(110, 220, r);
      const glossT = 0.5 * smooth(0.12, 0.85, lum);
      return red * fieldT + (1 - red) * glossT;
    },
    // Line art: white rays, ring and sword bright, the grey fist in between, black off.
    "fist-sword": (r, g, b, lum) => 0.86 * smooth(0.04, 0.9, lum),
    // Yellow ring and fangs brightest, then the white claw marks, then the bear's face; the blue
    // star arms are mid, lighter towards their centres, and the black field between them is off.
    "polar-bear": (r, g, b, lum) => {
      const yellow = smooth(60, 120, (r + g) / 2 - b);
      const blue = smooth(40, 100, b - r);
      const blueT = 0.3 + 0.32 * smooth(0.25, 0.75, lum);
      const restT = 0.92 * clamp((lum - 0.1) / 0.84);
      return yellow * 0.96 + (1 - yellow) * (blue * blueT + (1 - blue) * restT);
    },
    // Yellow stars and fangs brightest, the red head bright, its darker red planes mid and its
    // brown ones dim. The orange bar behind is off; SHAPE clears it and outlines it.
    "red-wolf": (r, g, b, lum) => {
      const { yellow, pink, orange } = wolfParts(r, g, b);
      const redT = 0.22 * smooth(40, 110, r) + 0.24 * smooth(110, 170, r) + 0.4 * smooth(185, 230, r);
      const rest = 1 - yellow - pink - orange;
      return yellow * 0.98 + pink * 0.66 + rest * redT;
    },
    // The textured shadow jaguar is the bright subject, its white eyes and gold teeth brightest; the
    // slate-blue rays behind are dim (SHAPE makes them solid), the brown pack dimmer, and the
    // black outlines are off.
    "shadow-jaguar": (r, g, b, lum) => {
      const gate = smooth(28, 48, Math.max(r, g, b));
      const gold = smooth(80, 120, r - b);
      const brown = (1 - gold) * smooth(25, 60, r - b);
      const blue = (1 - gold) * (1 - brown) * smooth(8, 22, b - r);
      const greyT = 0.42 + 0.22 * smooth(0.15, 0.42, lum) + 0.3 * smooth(0.55, 0.85, lum);
      const starT = 0.2 + 0.14 * smooth(0.08, 0.3, lum);
      const rest = 1 - gold - brown - blue;
      return gate * (gold * 1 + brown * 0.32 + blue * starT + rest * greyT);
    },
    // The green falcon is mid, its shading kept, so its yellow beak, talons and rim and the blade
    // (SHAPE) stand out above it. The black hilt is a dim body with a brighter gloss. The pale blue
    // plate behind is dim, its light bevels and inset lines a little brighter, the red line round
    // it dim, and the purple frame and slot are off.
    "jade-falcon": (r, g, b, lum) => {
      const spread = Math.max(r, g, b) - Math.min(r, g, b);
      const green = smooth(8, 30, g - Math.max(r, b));
      const yellow = (1 - green) * smooth(50, 100, Math.min(r, g) - b);
      const red = (1 - green) * (1 - yellow) * smooth(60, 120, r - Math.max(g, b));
      const hilt = (1 - green - yellow - red) * (1 - smooth(35, 50, spread)) * (1 - smooth(28, 40, b - g)) * (1 - smooth(0.7, 0.8, lum));
      const rest = 1 - green - yellow - red - hilt;
      const falconT = 0.15 + 0.15 * smooth(0.36, 0.62, lum);
      const hiltT = 0.08 + 0.3 * smooth(0.15, 0.6, lum);
      const plateT = smooth(0.32, 0.42, lum) * (0.05 + 0.04 * smooth(0.45, 0.8, lum) + 0.08 * smooth(0.85, 0.97, lum));
      return green * falconT + yellow * 0.95 + red * 0.18 + hilt * hiltT + rest * plateT;
    },
  };
  const level = LEVEL[name];
  if (!level) throw new Error(`no LEVEL entry for ${name}: add one to render.py`);

  // Masks for SHAPE are Uint8Arrays over the working pixels. Growing and shrinking use a square
  // brush of side 2r + 1; shrinking treats beyond the edge as inside, so shapes there survive.
  const N = W * H;
  const lumOf = (p) => (0.2126 * d[p * 4] + 0.7152 * d[p * 4 + 1] + 0.0722 * d[p * 4 + 2]) / 255;
  const boxCount = (mask) => {
    const s = new Float64Array((W + 1) * (H + 1));
    for (let y = 0; y < H; y++) {
      let row = 0;
      for (let x = 0; x < W; x++) { row += mask[y * W + x]; s[(y + 1) * (W + 1) + x + 1] = s[y * (W + 1) + x + 1] + row; }
    }
    return (x0, y0, x1, y1) => {
      x0 = Math.max(0, x0); y0 = Math.max(0, y0); x1 = Math.min(W - 1, x1); y1 = Math.min(H - 1, y1);
      const sum = s[(y1 + 1) * (W + 1) + x1 + 1] - s[y0 * (W + 1) + x1 + 1] - s[(y1 + 1) * (W + 1) + x0] + s[y0 * (W + 1) + x0];
      return { sum, area: (x1 - x0 + 1) * (y1 - y0 + 1) };
    };
  };
  const grow = (mask, r) => {
    const count = boxCount(mask), out = new Uint8Array(N);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) out[y * W + x] = count(x - r, y - r, x + r, y + r).sum > 0 ? 1 : 0;
    return out;
  };
  const shrink = (mask, r) => {
    const count = boxCount(mask), out = new Uint8Array(N);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      const box = count(x - r, y - r, x + r, y + r);
      out[y * W + x] = box.sum === box.area ? 1 : 0;
    }
    return out;
  };
  const pieces = (mask) => {   // 8-connected pieces: a label per pixel (-1 outside) and their sizes
    const label = new Int32Array(N).fill(-1), sizes = [];
    for (let start = 0; start < N; start++) {
      if (!mask[start] || label[start] !== -1) continue;
      const k = sizes.length, stack = [start]; let n = 0; label[start] = k;
      while (stack.length) {
        const q = stack.pop(); n++;
        const qx = q % W, qy = (q / W) | 0;
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          const nx = qx + dx, ny = qy + dy;
          if (nx < 0 || ny < 0 || nx >= W || ny >= H) continue;
          const o = ny * W + nx;
          if (mask[o] && label[o] === -1) { label[o] = k; stack.push(o); }
        }
      }
      sizes.push(n);
    }
    return { label, sizes };
  };

  // Each entry gets t, the level of every pixel, to change in place; it may also set alpha in d.
  // It returns { clear, note }: clear marks areas to make fully see-through, glow included.
  const SHAPE = {
    // The six black wedges between the star arms are see-through. They are the big dark areas left
    // once the thin black outlines are shrunk away and the rest grown back; the mouth is smaller
    // and stays as it was.
    "polar-bear": (t) => {
      const dark = new Uint8Array(N);
      for (let p = 0; p < N; p++) dark[p] = d[p * 4 + 3] > 128 && lumOf(p) < 0.2 ? 1 : 0;
      const { label, sizes } = pieces(grow(shrink(dark, 6), 6));
      const wedge = new Uint8Array(N);
      for (let p = 0; p < N; p++) if (label[p] >= 0 && sizes[label[p]] >= 0.015 * N) { wedge[p] = 1; t[p] = 0; }
      const shares = sizes.filter((n) => n >= 0.002 * N).sort((a, b) => b - a).map((n) => +(n / N).toFixed(4));
      return { clear: shrink(wedge, 3), note: { darkAreas: shares } };
    },
    // The slate-blue rays are solid: one level all over, with the grunge's darkest patches filled.
    // Growing the blue and shrinking it back fills holes and bays narrower than the brush, and
    // stops at the jaguar, whose grey, gold and brown are not blue.
    // The claws are the palest parts, so they stand out from the fur. They are as dark as the fur
    // but neutral grey where the fur is warm; shrinking and regrowing that grey drops the thin
    // neutral bevel just inside the jaguar's outline and keeps the claws (and eyes).
    "shadow-jaguar": (t) => {
      const neutral = new Uint8Array(N);
      for (let p = 0; p < N; p++) {
        const i = p * 4, r = d[i], g = d[i + 1], b = d[i + 2], mx = Math.max(r, g, b);
        neutral[p] = d[i + 3] > 128 && mx >= 30 && b - r < 5 && (r - b) / mx <= 0.08 ? 1 : 0;
      }
      // Regrow each claw a pixel at a time through connected grey, so the pointed tips come back
      // but the black outline round it stops the growth; then close small warm specks inside.
      const reach = grow(shrink(neutral, 4), 4);
      for (let p = 0; p < N; p++) reach[p] &= neutral[p];
      for (let step = 0; step < 12; step++) {
        const next = grow(reach, 1);
        for (let p = 0; p < N; p++) reach[p] = next[p] & neutral[p];
      }
      const claw = shrink(grow(reach, 3), 3);
      let claws = 0;
      for (let p = 0; p < N; p++) {
        const i = p * 4;
        if (!claw[p] || d[i + 3] <= 128 || Math.max(d[i], d[i + 1], d[i + 2]) < 30) continue;
        t[p] = Math.max(t[p], 0.9 + 0.1 * smooth(0.15, 0.35, lumOf(p))); claws++;
      }

      const blue = new Uint8Array(N);
      for (let p = 0; p < N; p++) blue[p] = d[p * 4 + 3] > 128 && d[p * 4 + 2] - d[p * 4] >= 5 ? 1 : 0;
      const ray = shrink(grow(blue, 16), 16);
      let filled = 0;
      for (let p = 0; p < N; p++) {
        const i = p * 4, r = d[i], g = d[i + 1], b = d[i + 2];
        if (!ray[p] || d[i + 3] <= 128) continue;
        if (b - r < 3 && Math.max(r, g, b) >= 60) continue;   // the jaguar's grey, gold and brown
        t[p] = 0.3; filled++;
      }
      return { note: { rayPixels: filled, clawPixels: claws } };
    },
    // The orange bar is see-through, with a thin line round its edge wherever the edge shows. The
    // edges are straight: the first and last rows and columns that are mostly orange. A point of
    // the line is lit only if the bar just inside it is orange, so the line breaks where the head,
    // an ear or a star is in front.
    "red-wolf": (t) => {
      const orange = new Uint8Array(N);
      for (let p = 0; p < N; p++) {
        const i = p * 4;
        orange[p] = d[i + 3] > 128 && wolfParts(d[i], d[i + 1], d[i + 2]).orange > 0.5 ? 1 : 0;
      }
      const rowCount = (y) => { let n = 0; for (let x = 0; x < W; x++) n += orange[y * W + x]; return n; };
      let y0 = 0; while (y0 < H && rowCount(y0) < 0.25 * W) y0++;
      let y1 = H - 1; while (y1 > y0 && rowCount(y1) < 0.25 * W) y1--;
      const colCount = (x) => { let n = 0; for (let y = y0; y <= y1; y++) n += orange[y * W + x]; return n; };
      let x0 = 0; while (x0 < W && colCount(x0) < 0.25 * (y1 - y0 + 1)) x0++;
      let x1 = W - 1; while (x1 > x0 && colCount(x1) < 0.25 * (y1 - y0 + 1)) x1--;

      const OUT = 4, IN = 4, PROBE = 10, LINE_T = 0.6;   // the line straddles the bar's edge, 8 px wide
      const line = new Uint8Array(N);
      for (let y = Math.max(0, y0 - OUT); y <= Math.min(H - 1, y1 + OUT); y++) {
        for (let x = Math.max(0, x0 - OUT); x <= Math.min(W - 1, x1 + OUT); x++) {
          if (x >= x0 + IN && x <= x1 - IN && y >= y0 + IN && y <= y1 - IN) continue;
          const px = Math.min(Math.max(x, x0 + PROBE), x1 - PROBE), py = Math.min(Math.max(y, y0 + PROBE), y1 - PROBE);
          if (!orange[py * W + px]) continue;   // something is in front of the edge here
          const p = y * W + x, i = p * 4;
          if (d[i + 3] > 128 && !orange[p] && Math.max(d[i], d[i + 1], d[i + 2]) >= 70) continue;   // a lit part in front
          d[i + 3] = 255; t[p] = LINE_T; line[p] = 1;
        }
      }
      const open = new Uint8Array(N);
      for (let p = 0; p < N; p++) if (orange[p] && !line[p]) { open[p] = 1; t[p] = 0; }
      return { clear: shrink(open, 3), note: { bar: [x0, y0, x1, y1] } };
    },
    // The blade is the same pale blue as the plate, so colour cannot tell them apart; its cyan
    // spine line can. The spine is fitted as a straight line and the blade is the band from 14 px
    // above it to 30 px below (measured on the source), between the guard and the tip. Inside the
    // band the blade is bright, the spine a dim groove. The talons, in front, are as bright as the
    // blade, so a thin dark ring round them keeps them apart.
    // Also drops the faint stray line the source has at the bottom left.
    "jade-falcon": (t) => {
      const solid = new Uint8Array(N);
      for (let p = 0; p < N; p++) solid[p] = d[p * 4 + 3] >= 128 ? 1 : 0;
      const near = grow(solid, 3);
      let stray = 0;
      for (let p = 0; p < N; p++) if (d[p * 4 + 3] && !near[p]) { d[p * 4 + 3] = 0; t[p] = 0; stray++; }

      const isCyan = (i) => d[i + 3] > 128 && d[i + 2] > 180 && d[i] < 90 && d[i + 1] - d[i] > 80;
      let n = 0, sx = 0, sy = 0, sxx = 0, sxy = 0;
      for (let p = 0; p < N; p++) if (isCyan(p * 4)) { const x = p % W, y = (p / W) | 0; n++; sx += x; sy += y; sxx += x * x; sxy += x * y; }
      const m = (n * sxy - sx * sy) / (n * sxx - sx * sx), c = (sy - m * sx) / n, L = Math.hypot(1, m);
      const across = (x, y) => (y - m * x - c) / L, along = (x, y) => (x + m * y) / L;
      let a0 = Infinity, a1 = -Infinity;
      for (let p = 0; p < N; p++) if (isCyan(p * 4)) { const a = along(p % W, (p / W) | 0); a0 = Math.min(a0, a); a1 = Math.max(a1, a); }

      let blade = 0;
      const band = new Uint8Array(N);
      for (let p = 0; p < N; p++) {
        const x = p % W, y = (p / W) | 0, s = across(x, y), a = along(x, y);
        if (s < -14 * up || s > 30 * up || a < a0 - 2 * up || a > a1 + 30 * up) continue;
        band[p] = 1;
        const i = p * 4, r = d[i], g = d[i + 1], b = d[i + 2], lum = lumOf(p);
        if (d[i + 3] <= 128 || lum < 0.3) continue;   // the guard, and the frame beyond the tip
        if (g - Math.max(r, b) > 8 || Math.min(r, g) - b > 50 || r - Math.max(g, b) > 60) continue;   // falcon, talons
        t[p] = isCyan(i) ? 0.24 : 0.6 + 0.3 * smooth(0.45, 0.95, lum) + 0.1 * smooth(0.96, 0.99, lum); blade++;
      }

      // Talons: small yellow or red pieces that reach into the band (the red frame line is one big piece).
      const claw = new Uint8Array(N);
      for (let p = 0; p < N; p++) {
        const i = p * 4, r = d[i], g = d[i + 1], b = d[i + 2];
        claw[p] = d[i + 3] > 128 && g - Math.max(r, b) <= 8 && (Math.min(r, g) - b > 50 || r - Math.max(g, b) > 60) ? 1 : 0;
      }
      const { label, sizes } = pieces(claw), onBlade = new Set();
      for (let p = 0; p < N; p++) if (band[p] && label[p] >= 0 && sizes[label[p]] < 0.005 * N) onBlade.add(label[p]);
      const talon = new Uint8Array(N);
      for (let p = 0; p < N; p++) talon[p] = label[p] >= 0 && onBlade.has(label[p]) ? 1 : 0;
      const ring = grow(talon, Math.round(2 * up));
      let ringed = 0;
      for (let p = 0; p < N; p++) if (ring[p] && !talon[p] && d[p * 4 + 3] > 128) { t[p] = Math.min(t[p], 0.1); ringed++; }
      return { note: { stray, bladePixels: blade, talons: onBlade.size, ringPixels: ringed, spine: [+m.toFixed(4), +c.toFixed(1)] } };
    },
  };

  const t = new Float32Array(N);
  for (let p = 0; p < N; p++) if (d[p * 4 + 3] > 0) t[p] = level(d[p * 4], d[p * 4 + 1], d[p * 4 + 2], lumOf(p));
  const shaped = SHAPE[name] ? SHAPE[name](t) : {};

  for (let i = 0; i < d.length; i += 4) {
    const a = d[i + 3] / 255;
    if (a === 0) continue;
    const e = emit(t[i / 4]).map((v) => v * a);
    const alpha = Math.max(e[0], e[1], e[2]) / 255;
    if (alpha < 1 / 255) { d[i + 3] = 0; continue; }
    d[i] = Math.min(255, e[0] / alpha); d[i + 1] = Math.min(255, e[1] / alpha); d[i + 2] = Math.min(255, e[2] / alpha);
    d[i + 3] = Math.round(alpha * 255);
  }
  bx.putImageData(id, 0, 0);

  const toB64 = async (canvas) => {
    const buf = new Uint8Array(await (await canvas.convertToBlob({ type: "image/png" })).arrayBuffer());
    let s = ""; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const drawLogo = (ctx, scale, ox, oy) => ctx.drawImage(base, ox, oy, W * scale, H * scale);
  // SHAPE's clear areas as a soft-edged stencil, cut out after the glow is drawn.
  let stencil = null;
  if (shaped.clear) {
    const hard = new OffscreenCanvas(W, H), hx = hard.getContext("2d"), hd = hx.createImageData(W, H);
    for (let p = 0; p < N; p++) if (shaped.clear[p]) hd.data[p * 4 + 3] = 255;
    hx.putImageData(hd, 0, 0);
    stencil = new OffscreenCanvas(W, H);
    const sx = stencil.getContext("2d"); sx.filter = "blur(2px)"; sx.drawImage(hard, 0, 0);
  }
  const cutClear = (ctx, scale, ox, oy) => {
    if (!stencil) return;
    ctx.save();
    ctx.filter = "none"; ctx.globalAlpha = 1; ctx.globalCompositeOperation = "destination-out";
    ctx.drawImage(stencil, ox, oy, W * scale, H * scale);
    ctx.restore();
  };
  // The CRT tile's bloom: wide, middle and tight halos, the logo, and phosphor persistence.
  const bloom = (ctx, scale, ox, oy) => {
    ctx.globalCompositeOperation = "lighter";
    ctx.filter = "blur(60px)"; ctx.globalAlpha = 0.35; drawLogo(ctx, scale, ox, oy);
    ctx.filter = "blur(18px)"; ctx.globalAlpha = 0.45; drawLogo(ctx, scale, ox, oy);
    ctx.filter = "blur(4px)"; ctx.globalAlpha = 0.55; drawLogo(ctx, scale, ox, oy);
    ctx.filter = "none"; ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1; drawLogo(ctx, scale, ox, oy);
    ctx.globalAlpha = 0.22; drawLogo(ctx, scale, ox + 3, oy);   // phosphor persistence trailing the beam
    ctx.globalAlpha = 1;
  };

  // Page version: transparent, logo plus a soft glow halo, padded so the glow is not clipped.
  const pad = 80 * up, PS = 1000 / (Math.max(W, H) + 2 * pad);
  const PW = Math.round((W + 2 * pad) * PS), PH = Math.round((H + 2 * pad) * PS);
  const page = new OffscreenCanvas(PW, PH), px = page.getContext("2d");
  const pox = pad * PS, poy = pad * PS;
  px.filter = "blur(14px)"; px.globalAlpha = 0.55; drawLogo(px, PS, pox, poy);
  px.filter = "blur(4px)"; px.globalAlpha = 0.6; drawLogo(px, PS, pox, poy);
  px.filter = "none"; px.globalAlpha = 1; drawLogo(px, PS, pox, poy);
  cutClear(px, PS, pox, poy);

  // CRT version: a square 1440 px tube, the logo 1080 px on its long side and centred.
  const CS = 1080 / Math.max(W, H), CW = 1440, CH = 1440;
  const crt = new OffscreenCanvas(CW, CH), cx = crt.getContext("2d");
  const glass = cx.createRadialGradient(CW / 2, CH * 0.45, 0, CW / 2, CH * 0.45, Math.max(CW, CH) * 0.7);
  glass.addColorStop(0, "#1a1105"); glass.addColorStop(1, "#070401");
  cx.fillStyle = glass; cx.fillRect(0, 0, CW, CH);
  const cox = (CW - W * CS) / 2, coy = (CH - H * CS) / 2;
  bloom(cx, CS, cox, coy);
  cutClear(cx, CS, cox, coy);   // then put the bare glass back behind what was cut
  cx.globalCompositeOperation = "destination-over"; cx.fillRect(0, 0, CW, CH);
  cx.globalCompositeOperation = "source-over";

  // Icon version: the same framing and bloom with no glass, so it sits on whatever is behind
  // it, and the logo's top an eighth down so every icon lines up.
  const iconCanvas = new OffscreenCanvas(CW, CH), ix = iconCanvas.getContext("2d");
  bloom(ix, CS, cox, (CH - 1080) / 2);
  cutClear(ix, CS, cox, (CH - 1080) / 2);

  const srcData = cx.getImageData(0, 0, CW, CH).data;
  const out = cx.createImageData(CW, CH), o = out.data;
  const K = 0.055, R = 70, PERIOD = 4;
  let seed = 7; const rand = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
  const sample = (x, y, ch) => {
    const x0 = Math.floor(x), y0 = Math.floor(y), fx = x - x0, fy = y - y0;
    const at = (xx, yy) => srcData[(Math.min(CH - 1, Math.max(0, yy)) * CW + Math.min(CW - 1, Math.max(0, xx))) * 4 + ch];
    return (at(x0, y0) * (1 - fx) + at(x0 + 1, y0) * fx) * (1 - fy) + (at(x0, y0 + 1) * (1 - fx) + at(x0 + 1, y0 + 1) * fx) * fy;
  };
  for (let y = 0; y < CH; y++) {
    const ny = (y / (CH - 1)) * 2 - 1;
    const phase = (y % PERIOD) / PERIOD;
    const scan = 0.6 + 0.4 * Math.cos(phase * Math.PI * 2) ** 2;
    const band = 1 + 0.07 * Math.exp(-(((y - CH * 0.34) / 46) ** 2));
    for (let x = 0; x < CW; x++) {
      const nx = (x / (CW - 1)) * 2 - 1, r2 = nx * nx + ny * ny;
      const f = 1 + K * r2;
      const sx = ((nx * f + 1) / 2) * (CW - 1), sy = ((ny * f + 1) / 2) * (CH - 1);
      const i = (y * CW + x) * 4;
      const ex = Math.max(0, R - sx, sx - (CW - 1 - R)), ey = Math.max(0, R - sy, sy - (CH - 1 - R));
      const corner = Math.hypot(ex, ey);
      if (sx < 0 || sy < 0 || sx > CW - 1 || sy > CH - 1 || corner > R) {
        o[i] = 0; o[i + 1] = 0; o[i + 2] = 0; o[i + 3] = 255; continue;
      }
      const edge = Math.min(1, (R - corner) / 2.5);
      const vignette = Math.max(0, 1 - 0.55 * r2 ** 1.6);
      const grain = 1 + (rand() - 0.5) * 0.09;
      const k = scan * band * vignette * grain * edge;
      o[i] = Math.min(255, sample(sx, sy, 0) * k);
      o[i + 1] = Math.min(255, sample(sx, sy, 1) * k);
      o[i + 2] = Math.min(255, sample(sx, sy, 2) * k);
      o[i + 3] = 255;
    }
  }
  cx.putImageData(out, 0, 0);

  return { page: await toB64(page), crt: await toB64(crt), icon: await toB64(iconCanvas),
           shape: shaped.note, sizes: { scraps, crop: [sx0, sy0, cw, ch], work: [W, H], page: [PW, PH], crt: [CW, CH] } };
}"""

out_dir.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chromium", headless=True)
    pg = browser.new_page()
    for name, path in jobs:
        mime = "image/png" if path.endswith(".png") else "image/webp"
        src = f"data:{mime};base64," + base64.b64encode(Path(path).read_bytes()).decode()
        result = pg.evaluate(JS, [name, src])
        (out_dir / f"{name}-amber.png").write_bytes(base64.b64decode(result["page"]))
        (out_dir / f"{name}-amber-crt.png").write_bytes(base64.b64decode(result["crt"]))
        (out_dir / f"{name}-amber-icon.png").write_bytes(base64.b64decode(result["icon"]))
        print(name, result["sizes"], result.get("shape") or "")
    browser.close()
