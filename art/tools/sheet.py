"""Contact sheet on the panel colour, for checking renders and icons side by side.

Usage: python art/tools/sheet.py <out.png> <width> <img> [<img> ...]   (a lone / starts a new row)
  e.g.  python art/tools/sheet.py sheet.png 136 site/icons/*.webp
"""
import base64, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
out, width, items = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
uri = lambda p: f"data:image/{'webp' if p.endswith('.webp') else 'png'};base64," + base64.b64encode(Path(p).read_bytes()).decode()
rows, row = [], []
for a in items:
    if a == "/": rows.append(row); row = []
    else: row.append(a)
rows.append(row)
html = '<body style="margin:0;padding:16px;background:#120d05;display:flex;flex-direction:column;gap:16px">' + "".join(
    '<div style="display:flex;gap:16px;align-items:flex-start">' + "".join(f'<img src="{uri(p)}" style="width:{width}px;display:block">' for p in r) + "</div>" for r in rows) + "</body>"
with sync_playwright() as p:
    b = p.chromium.launch(channel="chromium", headless=True); pg = b.new_page(viewport={"width": 32 + max(len(r) for r in rows) * (width + 16), "height": 200})
    pg.set_content(html); pg.wait_for_timeout(300); pg.screenshot(path=str(out), full_page=True); b.close()
