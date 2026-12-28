"""Tests for the BattleTech chat page in site/ and the files that publish it.

Static checks cover the site/ file layout and the visitor icons, how index.html loads its files,
the schema comment in site/content.js, the GitHub Pages workflow (read as text), the README, and
the git freeze against the base commit. Browser checks drive the page in headless Chromium through
Playwright, served under /battletech-website/ as on GitHub Pages, from a site root, and opened from
disk. They cover the DOM and stage contract: content validation and the error screen, the boot
screen and its line under the logo, the header date from index.html, the select screen, the
uplink animation, the typewriter chat log, the Japanese transcription, visitor icons, the choice
buttons, text rendering, auto-scroll, theme properties, responsive layout, keyboard use, reduced
motion and runtime requests.

Every duration, rate and gap is measured on Playwright's fake clock (page.clock), so there are no
wall-clock timing thresholds. Real time is only used as a generous upper bound while waiting.
"""

import colorsys
import copy
import datetime
import functools
import http.server
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright

    HAVE_PLAYWRIGHT = True
except ImportError:
    HAVE_PLAYWRIGHT = False

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
WORKFLOW = ROOT / ".github" / "workflows" / "pages.yml"
README = ROOT / "README.md"
BASE_COMMIT = "aab46d80fe36e6357b6283d3415e5bd1b70933a6"
BROWSER_CHANNEL = "chromium"

LOGO = "comstar-amber.webp"
FONT = "battletecholdstyle_211102.ttf"
SITE_FILES = {"index.html", "style.css", "chat.js", "content.js", LOGO, FONT}
# Visitor icons live in site/icons/, the only folder in site/. These three ship; the owner may
# add more, so ICONS is every WebP there.
SHIPPED_ICONS = {"serpent-shield-crt.webp", "dragon-crt.webp", "fist-sword-crt.webp",
                 "polar-bear-crt.webp", "red-wolf-crt.webp", "shadow-jaguar-crt.webp"}
ICONS = {p.name for p in (SITE / "icons").glob("*.webp")}
ICON_PATHS = {f"icons/{name}" for name in ICONS}
# The boot screen's logo and font and the visitor icons are the only image and font files
# allowed in the site. art/ holds the full-size artwork the logo and icons were made from.
SITE_ASSETS = {f"site/{LOGO}", f"site/{FONT}"} | {f"site/{path}" for path in ICON_PATHS}
ART_PREFIX = "art/"
ALLOWED_CHANGES = {
    "site/index.html",
    "site/style.css",
    "site/chat.js",
    "site/content.js",
    f"site/{LOGO}",
    f"site/{FONT}",
    *SITE_ASSETS,
    ".github/workflows/pages.yml",
    ".gitattributes",
    ".gitignore",
    "README.md",
    "tests/__init__.py",
    "tests/test_chat.py",
}
FONT_SUFFIXES = {".woff", ".woff2", ".ttf", ".otf", ".eot"}
IMAGE_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".ico", ".svg", ".tif", ".tiff",
}
TOOLING_NAMES = {
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb",
    "node_modules",
}

STAGES = ["boot", "select", "animation", "intro", "choice", "response", "done"]
SCREEN_FOR_STAGE = {
    "boot": "boot-screen",
    "select": "select-screen",
    "animation": "animation-screen",
    "intro": "chat-screen",
    "choice": "chat-screen",
    "response": "chat-screen",
    "done": "chat-screen",
    "error": "error-screen",
}
DEFAULT_TITLE = "HPG TERMINAL"
DEFAULT_SENDER = "HPG RELAY"
DEFAULT_ACCEPT = "ACCEPT"
DEFAULT_DECLINE = "DECLINE"

CLOCK_START = datetime.datetime(2026, 1, 1, 12, 0, 0)
MIN_CHARS_PER_SECOND = 30
# One frame of slack for implementations that reveal by elapsed time per animation frame.
RATE_SLACK_MS = 100
STAGE_TIMEOUT_MS = 10_000
# Boot timing: the in and out phases, the shortest hold, and the hold for the longest line.
BOOT_IN_MS = 1150
BOOT_OUT_MS = 1080
BOOT_MIN_HOLD_MS = 1300
BOOT_HOLD_LIMIT_MS = 5000
BOOT_LINE_LONG = "Courtesy of your friendly neighborhood telecom company."

# Markup that must show up literally; the data-xss marker finds any element it would create.
XSS_IMG = '<img src=x onerror=alert(1) data-xss="img">'
XSS_B = '<b data-xss="b">bold</b>'

ALPHA = {
    "id": "alpha",
    "name": "Alpha Tester",
    "intro": [
        "Signal check on channel four.",
        "Line one of two\nLine two of two",
        "Third intro line here.",
    ],
    "accept": ["Accept reply number one.", "Accept reply\nwith a break."],
    "decline": ["Decline reply number one.", "Decline reply number two."],
    "rank": "unknown fields are ignored",
}
BETA = {
    "id": "beta",
    "name": "Beta Example",
    "intro": [],
    "accept": [],
    "decline": ["Beta decline only message."],
    "animation": "uplink",
}
GAMMA = {
    "id": "gamma",
    "name": "Gamma Person",
    "intro": ["Gamma intro message."],
    "accept": ["Gamma accept message."],
    "decline": [],
}
FIXTURE = {
    "title": "TEST RELAY STATION",
    "sender": "TEST SENDER",
    "acceptLabel": "AFFIRM",
    "declineLabel": "NEGATIVE",
    "users": [ALPHA, BETA, GAMMA],
    "notes": {"unknown": "top-level extras are ignored"},
}
DEFAULTS_FIXTURE = {
    "users": [
        {
            "id": "solo",
            "name": "Solo Pilot",
            "intro": ["Defaults intro message."],
            "accept": ["Defaults accept message."],
            "decline": ["Defaults decline message."],
        }
    ]
}
LONG_USER = {
    "id": "long",
    "name": "Long Log",
    "intro": [
        f"Log entry {i:02d}: relay buffer line written long enough to wrap on a narrow screen."
        for i in range(1, 13)
    ],
    "accept": ["Long accept reply after twelve entries."],
    "decline": ["Long decline reply after twelve entries."],
}
LONG_FIXTURE = {"users": [LONG_USER]}
INJECTION_USER = {
    "id": "inject",
    "name": f"Name {XSS_B} {XSS_IMG}",
    "intro": [f"Intro {XSS_IMG} and {XSS_B}"],
    "accept": [f"Accept {XSS_B}"],
    "decline": [f"Decline {XSS_IMG}"],
}
INJECTION_FIXTURE = {
    "title": f"Title {XSS_B}",
    "sender": f"Sender {XSS_IMG}",
    "acceptLabel": f"Yes {XSS_B}",
    "declineLabel": f"No {XSS_IMG}",
    "users": [INJECTION_USER],
}

VALID_A = {"id": "able", "name": "Able", "intro": ["Intro a."], "accept": ["Acc a."],
           "decline": ["Dec a."]}
VALID_B = {"id": "baker", "name": "Baker", "intro": ["Intro b."], "accept": ["Acc b."],
           "decline": ["Dec b."]}

# Icons: one per visitor, a visitor without one, and one whose image is not there.
SHIELD_ICON = "icons/serpent-shield-crt.webp"
DRAGON_ICON = "icons/dragon-crt.webp"
SHIELD_USER = dict(ALPHA, id="shield", name="Shield Bearer", icon=SHIELD_ICON)
DRAGON_USER = dict(GAMMA, id="dragon", name="Dragon Holder", icon=DRAGON_ICON)
BROKEN_ICON_USER = dict(GAMMA, id="broken", name="Broken Icon", icon="icons/no-such-icon.webp")
ICON_FIXTURE = {"users": [SHIELD_USER, DRAGON_USER, GAMMA, BROKEN_ICON_USER]}
LONG_ICON_FIXTURE = {"users": [dict(LONG_USER, icon=SHIELD_ICON)]}
# The logo's top sits this far into the icon, so the icon starts that much above the line.
ICON_MARGIN = 0.125
ICON_SLOT_MAX_PX = 136

# The note behind the ? at the top right of the header.
INFO_NOTE = ("Yes I know the clans didn't use Comstar, I'm NOT making an entirely separate "
             "layout just to be a pedant. kthxbai.")

# Transcription: the English arrives as scrambled Japanese first. CIPHER_TEXT ends two clauses
# with a full stop and one with a comma, so its Japanese shows two 。 and one 、.
CIPHER_TEXT = "Hold position. Await orders, then report to the relay station at once."
TRANSCRIBER = {
    "id": "cipher",
    "name": "Cipher Clerk",
    "transcribe": True,
    "intro": [CIPHER_TEXT, "Second line of traffic\nwith a break in it."],
    "accept": ["Accept traffic, decoded."],
    "decline": ["Decline traffic."],
}
TRANSCRIBE_FIXTURE = {"users": [TRANSCRIBER, ALPHA]}
TRANSCRIBE_HOLD_MS = 600
KANJI_RE = re.compile(r"[一-鿿]")
HIRAGANA_RE = re.compile(r"[ぁ-ゟ]")
JAPANESE_RE = re.compile(r"[一-鿿ぁ-ゟ、。！？]+")

# Marks a session that uses site/content.js as shipped instead of a fixture.
SHIPPED = object()

OBSERVER_JS = """
(() => {
  const SCREENS = ["boot-screen", "select-screen", "animation-screen", "chat-screen",
    "error-screen"];
  const PROBES = ["#site-title", "#chat-user", "#choices", "#choice-accept", "#choice-decline",
    "#user-select", "#user-confirm"];
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
  };
  const displayNone = (el) => {
    for (let n = el; n instanceof Element; n = n.parentElement) {
      if (getComputedStyle(n).display === "none") return true;
    }
    return false;
  };
  const probe = (selector) => {
    const el = document.querySelector(selector);
    if (!el) return null;
    return { shown: shown(el), none: displayNone(el), text: el.textContent,
      disabled: Boolean(el.disabled) };
  };
  const screens = () => Object.fromEntries(SCREENS.map((id) => [id, probe(`#${id}`)]));
  const log = { stages: [], messages: [], probe, screens, ciphered: false };
  window.__chatTest = log;
  let lastStage = null;
  const scan = (mutations = []) => {
    const body = document.body;
    if (body) {
      // Replays every data-stage value in the batch, so a stage that is set and left within
      // one task is still recorded. It is marked collapsed: its snapshot shows a later state.
      const changes = mutations.filter((m) => m.target === body
        && m.type === "attributes" && m.attributeName === "data-stage");
      const values = changes.slice(1).map((m) => m.oldValue);
      values.push(body.getAttribute("data-stage"));
      values.forEach((value, index) => {
        if (value === lastStage) return;
        lastStage = value;
        const snap = { stage: value, t: Date.now(), collapsed: index < values.length - 1,
          screens: screens() };
        for (const selector of PROBES) snap[selector] = probe(selector);
        log.stages.push(snap);
      });
    }
    // Notes whether scrambled Japanese ever showed, for visitors who should never see it.
    if (document.querySelector("#chat-log .cipher")) log.ciphered = true;
    // Records are keyed by position so a log that is rebuilt is still followed correctly.
    const items = document.querySelectorAll("#chat-log .message");
    items.forEach((el, index) => {
      const textEl = el.querySelector(".text");
      const value = textEl ? textEl.textContent : null;
      let rec = log.messages[index];
      if (!rec) {
        rec = { from: el.getAttribute("data-from"), t0: Date.now(), values: [], times: [] };
        log.messages.push(rec);
      }
      if (rec.values.length === 0 || rec.values[rec.values.length - 1] !== value) {
        rec.values.push(value);
        rec.times.push(Date.now());
      }
    });
  };
  new MutationObserver(scan).observe(document, {
    subtree: true, childList: true, characterData: true, attributes: true,
    attributeOldValue: true,
  });
})();
"""

MESSAGES_JS = """() => Array.from(document.querySelectorAll("#chat-log .message")).map((el) => ({
  from: el.getAttribute("data-from"),
  senders: Array.from(el.querySelectorAll(".sender")).map((n) => n.textContent.trim()),
  texts: Array.from(el.querySelectorAll(".text")).map((n) => n.textContent),
  rendered: el.querySelector(".text") ? el.querySelector(".text").innerText : null,
}))"""

LAST_MESSAGE_IN_VIEW_JS = """() => {
  const items = document.querySelectorAll("#chat-log .message");
  if (!items.length) return false;
  const r = items[items.length - 1].getBoundingClientRect();
  return r.bottom > 0 && r.top < window.innerHeight && r.right > 0 && r.left < window.innerWidth;
}"""

# True once the log, or any scrolling box around it, holds more than it can show.
LOG_OVERFLOWS_JS = """() => {
  const scroller = document.scrollingElement || document.documentElement;
  for (let n = document.querySelector("#chat-log"); n instanceof Element; n = n.parentElement) {
    const scrolls = n === scroller || /(auto|scroll)/.test(getComputedStyle(n).overflowY);
    if (scrolls && n.scrollHeight > n.clientHeight + 1) return true;
  }
  return false;
}"""

FOCUS_STYLE_JS = """(selector) => {
  const el = document.querySelector(selector);
  const cs = getComputedStyle(el);
  const before = getComputedStyle(el, "::before");
  const after = getComputedStyle(el, "::after");
  const outlined = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0;
  return {
    outline: outlined
      ? `${cs.outlineStyle} ${cs.outlineWidth} ${cs.outlineColor} ${cs.outlineOffset}`
      : "none",
    boxShadow: cs.boxShadow,
    filter: cs.filter,
    transform: cs.transform,
    background: cs.backgroundColor,
    color: cs.color,
    border: `${cs.borderStyle} ${cs.borderWidth} ${cs.borderColor}`,
    decoration: cs.textDecorationLine,
    textShadow: cs.textShadow,
    before: `${before.content} ${before.color} ${before.backgroundColor}`,
    after: `${after.content} ${after.color} ${after.backgroundColor}`,
  };
}"""

THEME_JS = """() => {
  const canvas = document.createElement("canvas");
  canvas.width = 1;
  canvas.height = 1;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const rgba = (color) => {
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, 1, 1);
    return Array.from(ctx.getImageData(0, 0, 1, 1).data);
  };
  const root = getComputedStyle(document.documentElement);
  const holder = document.createElement("div");
  holder.style.color = "rgb(1, 2, 3)";
  const probe = document.createElement("span");
  holder.append(probe);
  document.body.append(holder);
  const vars = {};
  for (const name of ["--bg", "--fg", "--dim", "--accent"]) {
    probe.style.color = `var(${name})`;
    const resolved = getComputedStyle(probe).color;
    vars[name] = { raw: root.getPropertyValue(name).trim(), resolved, rgba: rgba(resolved) };
  }
  holder.remove();
  const style = (selector) => {
    const el = document.querySelector(selector);
    if (!el) return null;
    const cs = getComputedStyle(el);
    return { family: cs.fontFamily, size: parseFloat(cs.fontSize) };
  };
  const body = getComputedStyle(document.body);
  return {
    vars,
    bodyBackground: rgba(body.backgroundColor),
    bodyColor: rgba(body.color),
    fonts: Object.fromEntries(["body", "#user-select", "#user-confirm", "#choice-accept",
      "#choice-decline", ".message .text"].map((selector) => [selector, style(selector)])),
  };
}"""


ICON_JS = """() => {
  const box = (selector) => {
    const el = document.querySelector(selector);
    if (!el || el.closest("[hidden]")) return null;
    const r = el.getBoundingClientRect();
    return { x: r.x, y: r.y, width: r.width, height: r.height };
  };
  const icon = document.querySelector("#chat-icon");
  const systems = document.querySelectorAll("#chat-log .system");
  return {
    slotHidden: document.querySelector("#chat-icon-slot").hidden,
    src: icon.getAttribute("src"),
    alt: icon.getAttribute("alt"),
    loaded: icon.complete && icon.naturalWidth > 0,
    failed: icon.complete && Boolean(icon.getAttribute("src")) && icon.naturalWidth === 0,
    icon: box("#chat-icon"),
    log: box("#chat-log"),
    row: box(".chat-body"),
    channelOpen: systems.length ? (() => {
      const r = systems[0].getBoundingClientRect();
      return { y: r.y, height: r.height, text: systems[0].textContent };
    })() : null,
  };
}"""

# Every shipped icon, decoded: whether each corner is see-through and how opaque the logo gets.
ICON_PIXELS_JS = """async (paths) => {
  const results = {};
  for (const path of paths) {
    const image = new Image();
    image.src = path;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(image, 0, 0);
    const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const alpha = (x, y) => data[(y * canvas.width + x) * 4 + 3];
    const w = canvas.width - 1;
    const h = canvas.height - 1;
    let most = 0;
    for (let i = 3; i < data.length; i += 4) most = Math.max(most, data[i]);
    results[path] = { corners: [alpha(0, 0), alpha(w, 0), alpha(0, h), alpha(w, h)], most };
  }
  return results;
}"""

# The newest message while it is transcribed: its English, the hidden rest, the Japanese over
# it, and where each sits.
TRANSCRIPTION_JS = """() => {
  const messages = document.querySelectorAll("#chat-log .message");
  const body = messages.length ? messages[messages.length - 1].querySelector(".body") : null;
  if (!body) return null;
  const box = (r) => ({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
  const text = body.querySelector(".text");
  const pending = body.querySelector(".pending");
  const cipher = body.querySelector(".cipher");
  return {
    count: messages.length,
    body: box(body.getBoundingClientRect()),
    text: text.textContent,
    textRects: Array.from(text.getClientRects()).filter((r) => r.width > 0).map(box),
    pending: pending && { text: pending.textContent,
      hidden: getComputedStyle(pending).visibility === "hidden",
      ariaHidden: pending.getAttribute("aria-hidden") },
    cipher: cipher && { lang: cipher.lang, ariaHidden: cipher.getAttribute("aria-hidden"),
      lines: Array.from(cipher.children).map((line) => ({ text: line.textContent,
        ...box(line.getBoundingClientRect()) })) },
    cursor: Boolean(body.querySelector(".cursor")),
    busy: document.querySelector("#chat-log").getAttribute("aria-busy"),
  };
}"""


def content_script(content):
    return f"window.CHAT_CONTENT = {json.dumps(content)};"


def with_users(*users, **fields):
    content = {"users": [copy.deepcopy(user) for user in users]}
    content.update(fields)
    return content


def without(user, field):
    user = copy.deepcopy(user)
    del user[field]
    return user


def changed(user, **fields):
    user = copy.deepcopy(user)
    user.update(fields)
    return user


def srgb_channel(value):
    value /= 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def luminance(rgb):
    r, g, b = (srgb_channel(c) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def over(color, backdrop):
    """Composites an RGBA colour over an opaque backdrop, as the text is actually seen."""
    alpha = color[3] / 255
    return [c * alpha + b * (1 - alpha) for c, b in zip(color[:3], backdrop[:3])]


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def hue_and_saturation(rgb):
    hue, _, saturation = colorsys.rgb_to_hls(*(c / 255 for c in rgb[:3]))
    return hue * 360, saturation


def has_monospace(family):
    return any(part.strip() == "monospace" for part in family.split(","))


def indent_of(line):
    return len(line) - len(line.lstrip(" "))


def is_comment(line):
    return line.strip().startswith("#")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def tracked_files():
    if shutil.which("git") is None:
        return None
    result = git("ls-files")
    return result.stdout.splitlines() if result.returncode == 0 else None


class TagCollector(HTMLParser):
    """Records every start tag with its attributes and whether it sits inside <body>."""

    def __init__(self):
        super().__init__()
        self.tags = []
        self.in_body = False

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
        self.tags.append((tag, dict(attrs), self.in_body))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "body":
            self.in_body = False


def parse_index():
    collector = TagCollector()
    collector.feed((SITE / "index.html").read_text(encoding="utf-8"))
    return collector.tags


def index_date():
    """The date written into index.html's header, which the page shows as it is."""
    text = (SITE / "index.html").read_text(encoding="utf-8")
    match = re.search(r'<span id="hpg-date">([^<]*)</span>', text)
    return match.group(1) if match else None


def strip_dot(path):
    return path[2:] if path.startswith("./") else path


class SiteFileTests(unittest.TestCase):
    """R1 and R2: the site/ layout and how index.html loads its files."""

    def test_site_holds_exactly_its_files(self):
        self.assertTrue(SITE.is_dir(), "site/ is missing")
        entries = {p.name for p in SITE.iterdir() if p.name != ".DS_Store"}
        self.assertEqual(entries, SITE_FILES | {"icons"})
        for name in SITE_FILES:
            self.assertTrue((SITE / name).is_file(), f"site/{name} is not a file")
        icons = SITE / "icons"
        self.assertTrue(icons.is_dir(), "site/icons is not a folder")
        entries = {p.name for p in icons.iterdir() if p.name != ".DS_Store"}
        self.assertEqual(entries, ICONS, "site/icons/ may hold only .webp icons")
        self.assertLessEqual(SHIPPED_ICONS, ICONS, "a shipped icon is missing")
        for name in ICONS:
            self.assertTrue((icons / name).is_file(), f"site/icons/{name} is not a file")

    def test_icons_are_transparent_webp_of_a_sensible_size(self):
        # An extended WebP header (VP8X) gives the canvas size and says whether there is alpha.
        for name in sorted(ICONS):
            with self.subTest(name):
                data = (SITE / "icons" / name).read_bytes()
                self.assertEqual((data[:4], data[8:12], data[12:16]), (b"RIFF", b"WEBP", b"VP8X"),
                                 "not an extended WebP")
                self.assertTrue(data[20] & 0x10, "no alpha channel, so no transparent background")
                width = 1 + int.from_bytes(data[24:27], "little")
                height = 1 + int.from_bytes(data[27:30], "little")
                if name in SHIPPED_ICONS:
                    self.assertEqual(width, height, "the shipped icons are square to line up")
                # The slot is at most 136 px wide; much bigger only costs visitors download time.
                self.assertTrue(136 <= max(width, height) <= 640, f"{width}x{height} px")
                self.assertLessEqual(len(data), 100_000, "icon file is over 100 KB")

    def test_no_build_tooling_or_other_fonts_and_images(self):
        self.assertTrue(SITE.is_dir(), "site/ is missing")
        self.assertFalse((ROOT / "package.json").exists(), "package.json must not exist")
        self.assertFalse((ROOT / "node_modules").exists(), "node_modules must not exist")
        paths = set(tracked_files() or [])
        paths.update(f"site/{p.relative_to(SITE).as_posix()}" for p in SITE.rglob("*"))
        for path in sorted(paths):
            parts = path.split("/")
            name = parts[-1].lower()
            self.assertFalse(TOOLING_NAMES & set(parts), f"build tooling file: {path}")
            if path in SITE_ASSETS:
                continue
            if path.startswith(ART_PREFIX):
                self.assertNotIn(Path(name).suffix, FONT_SUFFIXES, f"font file: {path}")
                continue
            self.assertNotIn(Path(name).suffix, FONT_SUFFIXES, f"font file: {path}")
            self.assertNotIn(Path(name).suffix, IMAGE_SUFFIXES, f"image file: {path}")

    def test_index_loads_stylesheet_then_content_then_chat(self):
        tags = parse_index()
        stylesheets = [
            (i, attrs) for i, (tag, attrs, _) in enumerate(tags)
            if tag == "link" and "stylesheet" in (attrs.get("rel") or "").lower().split()
        ]
        self.assertEqual([strip_dot(attrs.get("href") or "") for _, attrs in stylesheets],
                         ["style.css"])
        scripts = [
            (i, attrs, in_body) for i, (tag, attrs, in_body) in enumerate(tags)
            if tag == "script" and attrs.get("src") is not None
        ]
        self.assertEqual([strip_dot(attrs["src"]) for _, attrs, _ in scripts],
                         ["content.js", "chat.js"])
        self.assertLess(stylesheets[0][0], scripts[0][0], "style.css must load before scripts")
        for _, attrs, _ in scripts:
            script_type = (attrs.get("type") or "text/javascript").strip().lower()
            self.assertIn(script_type, {"text/javascript", "application/javascript"},
                          "scripts must be classic, not modules")
            self.assertNotIn("async", attrs, "async would break the load order")
        deferred = ["defer" in attrs for _, attrs, _ in scripts]
        if all(deferred):
            return
        # A deferred content.js would run after a classic chat.js; a deferred chat.js alone is
        # fine once both close <body>.
        self.assertFalse(deferred[0], "content.js may use defer only if chat.js does too")
        self.assertTrue(all(in_body for _, _, in_body in scripts), "scripts must be in <body>")
        later = [tag for tag, _, in_body in tags[scripts[0][0]:] if in_body and tag != "script"]
        self.assertEqual(later, [], "without defer the scripts must close <body>")

    def test_favicon_is_a_data_uri(self):
        icons = [
            attrs for tag, attrs, _ in parse_index()
            if tag == "link" and "icon" in (attrs.get("rel") or "").lower().split()
        ]
        self.assertTrue(icons, "index.html needs <link rel=\"icon\">")
        for attrs in icons:
            self.assertTrue((attrs.get("href") or "").startswith("data:"), attrs)

    def test_references_between_files_are_relative(self):
        for tag, attrs, _ in parse_index():
            keys = ["src"] + (["href"] if tag == "link" else [])
            for key in keys:
                value = (attrs.get(key) or "").strip()
                if not value or value.startswith(("data:", "#")):
                    continue
                self.assertFalse(value.startswith("/"), f"<{tag} {key}={value!r}> is absolute")
                self.assertIsNone(re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", value),
                                  f"<{tag} {key}={value!r}> names a scheme")
        css = (SITE / "style.css").read_text(encoding="utf-8")
        references = re.findall(r"url\(\s*['\"]?([^'\")\s]*)", css)
        references += re.findall(r"@import\s+['\"]([^'\"]+)", css)
        for value in references:
            if value.startswith(("data:", "#")):
                continue
            self.assertFalse(value.startswith("/"), f"style.css reference {value!r} is absolute")
            self.assertIsNone(re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", value),
                              f"style.css reference {value!r} names a scheme")


class ContentFileTests(unittest.TestCase):
    """R21: site/content.js opens with a comment documenting the schema."""

    def test_schema_comment_comes_first(self):
        text = (SITE / "content.js").read_text(encoding="utf-8")
        match = re.search(r"window\.CHAT_CONTENT\s*=", text)
        self.assertIsNotNone(match, "content.js must assign window.CHAT_CONTENT")
        header = text[: match.start()]
        self.assertTrue(header.lstrip().startswith(("//", "/*")),
                        "content.js must open with a comment")
        for field in ("title", "sender", "acceptLabel", "declineLabel", "bootLines", "users", "id",
                      "name", "intro", "accept", "decline", "animation", "icon", "transcribe"):
            self.assertRegex(header, rf"\b{field}\b", f"schema comment does not mention {field}")
        for default in (DEFAULT_TITLE, DEFAULT_SENDER, DEFAULT_ACCEPT, DEFAULT_DECLINE, "uplink"):
            self.assertIn(default, header, f"schema comment does not give default {default!r}")
        # The owner picks icons from the comment, so it must name every one that ships.
        for name in SHIPPED_ICONS:
            self.assertIn(f"icons/{name}", header, f"schema comment does not list {name}")


class WorkflowTests(unittest.TestCase):
    """R22: .github/workflows/pages.yml, checked as text."""

    BUILD_USES = [
        "        uses: actions/checkout@v4",
        "        uses: actions/configure-pages@v5",
        "        uses: actions/upload-pages-artifact@v5",
    ]
    DEPLOY_USES = "        uses: actions/deploy-pages@v5"

    def lines(self):
        self.assertTrue(WORKFLOW.is_file(), ".github/workflows/pages.yml is missing")
        return [line.rstrip() for line in WORKFLOW.read_text(encoding="utf-8").splitlines()]

    def block(self, lines, header):
        """Returns the lines nested under the exact line header.

        Comments do not end the block, because YAML lets them sit at any indentation.
        """
        self.assertIn(header, lines)
        start = lines.index(header)
        nested = []
        for line in lines[start + 1:]:
            if line.strip() and not is_comment(line) and indent_of(line) <= indent_of(header):
                break
            nested.append(line)
        return nested

    @staticmethod
    def code(lines):
        return [line for line in lines if line.strip() and not is_comment(line)]

    def comment_above(self, lines, header):
        """Returns the run of comment lines directly above header."""
        index = lines.index(header) - 1
        comments = []
        while index >= 0 and is_comment(lines[index]):
            comments.insert(0, lines[index])
            index -= 1
        return comments

    def test_no_tabs_and_two_space_indentation(self):
        lines = self.lines()
        self.assertNotIn("\t", WORKFLOW.read_text(encoding="utf-8"))
        for line in lines:
            if line.strip():
                self.assertEqual(indent_of(line) % 2, 0, f"odd indentation: {line!r}")

    def test_header_comment_comes_before_any_key(self):
        lines = self.lines()
        self.assertTrue(lines and is_comment(lines[0]), "the file must start with a comment")
        header = []
        for line in lines:
            if line.strip() and not is_comment(line):
                break
            header.append(line)
        text = "\n".join(header)
        self.assertIn("Settings > Pages", text)
        self.assertIn("GitHub Actions", text)

    def test_top_level_keys_in_order(self):
        lines = self.lines()
        top = [line for line in lines if line.strip() and not line[0].isspace()
               and not is_comment(line)]
        keys = [line.split(":", 1)[0] for line in top]
        self.assertEqual(keys, ["name", "on", "permissions", "concurrency", "jobs"])
        self.assertTrue(top[0].split(":", 1)[1].strip(), "name: needs a value")
        for key in ("on", "permissions", "concurrency", "jobs"):
            self.assertIn(f"{key}:", lines)

    def test_triggers(self):
        lines = self.lines()
        on_block = self.block(lines, "on:")
        self.assertEqual(self.code(on_block), [
            "  push:",
            "    branches: [main]",
            "    paths:",
            '      - "site/**"',
            '      - ".github/workflows/pages.yml"',
            "  workflow_dispatch:",
        ])
        self.assertTrue(self.comment_above(lines, "  workflow_dispatch:"),
                        "workflow_dispatch needs a comment above it")

    def test_permissions(self):
        lines = self.lines()
        self.assertEqual(sorted(self.code(self.block(lines, "permissions:"))),
                         sorted(["  contents: read", "  pages: write", "  id-token: write"]))

    def test_concurrency(self):
        lines = self.lines()
        self.assertEqual(sorted(self.code(self.block(lines, "concurrency:"))),
                         sorted(['  group: "pages"', "  cancel-in-progress: false"]))
        self.assertTrue(self.comment_above(lines, "concurrency:"),
                        "concurrency needs a comment above it")

    def test_build_job_steps(self):
        lines = self.lines()
        self.assertIn("  build:", lines)
        self.assertIn("  deploy:", lines)
        self.assertLess(lines.index("  build:"), lines.index("  deploy:"))
        build = self.code(self.block(lines, "  build:"))
        self.assertIn("    runs-on: ubuntu-latest", build)
        self.assertIn("    steps:", build)
        items = [i for i, line in enumerate(build) if line.lstrip().startswith("- ")]
        self.assertEqual(len(items), 3, "build needs exactly three steps")
        for i in items:
            self.assertTrue(build[i].startswith("      - name: ") and build[i][14:].strip(),
                            f"each step must be a '- name:' item: {build[i]!r}")
        steps = [build[start:end] for start, end in zip(items, items[1:] + [len(build)])]
        for step, uses in zip(steps, self.BUILD_USES):
            self.assertEqual([line for line in step if "uses:" in line], [uses])
        upload = steps[2]
        self.assertIn("        with:", upload)
        self.assertIn("          path: site", upload)
        self.assertLess(upload.index("        with:"), upload.index("          path: site"))

    def test_deploy_job(self):
        lines = self.lines()
        deploy = self.code(self.block(lines, "  deploy:"))
        for line in (
            "    needs: build",
            "    environment:",
            "      name: github-pages",
            "      url: ${{ steps.deployment.outputs.page_url }}",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "        id: deployment",
            self.DEPLOY_USES,
        ):
            self.assertIn(line, deploy)
        environment = deploy.index("    environment:")
        self.assertEqual(deploy[environment + 1:environment + 3], [
            "      name: github-pages",
            "      url: ${{ steps.deployment.outputs.page_url }}",
        ])
        self.assertLess(deploy.index("    needs: build"), environment)
        self.assertLess(environment, deploy.index("    runs-on: ubuntu-latest"))
        self.assertLess(deploy.index("    runs-on: ubuntu-latest"), deploy.index("    steps:"))
        items = [i for i, line in enumerate(deploy) if line.lstrip().startswith("- ")]
        self.assertEqual(len(items), 1, "deploy needs exactly one step")
        self.assertTrue(deploy[items[0]].startswith("      - name: "))
        self.assertGreater(deploy.index("        id: deployment"), items[0])
        self.assertGreater(deploy.index(self.DEPLOY_USES), items[0])

    def test_comment_explains_separate_deploy_job(self):
        lines = self.lines()
        comments = "\n".join(self.comment_above(lines, "  deploy:"))
        self.assertIn("actions/deploy-pages#451", comments)
        self.assertIn("Re-run failed jobs", comments)

    def test_no_run_step_and_only_four_actions(self):
        lines = self.lines()
        code = self.code(lines)
        self.assertEqual([line for line in code if re.match(r"\s*(-\s+)?run\s*:", line)], [])
        uses = [line.strip() for line in code if re.match(r"\s*(-\s+)?uses\s*:", line)]
        self.assertEqual(uses, [line.strip() for line in self.BUILD_USES + [self.DEPLOY_USES]])


class ReadmeTests(unittest.TestCase):
    """R24: the owner-facing README."""

    REQUIRED = [
        "site/content.js",
        "site/chat.js",
        "python3 -m http.server --directory site",
        "-m unittest discover -s tests -t .",
        "pip install playwright",
        "playwright install chromium",
        "Settings > Pages",
        "GitHub Actions",
        "https://jseara.github.io/battletech-website/",
    ]

    def text(self):
        self.assertTrue(README.is_file(), "README.md is missing")
        return README.read_text(encoding="utf-8")

    def test_keeps_heading_and_replaces_stub(self):
        text = self.text()
        self.assertEqual(text.splitlines()[0], "# BattleTech Chat")
        self.assertGreater(len(text.splitlines()), 3, "README.md still looks like the stub")

    def test_required_strings(self):
        text = self.text()
        for needle in self.REQUIRED:
            self.assertIn(needle, text)
        self.assertIn("public", text.lower())

    def test_relative_links_resolve(self):
        # Code is not Markdown, so something like registry[name](ctx) in an example is no link.
        text = re.sub(r"^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[ \t]*$", "", self.text(),
                      flags=re.MULTILINE | re.DOTALL)
        text = re.sub(r"(`+)[^\n]*?\1", "", text)
        targets = re.findall(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)", text)
        targets += re.findall(r"^\s*\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)", text, re.MULTILINE)
        for target in targets:
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path = urllib.parse.unquote(target.split("#", 1)[0])
            self.assertTrue((ROOT / path).exists(), f"README link {target!r} does not resolve")

    def test_no_local_paths(self):
        text = self.text()
        self.assertNotIn("/Users/", text)
        self.assertNotIn("miniforge", text)


class GitFreezeTests(unittest.TestCase):
    """R23: only the listed files differ from the base commit."""

    def require(self):
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        inside = git("rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            self.skipTest("not a git checkout")
        if git("cat-file", "-e", f"{BASE_COMMIT}^{{commit}}").returncode != 0:
            self.skipTest("base commit is not available")

    def test_only_allowed_files_changed(self):
        self.require()
        # Without --no-renames a renamed base file would be listed only under its new name.
        result = git("diff", "--name-only", "--no-renames", BASE_COMMIT)
        self.assertEqual(result.returncode, 0, result.stderr)
        changes = {path for path in result.stdout.splitlines() if not path.startswith(ART_PREFIX)}
        self.assertEqual(changes - ALLOWED_CHANGES, set())


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class BrowserTestCase(unittest.TestCase):
    """Serves a copy of site/ at / and at /battletech-website/ and drives it in Chromium."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = cls.server = cls.playwright = cls.browser = None
        try:
            cls.tmp = Path(tempfile.mkdtemp(prefix="battletech-website-"))
            served = cls.tmp / "battletech-website"
            served.mkdir()
            for name in sorted(SITE_FILES):
                shutil.copyfile(SITE / name, served / name)
                shutil.copyfile(SITE / name, cls.tmp / name)
            for folder in (served, cls.tmp):
                (folder / "icons").mkdir()
                for name in sorted(ICONS):
                    shutil.copyfile(SITE / "icons" / name, folder / "icons" / name)
            handler = functools.partial(QuietHandler, directory=str(cls.tmp))
            cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=cls.server.serve_forever, daemon=True).start()
            cls.origin = f"http://127.0.0.1:{cls.server.server_address[1]}"
            cls.playwright = sync_playwright().start()
            cls.browser = cls.playwright.chromium.launch(channel=BROWSER_CHANNEL, headless=True)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        if cls.browser is not None:
            cls.browser.close()
        if cls.playwright is not None:
            cls.playwright.stop()
        if cls.server is not None:
            cls.server.shutdown()
            cls.server.server_close()
        if cls.tmp is not None:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def open(self, content=FIXTURE, *, url=None, width=1280, height=800, reduced=False,
             touch=False, wait="select", missing=(), html=None):
        """Opens the page with the fake clock paused and collectors attached.

        content is a dict written as window.CHAT_CONTENT, a raw script string, None for a 404,
        or SHIPPED to keep site/content.js. missing lists URL globs answered with a 404.
        html, if given, is served as the page in place of index.html.
        wait="select" runs the fake clock through the boot screen.
        """
        context = self.browser.new_context(
            viewport={"width": width, "height": height},
            reduced_motion="reduce" if reduced else "no-preference",
            has_touch=touch,
        )
        self.addCleanup(self.close_quietly, context)
        page = context.new_page()
        session = types.SimpleNamespace(page=page, context=context, errors=[],
                                        console_errors=[], requests=[], scripted=[], dialogs=[])

        def on_request(request):
            session.requests.append(request.url)
            # R3 forbids fetch and XMLHttpRequest even for files inside the site.
            if request.resource_type in {"fetch", "xhr", "eventsource"}:
                session.scripted.append(request.url)

        page.on("pageerror", lambda error: session.errors.append(str(error)))
        page.on("console", lambda message: session.console_errors.append(message.text)
                if message.type == "error" else None)
        page.on("request", on_request)
        page.on("websocket", lambda socket: session.requests.append(socket.url))
        page.on("dialog", lambda dialog: (session.dialogs.append(dialog.message),
                                          dialog.dismiss()))
        if content is None:
            page.route("**/content.js", lambda route: route.fulfill(status=404, body="missing"))
        elif content is not SHIPPED:
            body = content if isinstance(content, str) else content_script(content)
            page.route("**/content.js", lambda route: route.fulfill(
                status=200, content_type="text/javascript", body=body))
        for pattern in missing:
            page.route(pattern, lambda route: route.fulfill(status=404, body="missing"))
        if html is not None:
            page.route(url or f"{self.origin}/battletech-website/", lambda route: route.fulfill(
                status=200, content_type="text/html", body=html))
        page.add_init_script(OBSERVER_JS)
        page.clock.install(time=CLOCK_START)
        page.clock.pause_at(CLOCK_START + datetime.timedelta(seconds=10))
        page.goto(url or f"{self.origin}/battletech-website/")
        page.clock.run_for(50)
        if wait == "select":
            self.wait_stage(page, "any")
            self.run_until(page, "select")
        elif wait:
            self.wait_stage(page, wait)
        return session

    @staticmethod
    def close_quietly(context):
        try:
            context.close()
        except Exception:
            pass

    def wait_stage(self, page, stage):
        selector = "body[data-stage]" if stage == "any" else f"body[data-stage='{stage}']"
        page.wait_for_selector(selector, state="attached", timeout=STAGE_TIMEOUT_MS)

    def stage(self, page):
        return page.evaluate("document.body.getAttribute('data-stage')")

    def now(self, page):
        return page.evaluate("Date.now()")

    def run_until(self, page, stage, limit_ms=120_000, step_ms=250):
        """Advances the fake clock until body[data-stage] equals stage."""
        waited = 0
        while self.stage(page) != stage:
            if self.stage(page) == "error":
                self.fail(f"error screen while waiting for {stage!r}: "
                          f"{self.text_of(page, '#error-screen')!r}")
            if waited >= limit_ms:
                self.fail(f"stage {stage!r} not reached after {limit_ms} ms of fake time; "
                          f"stage is {self.stage(page)!r}")
            page.clock.run_for(step_ms)
            waited += step_ms

    def eventually(self, page, script, timeout_s=3.0):
        """Polls a predicate in real time, for things the fake clock does not drive."""
        deadline = time.monotonic() + timeout_s
        while not page.evaluate(script):
            if time.monotonic() > deadline:
                return False
            time.sleep(0.05)
        return True

    def screens(self, page):
        return page.evaluate("window.__chatTest.screens()")

    def probe(self, page, selector):
        return page.evaluate("(selector) => window.__chatTest.probe(selector)", selector)

    def text_of(self, page, selector):
        return page.eval_on_selector(selector, "(el) => el.textContent")

    def messages(self, page):
        return page.evaluate(MESSAGES_JS)

    def assert_only_screen(self, page, screen):
        for name, info in self.screens(page).items():
            self.assertIsNotNone(info, f"#{name} is missing")
            if name == screen:
                self.assertTrue(info["shown"], f"#{name} should be visible")
            else:
                self.assertTrue(info["none"], f"#{name} should be hidden with display: none")

    def assert_clean(self, session):
        self.assertEqual(session.errors, [], "uncaught page errors")
        self.assertEqual(session.console_errors, [], "console.error output")

    def begin(self, session, user_id, skip=False):
        """Picks a user and clicks confirm; returns the fake time of the click."""
        page = session.page
        page.select_option("#user-select", user_id)
        clicked = self.now(page)
        page.click("#user-confirm")
        if skip:
            page.clock.run_for(50)
            page.keyboard.press("x")
        return clicked

    def choose(self, session, branch):
        """Waits for the choice stage, clicks a choice and runs to done; returns the click time."""
        page = session.page
        self.run_until(page, "choice")
        clicked = self.now(page)
        page.click(f"#choice-{branch}")
        self.run_until(page, "done")
        return clicked

    def check_stages(self, page, reduced):
        """Checks the recorded stage sequence and screens; returns snapshots by stage."""
        snaps = [snap for snap in page.evaluate("window.__chatTest.stages")]
        while snaps and snaps[0]["stage"] is None:
            snaps.pop(0)
        order = [snap["stage"] for snap in snaps]
        if reduced:
            self.assertIn(order, (STAGES, [s for s in STAGES if s != "animation"]),
                          "stages must move forward through every stage")
        else:
            self.assertEqual(order, STAGES, "stages must move forward through every stage")
        for snap in snaps:
            # The first snapshot is taken while the page is still parsing.
            if snap["stage"] == "boot" or snap["collapsed"]:
                continue
            screen = SCREEN_FOR_STAGE[snap["stage"]]
            for name, info in snap["screens"].items():
                self.assertIsNotNone(info, f"#{name} is missing")
                if name == screen:
                    self.assertTrue(info["shown"], f"#{name} hidden during {snap['stage']}")
                else:
                    self.assertTrue(info["none"],
                                    f"#{name} not display: none during {snap['stage']}")
        return {snap["stage"]: snap for snap in snaps}

    def check_remote(self, record, text, reduced, what):
        """Checks one owner message's reveal; returns its start and completion times."""
        self.assertEqual(record["from"], "remote", what)
        values, times = record["values"], record["times"]
        for value in values:
            if value is not None:
                self.assertTrue(text.startswith(value),
                                f"{what}: {value!r} is not a prefix of {text!r}")
        self.assertIn(text, values, f"{what} never showed its full text")
        done = times[values.index(text)]
        first = next(i for i, value in enumerate(values) if value)
        if reduced:
            self.assertEqual(values[0], text, f"{what} was not complete when inserted")
            return times[0], done
        if len(text) >= 10:
            self.assertTrue(any(value and len(value) < len(text) for value in values),
                            f"{what} was not revealed progressively")
        budget = (len(text) - len(values[first])) * 1000 / MIN_CHARS_PER_SECOND + RATE_SLACK_MS
        self.assertLessEqual(done - times[first], budget, f"{what} revealed slower than 30/s")
        return times[first], done

    def check_conversation(self, session, user, branch, *, sender, label, confirmed, clicked,
                           reduced=False, animation=True):
        """Checks stages, pacing and the final log after a flow has reached done."""
        page = session.page
        snaps = self.check_stages(page, reduced)
        at = {stage: snap["t"] for stage, snap in snaps.items()}
        if reduced:
            self.assertLessEqual(at["intro"] - confirmed, 1000, "reduced-motion animation")
        elif animation:
            self.assertGreaterEqual(at["intro"] - confirmed, 2000, "animation too short")
            self.assertLessEqual(at["intro"] - confirmed, 8000, "animation too long")
        # A collapsed stage, for example intro when intro is empty, ended in the task that set it.
        if "animation" in snaps and not snaps["animation"]["collapsed"]:
            self.assertIn(user["name"], snaps["animation"]["screens"]["animation-screen"]["text"])
            self.assertTrue(snaps["animation"]["#choices"]["none"])
        intro = snaps["intro"]
        self.assertTrue(intro["#chat-user"]["shown"], "#chat-user hidden at intro")
        self.assertIn(user["name"], intro["#chat-user"]["text"])
        self.assertTrue(intro["#site-title"]["shown"], "#site-title hidden at intro")
        if not intro["collapsed"]:
            self.assertTrue(intro["#choices"]["none"], "#choices shown before the choice stage")
        for selector in ("#choice-accept", "#choice-decline"):
            self.assertTrue(snaps["choice"][selector]["shown"], f"{selector} hidden at choice")
            self.assertFalse(snaps["choice"][selector]["disabled"], f"{selector} disabled")
            for stage in ("response", "done"):
                state = snaps[stage][selector]
                self.assertTrue(state is None or state["disabled"] or not state["shown"],
                                f"{selector} still usable during {stage}")

        records = page.evaluate("window.__chatTest.messages")
        count = len(user["intro"]) + 1 + len(user[branch])
        self.assertEqual(len(records), count, "unexpected messages appeared in the log")
        previous = at["intro"]
        for i, text in enumerate(user["intro"]):
            start, done = self.check_remote(records[i], text, reduced, f"intro message {i}")
            self.assertGreaterEqual(start, previous, f"intro message {i} overlapped")
            self.assertLessEqual(start - previous, 2000, f"intro message {i} started late")
            previous = done
        self.assertGreaterEqual(at["choice"], previous)
        self.assertLessEqual(at["choice"] - previous, 2000, "choice stage came late")

        echo = records[len(user["intro"])]
        self.assertEqual(echo["from"], "user")
        shown = [(value, t) for value, t in zip(echo["values"], echo["times"]) if value]
        self.assertTrue(shown, "the echo never showed text")
        self.assertEqual({value for value, _ in shown}, {label}, "the echo must appear whole")
        self.assertGreaterEqual(shown[0][1], clicked)
        self.assertLessEqual(shown[0][1] - clicked, 500, "the echo came late")
        previous = shown[0][1]
        for i, text in enumerate(user[branch]):
            record = records[len(user["intro"]) + 1 + i]
            start, done = self.check_remote(record, text, reduced, f"{branch} message {i}")
            self.assertGreaterEqual(start, previous, f"{branch} message {i} overlapped")
            self.assertLessEqual(start - previous, 2000, f"{branch} message {i} started late")
            previous = done
        self.assertGreaterEqual(at["done"], previous)
        self.assertLessEqual(at["done"] - previous, 2000, "done stage came late")

        expected = [{"from": "remote", "senders": [sender], "texts": [text]}
                    for text in user["intro"]]
        expected.append({"from": "user", "senders": [user["name"]], "texts": [label]})
        expected += [{"from": "remote", "senders": [sender], "texts": [text]}
                     for text in user[branch]]
        final = self.messages(page)
        self.assertEqual([{k: m[k] for k in ("from", "senders", "texts")} for m in final],
                         expected)
        for message in final:
            if "\n" in message["texts"][0]:
                self.assertIn("\n", message["rendered"], "newlines must render as line breaks")
        self.assert_only_screen(page, "chat-screen")
        self.assertTrue(self.probe(page, "#site-title")["shown"])


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class ValidationTests(BrowserTestCase):
    """R5 and R15: invalid or missing content shows the error screen without exceptions."""

    def invalid_cases(self):
        dup = changed(VALID_A, id="dup-id-7")
        markup_id = 'dup <b data-xss="b">x</b>'
        return [
            ("title empty", with_users(VALID_A, title=""), ["title"]),
            ("title number", with_users(VALID_A, title=5), ["title"]),
            ("sender empty", with_users(VALID_A, sender=""), ["sender"]),
            ("sender number", with_users(VALID_A, sender=3), ["sender"]),
            ("acceptLabel number", with_users(VALID_A, acceptLabel=7), ["acceptLabel"]),
            ("acceptLabel empty", with_users(VALID_A, acceptLabel=""), ["acceptLabel"]),
            ("declineLabel empty", with_users(VALID_A, declineLabel=""), ["declineLabel"]),
            ("declineLabel list", with_users(VALID_A, declineLabel=["NO"]), ["declineLabel"]),
            ("users missing", {"title": "T"}, ["users"]),
            ("users not array", {"users": {"0": VALID_A}}, ["users"]),
            ("users empty", {"users": []}, ["users"]),
            ("user string", {"users": [VALID_A, "Baker"]}, ["users[1]"]),
            ("user null", {"users": [VALID_A, None]}, ["users[1]"]),
            ("id missing", with_users(VALID_A, without(VALID_B, "id")), ["users[1].id"]),
            ("id empty", with_users(changed(VALID_A, id=""), VALID_B), ["users[0].id"]),
            ("id number", with_users(VALID_A, changed(VALID_B, id=2)), ["users[1].id"]),
            ("name missing", with_users(without(VALID_A, "name"), VALID_B), ["users[0].name"]),
            ("name empty", with_users(VALID_A, changed(VALID_B, name="")), ["users[1].name"]),
            ("intro string", with_users(VALID_A, changed(VALID_B, intro="Hi.")),
             ["users[1].intro"]),
            ("intro empty entry", with_users(changed(VALID_A, intro=["ok", ""]), VALID_B),
             ["users[0].intro"]),
            ("intro missing", with_users(VALID_A, without(VALID_B, "intro")),
             ["users[1].intro"]),
            ("accept missing", with_users(VALID_A, without(VALID_B, "accept")),
             ["users[1].accept"]),
            ("accept number entry", with_users(changed(VALID_A, accept=["ok", 3]), VALID_B),
             ["users[0].accept"]),
            ("decline null entry", with_users(VALID_A, changed(VALID_B, decline=[None])),
             ["users[1].decline"]),
            ("decline null", with_users(changed(VALID_A, decline=None), VALID_B),
             ["users[0].decline"]),
            ("duplicate id", with_users(dup, VALID_B, changed(GAMMA, id="dup-id-7")),
             ["users[2].id", "dup-id-7"]),
            ("duplicate markup id", with_users(changed(VALID_A, id=markup_id), VALID_B,
                                               changed(VALID_B, id=markup_id)),
             ["users[2].id", markup_id]),
            ("bootLines string", with_users(VALID_A, bootLines="We own you."), ["bootLines"]),
            ("bootLines empty entry", with_users(VALID_A, bootLines=["We own you.", ""]),
             ["bootLines"]),
            ("bootLines number entry", with_users(VALID_A, bootLines=[7]), ["bootLines"]),
            ("unknown animation", with_users(VALID_A, changed(VALID_B, animation="no-such")),
             ["users[1].animation"]),
            ("empty animation", with_users(changed(VALID_A, animation=""), VALID_B),
             ["users[0].animation"]),
            ("icon empty", with_users(VALID_A, changed(VALID_B, icon="")), ["users[1].icon"]),
            ("icon number", with_users(changed(VALID_A, icon=3), VALID_B), ["users[0].icon"]),
            ("icon list", with_users(VALID_A, changed(VALID_B, icon=["icons/dragon-crt.webp"])),
             ["users[1].icon"]),
            ("icon absolute path", with_users(changed(VALID_A, icon="/icons/dragon-crt.webp")),
             ["users[0].icon"]),
            ("icon backslash path", with_users(changed(VALID_A, icon="\\icons\\dragon.webp")),
             ["users[0].icon"]),
            ("icon web address", with_users(VALID_A, changed(
                VALID_B, icon="https://example.com/dragon.webp")), ["users[1].icon"]),
            ("icon protocol-relative", with_users(changed(
                VALID_A, icon="//example.com/dragon.webp")), ["users[0].icon"]),
            ("icon data URI", with_users(changed(VALID_A, icon="data:image/webp;base64,AAAA")),
             ["users[0].icon"]),
            ("icon script", with_users(changed(VALID_A, icon="javascript:alert(1)")),
             ["users[0].icon"]),
            ("transcribe string", with_users(VALID_A, changed(VALID_B, transcribe="yes")),
             ["users[1].transcribe"]),
            ("transcribe number", with_users(changed(VALID_A, transcribe=1), VALID_B),
             ["users[0].transcribe"]),
            ("transcribe null", with_users(changed(VALID_A, transcribe=None)),
             ["users[0].transcribe"]),
            ("missing content.js", None, ["CHAT_CONTENT"]),
            ("content.js sets nothing", "// nothing here\n", ["CHAT_CONTENT"]),
            ("CHAT_CONTENT number", "window.CHAT_CONTENT = 42;", ["CHAT_CONTENT"]),
            ("CHAT_CONTENT string", 'window.CHAT_CONTENT = "users";', ["CHAT_CONTENT"]),
            ("CHAT_CONTENT null", "window.CHAT_CONTENT = null;", ["CHAT_CONTENT"]),
        ]

    def test_invalid_content_shows_error_screen(self):
        for label, content, needles in self.invalid_cases():
            with self.subTest(label):
                session = self.open(content, wait="any")
                page = session.page
                self.assertEqual(self.stage(page), "error")
                self.assertTrue(page.is_visible("#error-screen"), "#error-screen hidden")
                self.assertFalse(page.is_visible("#select-screen"), "#select-screen visible")
                self.assertFalse(page.is_visible("#user-select"), "#user-select visible")
                self.assert_only_screen(page, "error-screen")
                text = self.text_of(page, "#error-screen")
                for needle in needles:
                    self.assertIn(needle, text)
                self.assertEqual(page.locator("[data-xss]").count(), 0)
                self.assertEqual(session.errors, [], "uncaught page errors")
                session.context.close()

    def test_valid_fixture_hides_error_screen(self):
        session = self.open(FIXTURE)
        self.assert_only_screen(session.page, "select-screen")
        self.assert_clean(session)

    def test_valid_icon_and_transcribe_values_are_accepted(self):
        content = with_users(changed(VALID_A, icon="icons/dragon-crt.webp", transcribe=True),
                             changed(VALID_B, icon="./icons/fist-sword-crt.webp",
                                     transcribe=False))
        session = self.open(content)
        self.assert_only_screen(session.page, "select-screen")
        self.assert_clean(session)

@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class BootTests(BrowserTestCase):
    """The ComStar boot screen: logo, boot line under it, phases, skipping."""

    def open_boot(self, lines=None, **options):
        """Opens the page on the boot screen and waits, in real time, for the boot to start."""
        content = copy.deepcopy(FIXTURE)
        if lines is not None:
            content["bootLines"] = lines
        session = self.open(content, wait="any", **options)
        page = session.page
        self.assertEqual(self.stage(page), "boot")
        self.assertTrue(self.eventually(page, "document.body.dataset.boot !== undefined"),
                        "the boot never started")
        return session

    def phase(self, page):
        return page.evaluate("document.body.dataset.boot ?? null")

    def run_boot(self, page, step_ms=50):
        """Runs the fake clock to the select screen; returns how long each phase lasted."""
        durations, current, since = {}, self.phase(page), self.now(page)
        while self.stage(page) == "boot":
            page.clock.run_for(step_ms)
            phase = self.phase(page)
            if phase != current:
                durations[current] = self.now(page) - since
                current, since = phase, self.now(page)
            self.assertLess(sum(durations.values()), 20_000, "the boot never ended")
        return durations

    def to_hold(self, page):
        page.clock.run_for(BOOT_IN_MS + 20)
        self.assertEqual(self.phase(page), "hold")

    def test_boot_screen_comes_first(self):
        session = self.open_boot(["We own you."])
        page = session.page
        self.assert_only_screen(page, "boot-screen")
        self.assertEqual(page.get_attribute("#boot-logo", "src"), LOGO)
        self.assertEqual(page.get_attribute("#boot-logo", "alt"), "ComStar")
        self.assertTrue(page.evaluate("[...document.querySelectorAll('.hud')]"
                                      ".every((el) => getComputedStyle(el).visibility === 'hidden')"),
                        "the header and footer show during the boot")
        self.assert_clean(session)

    def test_boot_runs_in_hold_out_then_select(self):
        session = self.open_boot(["We own you."])
        page = session.page
        self.assertEqual(self.phase(page), "in")
        durations = self.run_boot(page)
        self.assertEqual(list(durations), ["in", "hold", "out"])
        self.assertAlmostEqual(durations["in"], BOOT_IN_MS, delta=60)
        self.assertAlmostEqual(durations["out"], BOOT_OUT_MS, delta=60)
        self.assertGreaterEqual(durations["hold"], BOOT_MIN_HOLD_MS)
        self.assertIsNone(self.phase(page))
        self.assert_only_screen(page, "select-screen")
        self.assert_clean(session)

    def test_longer_lines_hold_longer(self):
        holds = {}
        for line in ("We own you.", BOOT_LINE_LONG):
            session = self.open_boot([line])
            holds[line] = self.run_boot(session.page)["hold"]
            session.context.close()
        self.assertGreater(holds[BOOT_LINE_LONG], holds["We own you."] + 1000)
        self.assertLessEqual(holds[BOOT_LINE_LONG], BOOT_HOLD_LIMIT_MS + 60)

    def test_line_sits_whole_and_centred_under_the_logo(self):
        # A | is an ordinary character now, not a place to split the line.
        for line in ("We own you.", "Redde Creditori Tuo, Fucko", "WE | OWN YOU.", "Single",
                     BOOT_LINE_LONG):
            with self.subTest(line):
                session = self.open_boot([line])
                page = session.page
                self.to_hold(page)
                self.assertTrue(page.is_visible("#boot-line"))
                self.assertEqual(self.text_of(page, "#boot-line"), line)
                self.assertEqual(page.locator("#boot-line *").count(), 0,
                                 "the line must be one piece of text, not split into parts")
                logo = page.locator("#boot-logo").bounding_box()
                box = page.locator("#boot-line").bounding_box()
                self.assertGreaterEqual(box["y"], logo["y"] + 0.9 * logo["height"],
                                        "the line overlaps the logo's mark")
                self.assertAlmostEqual(box["x"] + box["width"] / 2,
                                       logo["x"] + logo["width"] / 2, delta=1.5,
                                       msg="the line is not centred under the logo")
                self.assertLessEqual(box["width"], 2 * logo["width"] + 1,
                                     "the line is wider than twice the logo")
                self.assert_clean(session)
                session.context.close()

    def test_line_is_one_of_the_boot_lines(self):
        lines = ["Alpha line one", "Bravo line two", "Charlie line three"]
        session = self.open_boot(lines)
        page = session.page
        self.assertIn(self.text_of(page, "#boot-line"), lines)
        self.assert_clean(session)

    def test_line_is_text_not_markup(self):
        session = self.open_boot([f"Line {XSS_B} {XSS_IMG}"])
        page = session.page
        self.to_hold(page)
        self.assertEqual(page.locator("[data-xss]").count(), 0)
        self.assertIn("<b", self.text_of(page, "#boot-line"))
        self.assert_clean(session)

    def test_no_line_without_boot_lines(self):
        for lines in (None, []):
            with self.subTest(lines=lines):
                session = self.open_boot(lines)
                page = session.page
                self.to_hold(page)
                self.assertTrue(self.probe(page, "#boot-line")["none"], "#boot-line shows")
                self.assert_clean(session)
                session.context.close()

    def test_line_uses_the_battletech_font(self):
        session = self.open_boot(["We own you."])
        page = session.page
        self.to_hold(page)
        family = page.eval_on_selector("#boot-line", "(el) => getComputedStyle(el).fontFamily")
        self.assertTrue(family.startswith('"BattleTech Old Style"'), family)
        self.assertTrue(self.eventually(page, """[...document.fonts].some((face) =>
            face.family.replace(/"/g, "") === "BattleTech Old Style" && face.status === "loaded")"""),
                        "the BattleTech font did not load")
        self.assert_clean(session)

    def assert_skip(self, session, act):
        page = session.page
        act(page)
        page.clock.run_for(100)
        self.assertEqual(self.stage(page), "select", "the boot was not skipped in 100 ms")
        self.assert_only_screen(page, "select-screen")
        self.assertEqual(page.input_value("#user-select"), "")
        self.assertTrue(page.is_disabled("#user-confirm"))
        self.assert_clean(session)

    def test_key_skips_the_boot(self):
        self.assert_skip(self.open_boot(["We own you."]), lambda page: page.keyboard.press("x"))

    def test_click_skips_the_boot(self):
        self.assert_skip(self.open_boot(["We own you."]),
                         lambda page: page.mouse.click(640, 400))

    def test_tap_skips_the_boot(self):
        self.assert_skip(self.open_boot(["We own you."], touch=True),
                         lambda page: page.touchscreen.tap(640, 400))

    def test_reduced_motion_holds_without_flicker(self):
        session = self.open_boot(["We own you."], reduced=True)
        page = session.page
        self.assertEqual(self.phase(page), "hold", "reduced motion should skip the flicker in")
        self.assertTrue(page.is_visible("#boot-line"))
        durations = self.run_boot(page)
        self.assertEqual(list(durations), ["hold"])
        self.assertGreaterEqual(durations["hold"], BOOT_MIN_HOLD_MS)
        self.assert_clean(session)

    def test_missing_logo_still_reaches_select(self):
        session = self.open(copy.deepcopy(FIXTURE), missing=[f"**/{LOGO}"])
        self.assert_only_screen(session.page, "select-screen")
        self.assertEqual(session.errors, [], "uncaught page errors")

    def test_invalid_content_skips_the_boot(self):
        session = self.open(with_users(VALID_A, bootLines="nope"), wait="any")
        self.assertEqual(self.stage(session.page), "error")
        self.assert_only_screen(session.page, "error-screen")

    def test_boot_layout_at_phone_and_desktop_sizes(self):
        for width, height in ((375, 812), (1280, 800)):
            with self.subTest(viewport=f"{width}x{height}"):
                session = self.open_boot([BOOT_LINE_LONG], width=width, height=height)
                page = session.page
                self.to_hold(page)
                scroll, inner = page.evaluate(
                    "[document.documentElement.scrollWidth, window.innerWidth]")
                self.assertLessEqual(scroll, inner, "horizontal scroll during the boot")
                for selector in ("#boot-logo", "#boot-line"):
                    box = page.locator(selector).bounding_box()
                    self.assertGreaterEqual(box["x"], 0, f"{selector} off the left edge")
                    self.assertLessEqual(box["x"] + box["width"], width,
                                         f"{selector} off the right edge")
                self.assert_clean(session)
                session.context.close()


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class SelectScreenTests(BrowserTestCase):
    """R4 defaults, R6 and R7: the select screen and its confirm button."""

    def test_select_screen_contract(self):
        session = self.open(FIXTURE)
        page = session.page
        self.assertEqual(self.stage(page), "select")
        self.assert_only_screen(page, "select-screen")
        self.assertEqual(page.evaluate(
            "document.querySelector('#select-screen #user-select').tagName"), "SELECT")
        self.assertEqual(page.locator("#select-screen label[for='user-select']").count(), 1)
        options = page.evaluate("""() => {
          const select = document.querySelector("#user-select");
          return { value: select.value, index: select.selectedIndex,
            options: Array.from(select.options).map((o) => [o.value, o.textContent.trim()]) };
        }""")
        self.assertEqual(options["value"], "")
        self.assertEqual(options["index"], 0)
        self.assertEqual(options["options"][0][0], "")
        self.assertTrue(options["options"][0][1], "the placeholder needs a prompt")
        self.assertEqual(options["options"][1:],
                         [[user["id"], user["name"]] for user in FIXTURE["users"]])
        self.assertEqual(page.evaluate("document.querySelector('#user-confirm').tagName"),
                         "BUTTON")
        self.assertTrue(page.is_visible("#user-confirm"))
        self.assertTrue(page.is_disabled("#user-confirm"))
        self.assertTrue(page.is_visible("#site-title"))
        self.assertEqual(self.text_of(page, "#site-title").strip(), FIXTURE["title"])
        self.assertEqual(page.title(), FIXTURE["title"])
        self.assert_clean(session)

    def test_confirm_follows_the_selection(self):
        session = self.open(FIXTURE)
        page = session.page
        page.evaluate("document.querySelector('#user-confirm').click()")
        page.clock.run_for(500)
        self.assertEqual(self.stage(page), "select", "a disabled confirm must do nothing")
        page.select_option("#user-select", "alpha")
        self.assertTrue(page.is_enabled("#user-confirm"))
        page.select_option("#user-select", "")
        self.assertTrue(page.is_disabled("#user-confirm"))
        page.select_option("#user-select", "gamma")
        self.assertTrue(page.is_enabled("#user-confirm"))
        page.clock.run_for(3000)
        self.assertEqual(self.stage(page), "select", "choosing a name alone must not start")
        page.click("#user-confirm")
        page.clock.run_for(50)
        self.assertEqual(self.stage(page), "animation")
        self.assertIn(GAMMA["name"], self.text_of(page, "#animation-screen"))
        self.assertNotIn(ALPHA["name"], self.text_of(page, "#animation-screen"))
        self.assert_clean(session)

    def test_defaults_apply_when_fields_are_omitted(self):
        session = self.open(DEFAULTS_FIXTURE, reduced=True)
        page = session.page
        self.assertEqual(page.title(), DEFAULT_TITLE)
        self.assertEqual(self.text_of(page, "#site-title").strip(), DEFAULT_TITLE)
        user = DEFAULTS_FIXTURE["users"][0]
        confirmed = self.begin(session, user["id"])
        self.run_until(page, "choice")
        self.assertEqual(self.text_of(page, "#choice-accept").strip(), DEFAULT_ACCEPT)
        self.assertEqual(self.text_of(page, "#choice-decline").strip(), DEFAULT_DECLINE)
        clicked = self.choose(session, "accept")
        self.check_conversation(session, user, "accept", sender=DEFAULT_SENDER,
                                label=DEFAULT_ACCEPT, confirmed=confirmed, clicked=clicked,
                                reduced=True)
        self.assert_clean(session)


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class AnimationTests(BrowserTestCase):
    """R8 and R9: the uplink animation, skipping it, and timer-driven flow."""

    def start_animation(self, **options):
        session = self.open(FIXTURE, **options)
        self.begin(session, "alpha")
        session.page.clock.run_for(500)
        self.assertEqual(self.stage(session.page), "animation")
        return session

    def assert_skipped(self, session, pressed):
        page = session.page
        page.clock.run_for(100)
        self.assertEqual(self.stage(page), "intro", "the animation was not skipped in 100 ms")
        stages = {snap["stage"]: snap["t"] for snap in page.evaluate("window.__chatTest.stages")}
        self.assertLessEqual(stages["intro"] - pressed, 100)
        self.assert_clean(session)

    def test_keydown_skips_the_animation(self):
        session = self.start_animation()
        pressed = self.now(session.page)
        session.page.keyboard.press("x")
        self.assert_skipped(session, pressed)

    def test_click_skips_the_animation(self):
        session = self.start_animation()
        pressed = self.now(session.page)
        session.page.mouse.click(640, 400)
        self.assert_skipped(session, pressed)

    def test_tap_skips_the_animation(self):
        session = self.start_animation(touch=True)
        pressed = self.now(session.page)
        session.page.touchscreen.tap(640, 400)
        self.assert_skipped(session, pressed)

    def confirm_with_key(self, key):
        session = self.open(FIXTURE)
        page = session.page
        page.select_option("#user-select", "alpha")
        page.focus("#user-confirm")
        page.keyboard.press(key)
        page.clock.run_for(50)
        self.assertEqual(self.stage(page), "animation", f"{key} did not activate confirm")
        self.assertIn(ALPHA["name"], self.text_of(page, "#animation-screen"))
        page.clock.run_for(1500)
        self.assertEqual(self.stage(page), "animation", f"the confirming {key} skipped it")
        self.assert_clean(session)

    def test_enter_on_confirm_does_not_skip(self):
        self.confirm_with_key("Enter")

    def test_space_on_confirm_does_not_skip(self):
        self.confirm_with_key("Space")

    def test_held_enter_on_confirm_does_not_skip(self):
        session = self.open(FIXTURE)
        page = session.page
        page.select_option("#user-select", "alpha")
        page.focus("#user-confirm")
        # Playwright marks every keyboard.down after the first as a repeat, as a held key is.
        page.keyboard.down("Enter")
        page.clock.run_for(50)
        self.assertEqual(self.stage(page), "animation", "Enter did not activate confirm")
        page.keyboard.down("Enter")
        page.keyboard.down("Enter")
        page.clock.run_for(100)
        self.assertEqual(self.stage(page), "animation", "a held Enter skipped the animation")
        page.keyboard.up("Enter")
        self.assert_clean(session)

    def test_animation_shows_the_name_from_the_start(self):
        session = self.open(FIXTURE)
        page = session.page
        self.begin(session, "alpha")
        page.clock.run_for(50)
        snaps = [snap for snap in page.evaluate("window.__chatTest.stages")
                 if snap["stage"] == "animation"]
        self.assertTrue(snaps, "the animation stage never started")
        self.assertTrue(snaps[0]["screens"]["animation-screen"]["shown"])
        self.assertIn(ALPHA["name"], snaps[0]["screens"]["animation-screen"]["text"])
        self.assert_only_screen(page, "animation-screen")

    def test_paused_clock_holds_the_flow(self):
        session = self.open(FIXTURE)
        page = session.page
        self.begin(session, "alpha")
        page.clock.run_for(100)
        page.wait_for_timeout(1500)
        self.assertEqual(self.stage(page), "animation", "flow advanced without the clock")
        page.keyboard.press("x")
        page.clock.run_for(100)
        self.assertEqual(self.stage(page), "intro")
        text = ALPHA["intro"][0]
        partial = None
        for _ in range(400):
            page.clock.run_for(10)
            values = [m["texts"][0] for m in self.messages(page) if m["texts"]]
            if values and 0 < len(values[0]) < len(text):
                partial = values[0]
                break
        self.assertIsNotNone(partial, "no partially typed message was seen")
        page.wait_for_timeout(1000)
        self.assertEqual(self.messages(page)[0]["texts"][0], partial,
                         "typing advanced without the clock")
        self.assertEqual(self.stage(page), "intro")
        self.assert_clean(session)


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class ChatFlowTests(BrowserTestCase):
    """R4, R6, R8, R10, R11, R12, R15 and R18: whole flows down both branches."""

    def test_accept_flow(self):
        session = self.open(FIXTURE)
        page = session.page
        confirmed = self.begin(session, "alpha")
        self.run_until(page, "choice")
        self.assertEqual(self.text_of(page, "#choice-accept").strip(), FIXTURE["acceptLabel"])
        self.assertEqual(self.text_of(page, "#choice-decline").strip(), FIXTURE["declineLabel"])
        decline_box = page.locator("#choice-decline").bounding_box()
        clicked = self.now(page)
        page.click("#choice-accept")
        page.mouse.click(decline_box["x"] + decline_box["width"] / 2,
                         decline_box["y"] + decline_box["height"] / 2)
        self.run_until(page, "done")
        self.check_conversation(session, ALPHA, "accept", sender=FIXTURE["sender"],
                                label=FIXTURE["acceptLabel"], confirmed=confirmed,
                                clicked=clicked)
        self.assert_clean(session)

    def test_decline_flow(self):
        session = self.open(FIXTURE)
        confirmed = self.begin(session, "alpha")
        clicked = self.choose(session, "decline")
        self.check_conversation(session, ALPHA, "decline", sender=FIXTURE["sender"],
                                label=FIXTURE["declineLabel"], confirmed=confirmed,
                                clicked=clicked)
        self.assert_clean(session)

    def test_empty_intro_and_empty_branch(self):
        session = self.open(FIXTURE)
        confirmed = self.begin(session, "beta", skip=True)
        clicked = self.choose(session, "accept")
        self.check_conversation(session, BETA, "accept", sender=FIXTURE["sender"],
                                label=FIXTURE["acceptLabel"], confirmed=confirmed,
                                clicked=clicked, animation=False)
        self.assert_clean(session)

    def test_empty_decline_branch(self):
        session = self.open(FIXTURE)
        confirmed = self.begin(session, "gamma", skip=True)
        clicked = self.choose(session, "decline")
        self.check_conversation(session, GAMMA, "decline", sender=FIXTURE["sender"],
                                label=FIXTURE["declineLabel"], confirmed=confirmed,
                                clicked=clicked, animation=False)
        self.assert_clean(session)

    def test_chat_screen_structure(self):
        session = self.open(FIXTURE, reduced=True)
        page = session.page
        self.begin(session, "alpha")
        self.run_until(page, "choice")
        structure = page.evaluate("""() => ({
          log: document.querySelectorAll("#chat-screen #chat-log").length,
          user: document.querySelectorAll("#chat-screen #chat-user").length,
          choices: document.querySelectorAll("#chat-screen #choices").length,
          buttons: Array.from(document.querySelectorAll("#choices #choice-accept, "
            + "#choices #choice-decline")).map((el) => el.tagName),
        })""")
        self.assertEqual(structure, {"log": 1, "user": 1, "choices": 1,
                                     "buttons": ["BUTTON", "BUTTON"]})
        self.assertIn(ALPHA["name"], self.text_of(page, "#chat-user"))
        self.assert_clean(session)

    def test_reduced_motion_accept_flow(self):
        session = self.open(FIXTURE, reduced=True)
        confirmed = self.begin(session, "alpha")
        clicked = self.choose(session, "accept")
        self.check_conversation(session, ALPHA, "accept", sender=FIXTURE["sender"],
                                label=FIXTURE["acceptLabel"], confirmed=confirmed,
                                clicked=clicked, reduced=True)
        self.assert_clean(session)

    def test_reduced_motion_decline_flow(self):
        session = self.open(FIXTURE, reduced=True)
        confirmed = self.begin(session, "alpha")
        clicked = self.choose(session, "decline")
        self.check_conversation(session, ALPHA, "decline", sender=FIXTURE["sender"],
                                label=FIXTURE["declineLabel"], confirmed=confirmed,
                                clicked=clicked, reduced=True)
        self.assert_clean(session)


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class RenderingTests(BrowserTestCase):
    """R11, R13, R14, R16 and R19: text rendering, scrolling, theme and layout."""

    def test_owner_text_is_rendered_as_text(self):
        session = self.open(INJECTION_FIXTURE, reduced=True)
        page = session.page
        user = INJECTION_USER
        self.assertEqual(page.title(), INJECTION_FIXTURE["title"])
        self.assertEqual(self.text_of(page, "#site-title").strip(), INJECTION_FIXTURE["title"])
        option = page.evaluate("document.querySelector('#user-select').options[1]"
                               ".textContent.trim()")
        self.assertEqual(option, user["name"])
        confirmed = self.begin(session, user["id"])
        self.run_until(page, "choice")
        self.assertIn(user["name"], self.text_of(page, "#chat-user"))
        self.assertEqual(self.text_of(page, "#choice-accept").strip(),
                         INJECTION_FIXTURE["acceptLabel"])
        self.assertEqual(self.text_of(page, "#choice-decline").strip(),
                         INJECTION_FIXTURE["declineLabel"])
        clicked = self.choose(session, "accept")
        self.check_conversation(session, user, "accept", sender=INJECTION_FIXTURE["sender"],
                                label=INJECTION_FIXTURE["acceptLabel"], confirmed=confirmed,
                                clicked=clicked, reduced=True)
        self.assertEqual(page.locator("[data-xss]").count(), 0, "markup became elements")
        self.assertEqual(session.dialogs, [])
        self.assertFalse([url for url in session.requests if url.endswith("/x")])
        self.assert_clean(session)

    def test_newest_message_stays_in_view(self):
        session = self.open(LONG_FIXTURE, width=375, height=812)
        page = session.page
        self.begin(session, "long", skip=True)
        # Check mid-intro, two messages after the log first overflows, if it overflows then.
        overflowed_at = None
        for _ in range(1200):
            count = len(self.messages(page))
            if overflowed_at is None and page.evaluate(LOG_OVERFLOWS_JS):
                overflowed_at = count
            if self.stage(page) != "intro" or (overflowed_at and count >= overflowed_at + 2):
                break
            page.clock.run_for(100)
        if self.stage(page) == "intro":
            self.assertTrue(self.eventually(page, LAST_MESSAGE_IN_VIEW_JS),
                            "the newest message scrolled out of view mid-intro")
        self.run_until(page, "choice")
        self.assertTrue(self.eventually(page, LAST_MESSAGE_IN_VIEW_JS),
                        "the last intro message is out of view")
        # Playwright's click would scroll the button into view, so activate without scrolling.
        page.evaluate("document.querySelector('#choice-accept').focus({ preventScroll: true })")
        page.keyboard.press("Enter")
        self.run_until(page, "done")
        self.assertEqual(len(self.messages(page)), 14)
        self.assertTrue(self.eventually(page, LAST_MESSAGE_IN_VIEW_JS),
                        "the last message is out of view at done")
        self.assert_clean(session)

    def test_theme_properties(self):
        session = self.open(FIXTURE, reduced=True)
        page = session.page
        self.begin(session, "alpha")
        self.run_until(page, "choice")
        theme = page.evaluate(THEME_JS)
        for name, info in theme["vars"].items():
            self.assertTrue(info["raw"], f"{name} is not defined on :root")
            self.assertNotEqual(info["resolved"], "rgb(1, 2, 3)", f"{name} is not a colour")
        self.assertLessEqual(luminance(theme["vars"]["--bg"]["rgba"]), 0.03, "--bg too bright")
        hue, saturation = hue_and_saturation(theme["vars"]["--fg"]["rgba"])
        self.assertTrue(25 <= hue <= 55 or 90 <= hue <= 160, f"--fg hue {hue:.1f}")
        self.assertGreaterEqual(saturation, 0.6, "--fg saturation")
        background = theme["bodyBackground"]
        self.assertEqual(background[3], 255, "body background must be opaque")
        self.assertLessEqual(luminance(background), 0.03)
        self.assertGreaterEqual(contrast(over(theme["bodyColor"], background), background), 7)
        for selector, font in theme["fonts"].items():
            self.assertIsNotNone(font, f"{selector} is missing")
            self.assertTrue(has_monospace(font["family"]),
                            f"{selector} font-family {font['family']!r} lacks monospace")
        for selector in (".message .text", "#user-confirm", "#choice-accept", "#choice-decline"):
            self.assertGreaterEqual(theme["fonts"][selector]["size"], 14, selector)
        self.assert_clean(session)

    def assert_no_horizontal_scroll(self, page, where):
        width, inner = page.evaluate(
            "[document.documentElement.scrollWidth, window.innerWidth]")
        self.assertLessEqual(width, inner, f"horizontal scroll at {where}")

    def assert_side_by_side(self, page):
        accept = page.locator("#choice-accept").bounding_box()
        decline = page.locator("#choice-decline").bounding_box()
        self.assertIsNotNone(accept, "#choice-accept has no box")
        self.assertIsNotNone(decline, "#choice-decline has no box")
        for first, second in ((accept, decline), (decline, accept)):
            middle = first["y"] + first["height"] / 2
            self.assertTrue(second["y"] <= middle <= second["y"] + second["height"],
                            "the choice buttons are not on one row")
        self.assertLessEqual(accept["x"] + accept["width"], decline["x"] + 0.5,
                             "#choice-accept must sit left of #choice-decline")

    def test_layout_at_phone_and_desktop_sizes(self):
        for width, height in ((375, 812), (1280, 800)):
            with self.subTest(viewport=f"{width}x{height}"):
                session = self.open(FIXTURE, width=width, height=height)
                page = session.page
                self.assert_no_horizontal_scroll(page, "select")
                self.begin(session, "alpha")
                page.clock.run_for(50)
                self.assertEqual(self.stage(page), "animation")
                self.assert_no_horizontal_scroll(page, "animation")
                page.keyboard.press("x")
                self.run_until(page, "choice")
                self.assert_no_horizontal_scroll(page, "choice")
                self.assertTrue(page.is_visible("#choice-accept"))
                self.assertTrue(page.is_visible("#choice-decline"))
                self.assert_side_by_side(page)
                page.click("#choice-decline")
                self.run_until(page, "done")
                self.assert_no_horizontal_scroll(page, "done")
                self.assert_clean(session)
                session.context.close()


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class KeyboardTests(BrowserTestCase):
    """R20: the whole flow by keyboard, with visible focus."""

    def tab_to(self, page, selector, limit=20):
        for _ in range(limit):
            page.keyboard.press("Tab")
            if page.evaluate("(s) => document.activeElement === document.querySelector(s)",
                             selector):
                return
        self.fail(f"Tab never reached {selector}")

    def blur(self, page):
        page.evaluate("document.activeElement && document.activeElement.blur()")

    def focus_style(self, page, selector):
        return page.evaluate(FOCUS_STYLE_JS, selector)

    def assert_focus_visible(self, page, selector, unfocused):
        focused = self.focus_style(page, selector)
        self.assertNotEqual(focused, unfocused, f"{selector} shows no focus indicator")

    def choose_user_by_keyboard(self, page, user):
        page.keyboard.press("ArrowDown")
        value = page.evaluate("document.querySelector('#user-select').value")
        if value != user["id"]:
            # Chromium on macOS opens the native popup on arrow keys; type-ahead is the fallback.
            page.keyboard.press("Escape")
            page.keyboard.type(user["name"].split()[0])
        self.assertEqual(page.evaluate("document.querySelector('#user-select').value"),
                         user["id"])

    def test_whole_flow_by_keyboard(self):
        session = self.open(FIXTURE)
        page = session.page
        controls = page.evaluate("""() => ({
          tags: ["#user-select", "#user-confirm", "#choice-accept", "#choice-decline"]
            .map((s) => document.querySelector(s) && document.querySelector(s).tagName),
          others: document.querySelectorAll("input, textarea, [contenteditable], "
            + "[role='button']").length,
        })""")
        self.assertEqual(controls, {"tags": ["SELECT", "BUTTON", "BUTTON", "BUTTON"],
                                    "others": 0})
        self.blur(page)
        unfocused = self.focus_style(page, "#user-select")
        self.tab_to(page, "#user-select")
        self.assert_focus_visible(page, "#user-select", unfocused)
        self.choose_user_by_keyboard(page, ALPHA)
        self.assertTrue(page.is_enabled("#user-confirm"))
        self.blur(page)
        unfocused = self.focus_style(page, "#user-confirm")
        self.tab_to(page, "#user-confirm")
        self.assert_focus_visible(page, "#user-confirm", unfocused)
        page.keyboard.press("Enter")
        page.clock.run_for(1500)
        self.assertEqual(self.stage(page), "animation")
        page.keyboard.press("x")
        self.run_until(page, "choice")
        self.blur(page)
        unfocused_accept = self.focus_style(page, "#choice-accept")
        unfocused_decline = self.focus_style(page, "#choice-decline")
        self.tab_to(page, "#choice-accept")
        self.assert_focus_visible(page, "#choice-accept", unfocused_accept)
        self.tab_to(page, "#choice-decline")
        self.assert_focus_visible(page, "#choice-decline", unfocused_decline)
        page.keyboard.press("Space")
        page.clock.run_for(50)
        self.assertIn(self.stage(page), ("response", "done"))
        page.keyboard.press("Enter")
        page.keyboard.press("Space")
        self.run_until(page, "done")
        final = self.messages(page)
        self.assertEqual([m["from"] for m in final].count("user"), 1)
        self.assertEqual([m["texts"] for m in final],
                         [[text] for text in ALPHA["intro"]] + [[FIXTURE["declineLabel"]]]
                         + [[text] for text in ALPHA["decline"]])
        self.assert_clean(session)


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class IconTests(BrowserTestCase):
    """A visitor's icon left of the chat log, and the log at full width without one."""

    def icon(self, page):
        return page.evaluate(ICON_JS)

    def start(self, content, user_id, stage="intro", **options):
        """Confirms a visitor with reduced motion and runs the fake clock to stage."""
        session = self.open(content, reduced=True, **options)
        self.begin(session, user_id)
        self.run_until(session.page, stage)
        return session

    def wait_for_icon(self, page, state="loaded"):
        """Waits in real time for the icon to load or fail, which the fake clock does not drive."""
        self.assertTrue(self.eventually(page, f"({ICON_JS})().{state}", timeout_s=5),
                        f"the icon never {state}")

    def assert_full_width(self, info):
        self.assertTrue(info["slotHidden"], "the icon slot shows")
        self.assertIsNone(info["icon"], "the icon takes up room")
        self.assertAlmostEqual(info["log"]["width"], info["row"]["width"], delta=1,
                               msg="the log does not take the full width")

    def test_icon_sits_left_of_the_log_level_with_channel_open(self):
        for width, height in ((375, 812), (1280, 800)):
            with self.subTest(viewport=f"{width}x{height}"):
                session = self.start(ICON_FIXTURE, "shield", width=width, height=height)
                page = session.page
                self.wait_for_icon(page)
                info = self.icon(page)
                self.assertFalse(info["slotHidden"], "the icon slot is hidden")
                self.assertEqual(info["src"], SHIELD_ICON)
                self.assertEqual(info["alt"], "", "the icon is decoration, so its alt is empty")
                icon, log = info["icon"], info["log"]
                self.assertAlmostEqual(icon["width"], icon["height"], delta=0.5)
                self.assertLessEqual(icon["width"], ICON_SLOT_MAX_PX + 0.5)
                self.assertGreaterEqual(icon["x"], 0, "the icon is off the left edge")
                self.assertLessEqual(icon["x"] + icon["width"], log["x"] + 0.5,
                                     "the icon overlaps the log")
                self.assertLessEqual(log["x"] + log["width"], width, "the log is off the edge")
                line = info["channelOpen"]
                self.assertIsNotNone(line, "no CHANNEL OPEN line")
                self.assertIn("CHANNEL OPEN", line["text"])
                self.assertAlmostEqual(icon["y"] + ICON_MARGIN * icon["height"],
                                       line["y"] + line["height"] / 2, delta=2,
                                       msg="the top of the logo is not level with CHANNEL OPEN")
                scroll, inner = page.evaluate(
                    "[document.documentElement.scrollWidth, window.innerWidth]")
                self.assertLessEqual(scroll, inner, "horizontal scroll with an icon")
                self.assert_clean(session)
                session.context.close()

    def test_no_icon_gives_the_log_the_full_width(self):
        session = self.start(ICON_FIXTURE, "gamma", stage="choice")
        page = session.page
        page.wait_for_timeout(300)
        info = self.icon(page)
        self.assert_full_width(info)
        self.assertFalse(info["src"], "an icon was set for a visitor without one")
        self.assertFalse([url for url in session.requests if "/icons/" in url],
                         "an icon was requested for a visitor without one")
        self.assert_clean(session)

    def test_missing_icon_falls_back_to_the_full_width(self):
        session = self.start(ICON_FIXTURE, "broken", stage="choice")
        page = session.page
        self.wait_for_icon(page, "failed")
        page.wait_for_timeout(100)
        self.assert_full_width(self.icon(page))
        self.assertEqual(session.errors, [], "uncaught page errors")
        # The browser itself logs the 404; nothing else may be logged as an error.
        others = [text for text in session.console_errors if "404" not in text]
        self.assertEqual(others, [], "console.error output")

    def test_only_the_chosen_icon_loads_and_only_after_confirm(self):
        session = self.open(ICON_FIXTURE, reduced=True)
        page = session.page
        page.select_option("#user-select", "shield")
        page.select_option("#user-select", "dragon")
        page.wait_for_timeout(300)
        self.assertFalse([url for url in session.requests if "/icons/" in url],
                         "an icon loaded before confirm")
        self.begin(session, "dragon")
        self.wait_for_icon(page)
        self.assertEqual([url for url in session.requests if "/icons/" in url],
                         [f"{self.origin}/battletech-website/{DRAGON_ICON}"])
        self.assert_clean(session)

    def test_icon_stays_put_while_the_log_scrolls(self):
        session = self.open(LONG_ICON_FIXTURE, width=375, height=812, reduced=True)
        page = session.page
        self.begin(session, "long")
        self.run_until(page, "intro")
        self.wait_for_icon(page)
        before = self.icon(page)["icon"]
        self.choose(session, "accept")
        self.assertTrue(page.evaluate(LOG_OVERFLOWS_JS), "the log never filled up")
        after = self.icon(page)["icon"]
        self.assertAlmostEqual(after["x"], before["x"], delta=0.5, msg="the icon moved")
        self.assertAlmostEqual(after["y"], before["y"], delta=0.5, msg="the icon scrolled")
        self.assertTrue(self.eventually(page, LAST_MESSAGE_IN_VIEW_JS),
                        "the last message is out of view beside the icon")
        self.assert_clean(session)

    def test_shipped_icons_have_transparent_backgrounds(self):
        session = self.open(FIXTURE, wait="any")
        pixels = session.page.evaluate(ICON_PIXELS_JS, sorted(ICON_PATHS))
        for path in sorted(ICON_PATHS):
            with self.subTest(path):
                self.assertEqual(pixels[path]["corners"], [0, 0, 0, 0],
                                 "the corners are not see-through")
                self.assertGreater(pixels[path]["most"], 200, "the logo is faint everywhere")


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class HeaderDateTests(BrowserTestCase):
    """The header shows the date written in index.html, as written, on every screen."""

    def assert_date(self, page, date, where):
        self.assertEqual(self.text_of(page, "#hpg-date"), date, f"header date during {where}")

    def run_flow(self, date, html=None):
        session = self.open(FIXTURE, wait="any", html=html)
        page = session.page
        self.assert_date(page, date, "boot")
        self.run_until(page, "select")
        self.assert_date(page, date, "select")
        self.begin(session, "alpha", skip=True)
        self.run_until(page, "intro")
        self.assert_date(page, date, "intro")
        self.choose(session, "accept")
        self.assert_date(page, date, "done")
        self.assert_clean(session)

    def test_header_date_comes_from_index_html(self):
        date = index_date()
        self.assertIsNotNone(date, 'index.html needs <span id="hpg-date">')
        self.assertRegex(date, r"^\d{4}\.\d{2}\.\d{2}$")
        # The fake clock says 2026; the page must not swap in a date of its own.
        self.run_flow(date)

    def test_changing_the_date_in_index_html_changes_the_page(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        edited = html.replace(f'<span id="hpg-date">{index_date()}</span>',
                              '<span id="hpg-date">3067.10.01</span>')
        self.assertNotEqual(edited, html)
        self.run_flow("3067.10.01", html=edited)


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class InfoNoteTests(BrowserTestCase):
    """The ? at the top right of the header, and the note it shows on hover, focus or tap."""

    def assert_note_fits(self, page, width):
        box = page.locator("#info-tip").bounding_box()
        self.assertGreaterEqual(box["x"], 0, "the note runs off the left edge")
        self.assertLessEqual(box["x"] + box["width"], width, "the note runs off the right edge")
        scroll, inner = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
        self.assertLessEqual(scroll, inner, "the note causes horizontal scroll")

    def test_question_mark_sits_top_right_and_shows_the_note_on_hover(self):
        for width, height in ((375, 812), (1280, 800)):
            with self.subTest(viewport=f"{width}x{height}"):
                session = self.open(FIXTURE, width=width, height=height)
                page = session.page
                self.assertTrue(page.is_visible("#info-button"))
                self.assertEqual(self.text_of(page, "#info-button").strip(), "?")
                button = page.locator("#info-button").bounding_box()
                header = page.locator(".hud-top").bounding_box()
                title = page.locator("#site-title").bounding_box()
                self.assertGreater(button["x"] + button["width"],
                                   header["x"] + header["width"] - 30, "the ? is not at the right")
                self.assertLessEqual(button["y"] + button["height"], title["y"] + 1,
                                     "the ? is not above the title, at the top")
                self.assertFalse(page.is_visible("#info-tip"), "the note shows before hover")
                page.hover("#info-button")
                self.assertTrue(page.is_visible("#info-tip"), "hovering the ? shows no note")
                self.assertEqual(self.text_of(page, "#info-tip"), INFO_NOTE)
                self.assert_note_fits(page, width)
                # The note stays while the pointer moves onto it, then goes when it leaves.
                page.hover("#info-tip")
                self.assertTrue(page.is_visible("#info-tip"), "the note closed under the pointer")
                page.mouse.move(width / 2, height - 5)
                self.assertFalse(page.is_visible("#info-tip"), "the note stayed after the hover")
                self.assert_clean(session)
                session.context.close()

    def test_note_shows_on_keyboard_focus_and_is_announced(self):
        session = self.open(FIXTURE)
        page = session.page
        page.keyboard.press("Tab")
        self.assertTrue(page.evaluate("document.activeElement.id === 'info-button'"),
                        "the ? is not the first thing Tab reaches")
        self.assertTrue(page.is_visible("#info-tip"), "focusing the ? shows no note")
        page.evaluate("document.activeElement.blur()")
        self.assertFalse(page.is_visible("#info-tip"), "the note stayed after focus left")
        attributes = page.evaluate("""() => {
          const button = document.querySelector("#info-button");
          return { tag: button.tagName, type: button.type, label: button.getAttribute("aria-label"),
            describedby: button.getAttribute("aria-describedby"),
            role: document.querySelector("#info-tip").getAttribute("role") };
        }""")
        self.assertEqual(attributes["tag"], "BUTTON")
        self.assertEqual(attributes["type"], "button")
        self.assertTrue(attributes["label"], "the ? needs a name for screen readers")
        self.assertEqual((attributes["describedby"], attributes["role"]), ("info-tip", "tooltip"))
        self.assert_clean(session)

    def test_tap_shows_the_note_on_a_phone(self):
        session = self.open(FIXTURE, width=375, height=812, touch=True)
        page = session.page
        page.tap("#info-button")
        self.assertTrue(page.is_visible("#info-tip"), "tapping the ? shows no note")
        self.assert_note_fits(page, 375)
        page.tap("#select-screen")
        self.assertFalse(page.is_visible("#info-tip"), "tapping elsewhere leaves the note up")
        self.assertEqual(self.stage(page), "select")
        self.assert_clean(session)

    def test_question_mark_is_hidden_during_the_boot(self):
        session = self.open(FIXTURE, wait="any")
        self.assertEqual(self.stage(session.page), "boot")
        self.assertFalse(session.page.is_visible("#info-button"), "the ? shows during the boot")
        self.assert_clean(session)


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class TranscribeTests(BrowserTestCase):
    """transcribe: true: each message arrives as scrambled Japanese and turns into English."""

    def state(self, page):
        return page.evaluate(TRANSCRIPTION_JS)

    def first_message(self, session, user_id="cipher"):
        """Skips the animation and runs the fake clock until the first message is posted."""
        page = session.page
        self.begin(session, user_id, skip=True)
        self.run_until(page, "intro")
        for _ in range(500):
            state = self.state(page)
            if state:
                return state
            page.clock.run_for(10)
        self.fail("the first message never arrived")

    def follow(self, page, text, step_ms=20):
        """Steps the fake clock until the newest message is text in English; returns each state."""
        states = []
        for _ in range(2000):
            state = self.state(page)
            states.append(state)
            if state["text"] == text and state["cipher"] is None:
                return states
            page.clock.run_for(step_ms)
        self.fail(f"{text!r} was never transcribed in full")

    @staticmethod
    def japanese(state):
        return "".join(line["text"] for line in state["cipher"]["lines"])

    def test_transcribing_visitor_meets_the_chat_contract(self):
        session = self.open(TRANSCRIBE_FIXTURE)
        page = session.page
        confirmed = self.begin(session, "cipher")
        clicked = self.choose(session, "accept")
        self.check_conversation(session, TRANSCRIBER, "accept", sender=DEFAULT_SENDER,
                                label=DEFAULT_ACCEPT, confirmed=confirmed, clicked=clicked)
        self.assertTrue(page.evaluate("window.__chatTest.ciphered"), "no Japanese ever showed")
        self.assertEqual(page.locator("#chat-log .cipher, #chat-log .pending").count(), 0,
                         "Japanese or hidden English was left behind")
        self.assert_clean(session)

    def test_message_arrives_as_japanese_then_turns_into_english(self):
        session = self.open(TRANSCRIBE_FIXTURE)
        page = session.page
        state = self.first_message(session)
        self.assertEqual(state["text"], "", "English showed before the hold")
        self.assertFalse(state["cursor"], "a transcribed message has no typing cursor")
        self.assertEqual(state["busy"], "true")
        self.assertEqual(state["pending"], {"text": CIPHER_TEXT, "hidden": True,
                                            "ariaHidden": "true"})
        self.assertEqual((state["cipher"]["lang"], state["cipher"]["ariaHidden"]), ("ja", "true"))
        self.assertTrue(JAPANESE_RE.fullmatch(self.japanese(state)),
                        f"not solid Japanese: {self.japanese(state)!r}")
        page.clock.run_for(TRANSCRIBE_HOLD_MS - 100)
        self.assertEqual(self.state(page)["text"], "", "the English started before the hold ended")
        states = self.follow(page, CIPHER_TEXT)
        for each in states:
            self.assertTrue(CIPHER_TEXT.startswith(each["text"]),
                            f"{each['text']!r} is not the start of the message")
        partial = [each for each in states if 0 < len(each["text"]) < len(CIPHER_TEXT)]
        self.assertTrue(partial, "the message was never partly transcribed")
        self.assertTrue(partial[0]["cipher"]["lines"], "no Japanese left once English started")
        final = states[-1]
        self.assertEqual((final["pending"], final["cipher"], final["busy"]), (None, None, "false"))
        self.assert_clean(session)

    def test_message_keeps_its_size_and_japanese_never_covers_english(self):
        session = self.open(TRANSCRIBE_FIXTURE, width=375, height=812)
        page = session.page
        start = self.first_message(session)
        lines = start["cipher"]["lines"]
        self.assertGreaterEqual(len(lines), 2, "the message should wrap at this width")
        states = [start] + self.follow(page, CIPHER_TEXT)
        height = start["body"]["bottom"] - start["body"]["top"]
        for state in states:
            body = state["body"]
            self.assertAlmostEqual(body["bottom"] - body["top"], height, delta=0.5,
                                   msg="the message changed height as it was transcribed")
            last = state["textRects"][-1] if state["textRects"] else None
            for line in state["cipher"]["lines"] if state["cipher"] else []:
                self.assertGreaterEqual(line["left"], body["left"] - 0.5)
                self.assertLessEqual(line["right"], body["right"] + 0.5,
                                     "Japanese runs past the edge")
                for rect in state["textRects"]:
                    if rect["top"] < line["bottom"] - 2 and rect["bottom"] > line["top"] + 2:
                        self.assertGreaterEqual(line["left"], rect["right"] - 0.5,
                                                "Japanese covers English")
                if last:
                    self.assertGreaterEqual(line["bottom"], last["top"],
                                            "Japanese on a line already transcribed")
        # Each line of Japanese is about as long as the English that replaces it.
        english = states[-1]["textRects"]
        self.assertEqual(len(lines), len(english), "Japanese and English wrap differently")
        glyph = max((line["right"] - line["left"]) / len(line["text"]) for line in lines)
        for line, rect in zip(lines, english):
            self.assertAlmostEqual(line["right"], rect["right"], delta=glyph + 10,
                                   msg="a line of Japanese is not as long as its English")
        self.assert_clean(session)

    def test_clause_punctuation_shows_as_japanese_punctuation(self):
        session = self.open(TRANSCRIBE_FIXTURE)
        japanese = self.japanese(self.first_message(session))
        self.assertEqual(japanese.count("。"), 2, japanese)
        self.assertEqual(japanese.count("、"), 1, japanese)
        self.assertNotIn("？", japanese)
        self.assertNotIn("！", japanese)
        self.assert_clean(session)

    def test_japanese_shimmers_in_place_while_it_waits(self):
        session = self.open(TRANSCRIBE_FIXTURE)
        page = session.page
        self.first_message(session)
        texts, places = set(), set()
        for _ in range(10):
            lines = self.state(page)["cipher"]["lines"]
            texts.add(tuple(line["text"] for line in lines))
            places.add(tuple((round(line["left"], 1), round(line["top"], 1),
                              len(line["text"])) for line in lines))
            page.clock.run_for(50)
        self.assertEqual(self.state(page)["text"], "", "the hold ended while sampling")
        self.assertGreater(len(texts), 1, "the Japanese never changed")
        self.assertEqual(len(places), 1, "the Japanese moved while it waited")
        self.assert_clean(session)

    def test_japanese_is_mostly_kanji_with_some_hiragana(self):
        session = self.open(TRANSCRIBE_FIXTURE)
        page = session.page
        self.first_message(session)
        states = self.follow(page, CIPHER_TEXT)
        sample = "".join(self.japanese(state) for state in states[::5] if state["cipher"])
        kanji, hiragana = len(KANJI_RE.findall(sample)), len(HIRAGANA_RE.findall(sample))
        self.assertGreater(kanji, hiragana, f"{kanji} kanji to {hiragana} hiragana")
        self.assertGreater(hiragana, 0, "no hiragana, so it does not read as Japanese")
        self.assert_clean(session)

    def test_markup_stays_text_while_transcribed(self):
        text = f"Intro {XSS_IMG} and {XSS_B}"
        session = self.open({"users": [dict(TRANSCRIBER, intro=[text])]})
        page = session.page
        state = self.first_message(session)
        self.assertEqual(state["pending"]["text"], text)
        self.follow(page, text)
        self.assertEqual(page.locator("[data-xss]").count(), 0, "markup became elements")
        self.assertEqual(session.dialogs, [])
        self.assert_clean(session)

    def test_other_visitors_keep_the_typewriter(self):
        session = self.open(TRANSCRIBE_FIXTURE)
        page = session.page
        confirmed = self.begin(session, "alpha")
        clicked = self.choose(session, "decline")
        self.check_conversation(session, ALPHA, "decline", sender=DEFAULT_SENDER,
                                label=DEFAULT_DECLINE, confirmed=confirmed, clicked=clicked)
        self.assertFalse(page.evaluate("window.__chatTest.ciphered"),
                         "Japanese showed for a visitor without transcribe")
        self.assert_clean(session)

    def test_reduced_motion_shows_the_english_at_once(self):
        session = self.open(TRANSCRIBE_FIXTURE, reduced=True)
        page = session.page
        confirmed = self.begin(session, "cipher")
        clicked = self.choose(session, "decline")
        self.check_conversation(session, TRANSCRIBER, "decline", sender=DEFAULT_SENDER,
                                label=DEFAULT_DECLINE, confirmed=confirmed, clicked=clicked,
                                reduced=True)
        self.assertFalse(page.evaluate("window.__chatTest.ciphered"),
                         "Japanese showed with reduced motion")
        self.assert_clean(session)


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is not installed")
class DeploymentTests(BrowserTestCase):
    """R1, R3 and R21: the shipped content, from disk, under a subpath and at a site root."""

    SUBPATH_FILES = {"", "index.html", "style.css", "chat.js", "content.js", LOGO, FONT,
                     *ICON_PATHS}

    def check_shipped_select(self, page):
        content = page.evaluate("window.CHAT_CONTENT")
        users = content["users"]
        self.assertGreaterEqual(len(users), 2, "ship at least two placeholder users")
        for user in users:
            if "icon" in user:
                self.assertIn(user["icon"], ICON_PATHS, f"{user['id']} names a missing icon")
        options = page.evaluate("Array.from(document.querySelectorAll('#user-select option'))"
                                ".map((o) => [o.value, o.textContent.trim()])")
        self.assertEqual(options[0][0], "")
        self.assertEqual(options[1:], [[user["id"], user["name"]] for user in users])
        for user in users:
            for field in ("intro", "accept", "decline"):
                self.assertTrue(user[field], f"{user['id']} ships an empty {field}")
        messages = [m for user in users for f in ("intro", "accept", "decline") for m in user[f]]
        self.assertTrue(any("\n" in message for message in messages),
                        "at least one shipped message should contain a newline")
        return users

    def assert_requests_within(self, session, base):
        self.assertEqual(session.scripted, [], "requests made with fetch or XMLHttpRequest")
        urls = [url for url in session.requests if not url.startswith("data:")]
        self.assertTrue(urls)
        for url in urls:
            self.assertTrue(url.startswith(base), f"request outside the site: {url}")
            self.assertIn(url[len(base):], self.SUBPATH_FILES, f"unexpected request: {url}")

    def assert_nothing_stored(self, page):
        storage = page.evaluate("[document.cookie, localStorage.length, sessionStorage.length]")
        self.assertEqual(storage, ["", 0, 0], "cookies or storage were written")

    def test_shipped_page_from_disk(self):
        session = self.open(SHIPPED, url=(SITE / "index.html").as_uri(), reduced=True)
        page = session.page
        users = self.check_shipped_select(page)
        self.begin(session, users[0]["id"])
        self.choose(session, "accept")
        self.assertEqual(len(self.messages(page)),
                         len(users[0]["intro"]) + 1 + len(users[0]["accept"]))
        base = urllib.parse.unquote(SITE.as_uri() + "/")
        session.requests = [urllib.parse.unquote(url) for url in session.requests]
        self.assert_requests_within(session, base)
        self.assert_clean(session)

    def test_shipped_page_under_subpath_makes_no_outside_requests(self):
        session = self.open(SHIPPED)
        page = session.page
        users = self.check_shipped_select(page)
        user = users[-1]
        self.begin(session, user["id"], skip=True)
        self.choose(session, "decline")
        self.assertEqual(len(self.messages(page)), len(user["intro"]) + 1 + len(user["decline"]))
        self.assert_requests_within(session, f"{self.origin}/battletech-website/")
        self.assert_nothing_stored(page)
        self.assert_clean(session)

    def test_page_works_from_site_root(self):
        session = self.open(FIXTURE, url=f"{self.origin}/", reduced=True)
        confirmed = self.begin(session, "alpha")
        clicked = self.choose(session, "accept")
        self.check_conversation(session, ALPHA, "accept", sender=FIXTURE["sender"],
                                label=FIXTURE["acceptLabel"], confirmed=confirmed,
                                clicked=clicked, reduced=True)
        self.assert_requests_within(session, f"{self.origin}/")
        # The subpath test takes the decline branch, so storage is checked after accept here.
        self.assert_nothing_stored(session.page)
        self.assert_clean(session)


if __name__ == "__main__":
    unittest.main()
