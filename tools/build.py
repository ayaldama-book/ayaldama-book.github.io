#!/usr/bin/env python3
"""
Сборка статического сайта книги «Аялдама».

    pip install -r requirements.txt
    python tools/build.py              # собрать сайт в папку _site/
    python tools/build.py --serve      # собрать и открыть http://localhost:8000

Тексты лежат в content/<язык>/, иллюстрации — в images/, шаблоны — в templates/,
стили и скрипты — в static/, настройки сайта — в site.toml.
Готовые картинки кэшируются в .cache/, поэтому повторная сборка быстрая.
"""
from __future__ import annotations

import argparse
import datetime as dt
import functools
import hashlib
import html
import http.server
import io
import json
import re
import shutil
import socketserver
import subprocess
import sys
import tomllib
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content"
IMAGES = ROOT / "images"
STATIC = ROOT / "static"
TEMPLATES = ROOT / "templates"
CACHE = ROOT / ".cache" / "img"
OG_FONT = ROOT / "tools" / "fonts" / "RobotoCondensed-VariableFont_wght.ttf"

IMAGE_VERSION = "1"  # увеличьте, чтобы пересоздать все картинки
RED = (236, 25, 60)
INK = (24, 24, 32)
MUTED = (104, 104, 118)
WHITE = (255, 255, 255)
OG_W, OG_H = 1200, 630

# Шрифты читалки: ключ -> название (None — подпись берётся из ui.toml)
FONTS = [
    ("literata", "Literata"),
    ("ptserif", "PT Serif"),
    ("roboto", "Roboto"),
    ("ptsans", "PT Sans"),
    ("book", None),    # «Как в книге» — Roboto Condensed
    ("system", None),  # системный шрифт устройства
]
THEMES = ["auto", "light", "sepia", "dark", "black"]

ICONS = {
    "list": '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4.5 6h.01M4.5 12h.01M4.5 18h.01" stroke-width="3"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.4 2.5 3.6 5.5 3.6 9s-1.2 6.5-3.6 9c-2.4-2.5-3.6-5.5-3.6-9S9.6 5.5 12 3z"/>',
    "type": '<path d="M2.5 19 8 5l5.5 14M4.6 14h6.8"/><path d="M21.5 19v-5.6c0-1.9-1.2-3-3-3-1.2 0-2.2.5-2.7 1.4M21.5 15.2c-.8-.5-1.8-.7-2.9-.6-1.6.1-2.6.9-2.6 2.1 0 1.3 1 2.2 2.5 2.1 1.6-.1 3-1.3 3-3.6"/>',
    "share": '<path d="M12 15V3M7.5 7.5 12 3l4.5 4.5"/><path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "right": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "left": '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "minus": '<path d="M6 12h12"/>',
    "plus": '<path d="M12 6v12M6 12h12"/>',
    "link": '<path d="M10 14a4.2 4.2 0 0 0 6 0l3-3a4.2 4.2 0 0 0-6-6l-1.2 1.2"/><path d="M14 10a4.2 4.2 0 0 0-6 0l-3 3a4.2 4.2 0 0 0 6 6l1.2-1.2"/>',
    "instagram": '<rect x="3.5" y="3.5" width="17" height="17" rx="5"/><circle cx="12" cy="12" r="4"/><path d="M17.2 6.8h.01" stroke-width="2.6"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "book": '<path d="M4 5.5C4 4.7 4.7 4 5.5 4H11v16H5.5c-.8 0-1.5-.7-1.5-1.5zM20 5.5c0-.8-.7-1.5-1.5-1.5H13v16h5.5c.8 0 1.5-.7 1.5-1.5z"/>',
    "lh-compact": '<path d="M5 6h14M5 9.5h14M5 13h14M5 16.5h14"/>',
    "lh-normal": '<path d="M5 5h14M5 10h14M5 15h14M5 20h14"/>',
    "lh-wide": '<path d="M5 4h14M5 12h14M5 20h14"/>',
    "align-left": '<path d="M4 6h16M4 10h11M4 14h16M4 18h11"/>',
    "align-justify": '<path d="M4 6h16M4 10h16M4 14h16M4 18h16"/>',
}


def icon(name: str, cls: str = "") -> Markup:
    extra = f" {cls}" if cls else ""
    return Markup(f'<svg class="ic{extra}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">{ICONS[name]}</svg>')


# ---------------------------------------------------------------- тексты

def read_md(path: Path) -> tuple[dict, list[str]]:
    """Файл истории: блок '---' с полями «ключ: значение», затем абзацы через пустую строку."""
    text = path.read_text("utf-8").replace("\r\n", "\n").lstrip("﻿")
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end == -1:
            raise SystemExit(f"{path}: не закрыт блок '---'")
        for line in text[4:end].splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, sep, value = line.partition(":")
            if not sep:
                raise SystemExit(f"{path}: строка без двоеточия в заголовке: {line!r}")
            meta[key.strip()] = value.strip()
        body = text[end + 4:]
    paras = [re.sub(r"\s*\n\s*", " ", p).strip() for p in re.split(r"\n\s*\n", body)]
    return meta, [p for p in paras if p]


NBSP = " "
# короткое слово (1–2 буквы) приклеивается к следующему
SHORT_WORD = re.compile(r"(?<![\w\-])([^\W\d_]{1,2}) (?=[^\W_]|[«(\"“„'])")


def typograph(text: str, lang: str) -> Markup:
    """Экранирует HTML и расставляет неразрывные пробелы."""
    t = html.escape(text, quote=False)
    t = re.sub(r" ([–—])", NBSP + r"\1", t)  # тире не уходит в начало строки
    t = re.sub(r"№ ?(?=\d)", "№" + NBSP, t)
    t = re.sub(r"(\d) (?=[^\W\d_])", r"\1" + NBSP, t)  # «2 часа», «5 мин»
    if lang in ("ru", "ky"):
        for _ in range(2):  # второй проход — для цепочек «и в доме»
            t = SHORT_WORD.sub(r"\1" + NBSP, t)
    return Markup(t)


def plain_excerpt(paras: list[str], limit: int = 160) -> str:
    text = " ".join(paras)
    if len(text) <= limit:
        return text
    cut = text[: limit + 1]
    cut = cut[: cut.rfind(" ")] if " " in cut else cut[:limit]
    return cut.rstrip(" ,;:–—-") + "…"


# Транслитерация для адресов страниц: «Раскрытая мужская ладонь» → raskrytaya-muzhskaya-ladon
TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya", "ң": "ng", "ө": "o", "ү": "u",
}
TRANSLIT_KY = {"ж": "j", "х": "h"}  # как принято в кыргызской латинице: Жалал-Абад → Jalal-Abad
RESERVED_PATHS = {"epilogue", "about"}


def slugify(text: str, lang: str, limit: int = 80) -> str:
    table = {**TRANSLIT, **(TRANSLIT_KY if lang == "ky" else {})}
    s = unicodedata.normalize("NFKC", text).lower().replace("’", "").replace("'", "")
    s = "".join(table.get(ch, ch) for ch in s)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()  # é → e
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if len(s) > limit:
        s = s[: limit + 1].rsplit("-", 1)[0]
    return s


def count_words(paras: list[str]) -> int:
    return sum(len(p.split()) for p in paras)


def load_language(lang: str) -> dict:
    base = CONTENT / lang
    book = tomllib.loads((base / "book.toml").read_text("utf-8"))
    ui = tomllib.loads((base / "ui.toml").read_text("utf-8"))
    stories = []
    for path in sorted((base / "stories").glob("*.md")):
        if not path.stem.isdigit():
            continue
        meta, paras = read_md(path)
        if not meta.get("title"):
            raise SystemExit(f"{path}: нет заголовка (title:)")
        if not paras:
            raise SystemExit(f"{path}: нет текста")
        stories.append({"n": int(path.stem), "slug": str(int(path.stem)), "file": path, "title": meta["title"],
                        "signature": meta.get("signature", ""), "paras": paras, "words": count_words(paras)})
    stories.sort(key=lambda s: s["n"])
    # адрес истории — по её названию на этом языке; номер остаётся внутренним ключом (slug)
    used = set(RESERVED_PATHS)
    for s in stories:
        path = slugify(s["title"], lang)
        if not path or path.isdigit() or path in used:
            path = f"{path}-{s['n']}".strip("-")
        used.add(path)
        s["path"] = path
    meta, paras = read_md(base / "epilogue.md")
    epilogue = {"slug": "epilogue", "file": base / "epilogue.md", "title": meta.get("title") or ui["epilogue"],
                "signature": meta.get("signature", ""), "paras": paras, "words": count_words(paras)}
    wpm = ui.get("words_per_minute", 180)
    for s in stories + [epilogue]:
        s["minutes"] = max(1, round(s["words"] / wpm))
    return {"code": lang, "book": book, "ui": ui, "stories": stories, "epilogue": epilogue}


# ---------------------------------------------------------------- картинки

def file_digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()[:16]


@functools.lru_cache(maxsize=64)
def og_font(size: int, weight: int = 700) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(OG_FONT), size)
    try:
        font.set_variation_by_axes([weight])
    except Exception:  # шрифт без осей — оставляем как есть
        pass
    return font


def wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        trial = f"{cur} {w}".strip()
        if not cur or draw.textlength(trial, font=font) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_text(draw, text, width, max_lines, sizes, weight=700):
    for size in sizes:
        font = og_font(size, weight)
        lines = wrap(draw, text, font, width)
        if len(lines) <= max_lines and all(draw.textlength(l, font=font) <= width for l in lines):
            return font, lines, size
    font = og_font(sizes[-1], weight)
    lines = wrap(draw, text, font, width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" ,.;:") + "…"
    return font, lines, sizes[-1]


def draw_lines(draw, x, y, lines, font, fill, leading):
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += leading
    return y


def make_og_story(src: Path, kicker: str, title: str, footer: str) -> Image.Image:
    """Превью ссылки 1200×630: текст слева, иллюстрация справа."""
    canvas = Image.new("RGB", (OG_W, OG_H), WHITE)
    art_w = 504
    art = ImageOps.fit(Image.open(src).convert("RGB"), (art_w, OG_H), Image.LANCZOS, centering=(0.5, 0.45))
    canvas.paste(art, (OG_W - art_w, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 13, OG_H), fill=RED)
    x, width = 70, OG_W - art_w - 70 - 52
    brand, _, rest = kicker.partition(" · ")
    k_font = og_font(30, 700)
    draw.text((x, 62), brand.upper(), font=k_font, fill=RED)
    if rest:
        bx = x + draw.textlength(brand.upper(), font=k_font)
        draw.text((bx, 62), "  ·  " + rest, font=og_font(30, 400), fill=MUTED)
    f_font = og_font(26, 400)
    f_lines = wrap(draw, footer, f_font, width)[:2]
    f_top = OG_H - 58 - 34 * len(f_lines)
    draw.line((x, f_top - 26, x + 64, f_top - 26), fill=RED, width=4)
    draw_lines(draw, x, f_top, f_lines, f_font, MUTED, 34)
    t_font, t_lines, size = fit_text(draw, title, width, 5, [68, 64, 60, 56, 52, 48, 44, 40], 700)
    leading = round(size * 1.14)
    area_top, area_bottom = 124, f_top - 50
    y = area_top + max(0, (area_bottom - area_top - leading * len(t_lines)) // 2) - round(size * 0.1)
    draw_lines(draw, x, y, t_lines, t_font, INK, leading)
    return canvas


def make_og_home(cover: Path, title: str, subtitle: str, line3: str, button: str) -> Image.Image:
    canvas = Image.new("RGB", (OG_W, OG_H), WHITE)
    cov = Image.open(cover).convert("RGB")
    ch = OG_H - 2 * 44
    cw = round(cov.width * ch / cov.height)
    cov = cov.resize((cw, ch), Image.LANCZOS)
    cx = OG_W - cw - 70
    shadow = Image.new("RGBA", (cw + 40, ch + 40), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rectangle((20, 20, cw + 20, ch + 20), fill=(0, 0, 0, 70))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    canvas.paste(shadow, (cx - 14, 44 - 8), shadow)
    canvas.paste(cov, (cx, 44))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 13, OG_H), fill=RED)
    x, width = 70, cx - 70 - 56
    t_font, t_lines, size = fit_text(draw, title.upper(), width, 1, [132, 120, 110, 100, 90], 700)
    y = 70
    draw.text((x - 4, y), t_lines[0], font=t_font, fill=RED)
    y += round(size * 1.08)
    s_font, s_lines, s_size = fit_text(draw, subtitle, width, 3, [46, 42, 38, 34], 400)
    y = draw_lines(draw, x, y + 6, s_lines, s_font, INK, round(s_size * 1.2))
    draw.text((x, y + 22), line3, font=og_font(32, 400), fill=MUTED)
    b_font = og_font(32, 700)
    bw = draw.textlength(button, font=b_font) + 64
    by = OG_H - 70 - 66
    draw.rounded_rectangle((x, by, x + bw, by + 66), radius=33, fill=RED)
    draw.text((x + 32, by + 13), button, font=b_font, fill=WHITE)
    return canvas


def make_og_cover(cover: Path) -> Image.Image:
    """Превью корня сайта: одна обложка по центру на светлом фоне.
    Обложка целиком видна и в квадратной миниатюре, которую делают некоторые мессенджеры."""
    canvas = Image.new("RGB", (OG_W, OG_H), (240, 240, 243))
    cov = Image.open(cover).convert("RGB")
    margin = 34
    ch = OG_H - 2 * margin
    cw = round(cov.width * ch / cov.height)
    cov = cov.resize((cw, ch), Image.LANCZOS)
    x = (OG_W - cw) // 2
    shadow = Image.new("RGBA", (cw + 80, ch + 80), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rectangle((40, 40, cw + 40, ch + 40), fill=(0, 0, 0, 80))
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    canvas.paste(shadow, (x - 40, margin - 32), shadow)
    canvas.paste(cov, (x, margin))
    return canvas


def draw_icon(size: int, maskable: bool = False) -> Image.Image:
    """Иконка сайта: красный квадрат, белая табличка остановки, маршрутка."""
    S = size * 4  # рисуем крупно и уменьшаем — так края сглаживаются
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = S / 64
    if maskable:  # для Android: фон на весь квадрат, рисунок в безопасной зоне
        d.rectangle((0, 0, S, S), fill=RED)
        pad, k = 9 * u, 46 / 64
    else:
        d.rounded_rectangle((0, 0, S - 1, S - 1), radius=14 * u, fill=RED)
        pad, k = 0, 1

    def P(x, y):
        return (pad + x * u * k, pad + y * u * k)

    d.rounded_rectangle((*P(11, 11), *P(53, 53)), radius=6 * u * k, fill=WHITE)
    d.polygon([P(17, 27), P(20, 24), P(40.5, 24), P(43.1, 25.5), P(46.7, 31.7), P(47, 33), P(47, 39), P(45, 41),
               P(19, 41), P(17, 39)], fill=RED)
    for win in ([P(20, 27), P(26, 27), P(26, 32), P(20, 32)], [P(28, 27), P(34, 27), P(34, 32), P(28, 32)],
                [P(36, 27), P(40.6, 27), P(43.5, 32), P(36, 32)]):
        d.polygon(win, fill=WHITE)
    for cx in (23, 40):
        c, r, ring = P(cx, 41), 3.2 * u * k, 1.6 * u * k
        d.ellipse((c[0] - r - ring, c[1] - r - ring, c[0] + r + ring, c[1] + r + ring), fill=WHITE)
        d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=RED)
    return img.resize((size, size), Image.LANCZOS)


class Images:
    """Создаёт картинки (с кэшем в .cache/img) и кладёт их в готовый сайт."""

    def __init__(self, out: Path, prefix: str, force: bool = False):
        self.out, self.prefix, self.force = out, prefix, force
        self.made = self.reused = 0
        self.sizes: dict[str, tuple[int, int]] = {}
        self.digests: dict[str, str] = {}
        self.used: set[str] = set()
        CACHE.mkdir(parents=True, exist_ok=True)

    def prune(self) -> None:
        """Удаляет из кэша картинки, которые больше не нужны."""
        for f in CACHE.iterdir():
            if f.is_file() and f.name not in self.used:
                f.unlink()

    def _emit(self, rel: str, key: str, make) -> str:
        ext = Path(rel).suffix.lower()
        cached = CACHE / f"{hashlib.sha1(key.encode()).hexdigest()[:24]}{ext}"
        self.used.add(cached.name)
        if self.force or not cached.exists():
            img: Image.Image = make()
            buf = io.BytesIO()
            if ext == ".webp":
                img.save(buf, "WEBP", quality=80, method=6)
            elif ext == ".jpg":
                img.convert("RGB").save(buf, "JPEG", quality=84, optimize=True, progressive=True)
            elif ext == ".png":
                img.save(buf, "PNG", optimize=True)
            elif ext == ".ico":
                img.save(buf, "ICO", sizes=[(16, 16), (32, 32), (48, 48)])
            cached.write_bytes(buf.getvalue())
            self.made += 1
        else:
            self.reused += 1
        dst = self.out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, dst)
        self.digests[rel] = hashlib.sha1(cached.read_bytes()).hexdigest()[:8]
        if ext in (".webp", ".jpg", ".png"):
            with Image.open(dst) as im:
                self.sizes[rel] = im.size
        return self.prefix + "/" + rel

    def resized(self, src: Path, rel: str, width: int) -> str:
        def make():
            im = Image.open(src).convert("RGB")
            if im.width > width:
                im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
            return im
        return self._emit(rel, f"{IMAGE_VERSION}|resize|{file_digest(src)}|{width}|{rel}", make)

    def generated(self, rel: str, key_parts: list, make) -> str:
        key = f"{IMAGE_VERSION}|" + "|".join(str(p) for p in key_parts) + f"|{rel}"
        return self._emit(rel, key, make)

    def versioned(self, url: str) -> str:
        """Адрес с ?v=… — чтобы мессенджеры перечитали картинку, если она изменилась."""
        rel = url[len(self.prefix) + 1:]
        return f"{url}?v={self.digests[rel]}"


# ---------------------------------------------------------------- вспомогательное

def git_dates() -> dict[str, str]:
    """Дата последнего коммита для каждого файла (ГГГГ-ММ-ДД)."""
    try:
        out = subprocess.run(["git", "log", "--format=@%cs", "--name-only"], cwd=ROOT, capture_output=True,
                             text=True, encoding="utf-8", check=True).stdout
    except Exception:
        return {}
    dates, cur = {}, None
    for line in out.splitlines():
        if line.startswith("@"):
            cur = line[1:]
        elif line.strip() and cur:
            dates.setdefault(line.strip(), cur)
    return dates


def fmt(s: str, **kw) -> str:
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def jsonld(data) -> Markup:
    return Markup(json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))


def short_hash(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:10]


JS_STRINGS = ["link_copied", "resume_note", "from_start", "read_mark", "continue_reading", "close"]


# ---------------------------------------------------------------- сборка

def build(out: Path, force_images: bool = False) -> None:
    cfg = tomllib.loads((ROOT / "site.toml").read_text("utf-8"))
    base_url = cfg["base_url"].rstrip("/")
    prefix = urlsplit(base_url).path.rstrip("/")  # «/repo», если сайт живёт не в корне домена
    origin = base_url[: len(base_url) - len(prefix)] if prefix else base_url
    langs = cfg["languages"]
    today = dt.date.today().isoformat()
    dates = git_dates()
    gc = (cfg.get("analytics", {}).get("goatcounter") or "").strip()
    gc_endpoint = gc if "://" in gc else (f"https://{gc}.goatcounter.com/count" if gc else "")
    this_script = file_digest(Path(__file__))

    def changed(*paths: Path) -> str:
        found = [dates.get(p.relative_to(ROOT).as_posix()) for p in paths]
        found = [d for d in found if d]
        return max(found) if found else today

    data = {lang: load_language(lang) for lang in langs}
    numbers = [s["n"] for s in data[langs[0]]["stories"]]
    for lang in langs:
        if [s["n"] for s in data[lang]["stories"]] != numbers:
            raise SystemExit(f"Набор историй в content/{lang} отличается от content/{langs[0]}")

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    imgs = Images(out, prefix, force=force_images)

    def u(path: str) -> str:
        return prefix + path

    def absu(url: str) -> str:
        return origin + url

    # ---- стили, скрипт, шрифты, иконки
    shutil.copytree(STATIC / "fonts", out / "fonts")
    css = (STATIC / "css" / "fonts.css").read_text("utf-8") + "\n" + (STATIC / "css" / "style.css").read_text("utf-8")
    css = css.replace("url(/fonts/", f"url({prefix}/fonts/")
    js = (STATIC / "js" / "reader.js").read_text("utf-8")
    (out / "assets").mkdir()
    css_name = f"assets/app.{short_hash(css.encode())}.css"
    js_name = f"assets/app.{short_hash(js.encode())}.js"
    (out / css_name).write_text(css, "utf-8", newline="\n")
    (out / js_name).write_text(js, "utf-8", newline="\n")
    shutil.copyfile(STATIC / "favicon.svg", out / "favicon.svg")
    imgs.generated("apple-touch-icon.png", [this_script, 180], lambda: draw_icon(180).convert("RGB"))
    imgs.generated("icon-192.png", [this_script, 192], lambda: draw_icon(192))
    imgs.generated("icon-512.png", [this_script, 512], lambda: draw_icon(512))
    imgs.generated("icon-maskable-512.png", [this_script, "m512"], lambda: draw_icon(512, maskable=True))
    imgs.generated("favicon.ico", [this_script, "ico"], lambda: draw_icon(48))

    # ---- иллюстрации (общие для всех языков)
    def art(src: Path, stem: str, widths=(240, 480, 960)) -> dict:
        if not src.exists():
            raise SystemExit(f"Нет картинки {src}")
        res = {"src": src}
        for w in widths:
            res[f"w{w}"] = imgs.resized(src, f"img/{stem}-{w}.webp", w)
        res["size"] = imgs.sizes[f"img/{stem}-{widths[-1]}.webp"]
        res["ar"] = round(res["size"][0] / res["size"][1], 4)
        return res

    story_img = {n: art(IMAGES / "stories" / f"{n:02d}.jpg", f"s/{n:02d}") for n in numbers}
    epi_img = art(IMAGES / "epilogue.jpg", "epilogue")
    cover_img = {lang: art(IMAGES / f"cover-{lang}.jpg", f"cover-{lang}", (320, 640)) for lang in langs}
    cc_badge = imgs.resized(IMAGES / "cc-by.png", "img/cc-by.png", 264)  # значок лицензии из книги, 88×31 на экране

    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True, undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["typo"] = typograph
    env.globals.update(u=u, fmt=fmt, icon=icon, FONTS=FONTS, THEMES=THEMES, cfg=cfg, gc_endpoint=gc_endpoint,
                       css_url=u("/" + css_name), js_url=u("/" + js_name), langs=langs, data=data,
                       total=len(numbers), prefix=prefix, cc_badge=cc_badge)

    story_paths = {lang: {s["slug"]: s["path"] for s in data[lang]["stories"]} for lang in langs}

    def page_url(lang: str, slug: str) -> str:
        if slug == "home":
            return u(f"/{lang}/")
        return u(f"/{lang}/{story_paths[lang].get(slug, slug)}/")

    root_url = u("/")

    def lang_links(slug: str, current: str | None) -> list[dict]:
        return [{"lang": l, "href": page_url(l, slug), "abs": absu(page_url(l, slug)), "hreflang": data[l]["ui"]["hreflang"],
                 "name": data[l]["ui"]["lang_name"], "short": data[l]["ui"]["lang_short"], "current": l == current}
                for l in langs]

    def alternates(slug: str) -> list[dict]:
        alts = [{"hreflang": x["hreflang"], "href": x["abs"]} for x in lang_links(slug, None)]
        return alts + [{"hreflang": "x-default", "href": absu(root_url)}]

    def write(url: str, template: str, ctx: dict) -> None:
        rel = url[len(prefix):].lstrip("/")
        dst = out / rel / "index.html" if not rel.endswith(".html") else out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(env.get_template(template).render(**ctx), "utf-8", newline="\n")

    sitemap: list[dict] = []
    redirects = 0

    for lang in langs:
        L = data[lang]
        ui, book, stories, epilogue = L["ui"], L["book"], L["stories"], L["epilogue"]
        brand, og_footer = book["title"], book["subtitle"]
        js_ui = {k: ui[k] for k in JS_STRINGS}

        # последовательность страниц: главная → истории → эпилог → о книге
        seq = [{"slug": "home", "label": ui["home"], "title": book["title"], "url": page_url(lang, "home"), "thumb": None}]
        for s in stories:
            seq.append({"slug": s["slug"], "label": fmt(ui["story_n"], n=s["n"]), "title": s["title"],
                        "url": page_url(lang, s["slug"]), "thumb": story_img[s["n"]]["w240"]})
        seq.append({"slug": "epilogue", "label": ui["epilogue"], "title": epilogue["title"],
                    "url": page_url(lang, "epilogue"), "thumb": epi_img["w240"]})
        seq.append({"slug": "about", "label": ui["about"], "title": book["title"], "url": page_url(lang, "about"),
                    "thumb": None})
        pos = {item["slug"]: i for i, item in enumerate(seq)}

        def neighbours(slug):
            i = pos[slug]
            return (seq[i - 1] if i > 0 else None), (seq[i + 1] if i + 1 < len(seq) else None)

        toc = [{"n": s["n"], "slug": s["slug"], "title": s["title"], "url": page_url(lang, s["slug"]),
                "minutes": s["minutes"], "img": story_img[s["n"]]} for s in stories]

        def mkpage(slug, **kw):
            url = page_url(lang, slug)
            prev, nxt = neighbours(slug)
            p = dict(slug=slug, url=url, canonical=absu(url), alternates=alternates(slug),
                     langlinks=lang_links(slug, lang), prev=prev, next=nxt, og_type="article")
            p.update(kw)
            p.setdefault("og_title", p["title"])
            return p

        common = dict(lang=lang, html_lang=ui["hreflang"], ui=ui, book=book, toc=toc, js_ui=js_ui,
                      home_url=page_url(lang, "home"), about_url=page_url(lang, "about"),
                      epilogue_url=page_url(lang, "epilogue"), epilogue=epilogue, epi_img=epi_img)

        og_home = absu(imgs.versioned(imgs.generated(
            f"img/og/{lang}/home.jpg",
            [file_digest(cover_img[lang]["src"]), book["title"], book["subtitle"], book["author"], book["count_label"],
             ui["start_reading"], this_script],
            lambda: make_og_home(cover_img[lang]["src"], book["title"], book["subtitle"],
                                 f'{book["author"]} · {book["count_label"]}', ui["start_reading"]))))

        home_abs = absu(page_url(lang, "home"))
        book_id = home_abs + "#book"
        book_ld = {"@type": "Book", "@id": book_id, "name": book["title"], "url": home_abs, "inLanguage": ui["hreflang"],
                   "author": {"@type": "Person", "name": book["author"]},
                   "illustrator": {"@type": "Person", "name": book["author"]},
                   "datePublished": "2023", "bookFormat": "https://schema.org/EBook", "isAccessibleForFree": True,
                   "image": absu(cover_img[lang]["w640"]), "description": book["description"],
                   "audience": {"@type": "PeopleAudience", "suggestedMinAge": 18}}
        if book.get("title_translation"):
            book_ld["alternateName"] = book["title_translation"]
        if lang == "ru":
            book_ld["workTranslation"] = [{"@id": absu(page_url(l, "home")) + "#book"} for l in langs if l != "ru"]
        elif "ru" in langs:
            book_ld["translationOfWork"] = {"@id": absu(page_url("ru", "home")) + "#book"}

        # ---- главная языка
        ld = {"@context": "https://schema.org", "@graph": [
            {"@type": "WebSite", "@id": absu(root_url) + "#website", "url": absu(root_url), "name": brand,
             "inLanguage": [data[l]["ui"]["hreflang"] for l in langs]},
            dict(book_ld, hasPart=[{"@type": "Chapter", "position": s["n"], "name": s["title"],
                                    "url": absu(page_url(lang, s["slug"]))} for s in stories])]}
        page = mkpage("home", kind="home", title=book["home_title"], description=book["description"], og_type="book",
                      og_image=og_home, og_image_alt=book["home_title"], jsonld=jsonld(ld), cover=cover_img[lang])
        write(page["url"], "home.html", dict(common, page=page))
        sitemap.append({"page": page, "lastmod": changed(CONTENT / lang / "book.toml"), "images": [absu(cover_img[lang]["w640"])]})

        # ---- истории
        for s in stories:
            n = s["n"]
            kicker = fmt(ui["story_n"], n=n)
            og = absu(imgs.versioned(imgs.generated(
                f"img/og/{lang}/{n:02d}.jpg",
                [file_digest(story_img[n]["src"]), brand, kicker, s["title"], og_footer, this_script],
                lambda s=s, kicker=kicker: make_og_story(story_img[s["n"]]["src"], f"{brand} · {kicker}", s["title"], og_footer))))
            url = page_url(lang, s["slug"])
            desc = plain_excerpt(s["paras"])
            ld = {"@context": "https://schema.org", "@graph": [
                {"@type": "Chapter", "@id": absu(url) + "#chapter", "name": s["title"], "url": absu(url), "position": n,
                 "inLanguage": ui["hreflang"], "description": desc, "image": absu(story_img[n]["w960"]),
                 "isAccessibleForFree": True,
                 "isPartOf": {"@type": "Book", "@id": book_id, "name": book["title"], "url": home_abs,
                              "author": {"@type": "Person", "name": book["author"]}}},
                {"@type": "BreadcrumbList", "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": book["title"], "item": home_abs},
                    {"@type": "ListItem", "position": 2, "name": s["title"], "item": absu(url)}]}]}
            page = mkpage(s["slug"], kind="story", n=n, title=f'{s["title"]} — {brand}', og_title=s["title"],
                          description=desc, og_image=og, og_image_alt=f'{kicker}. {s["title"]}', jsonld=jsonld(ld),
                          story=s, kicker=kicker, img=story_img[n],
                          img_alt=fmt(ui["illustration_alt"], title=s["title"]))
            write(url, "story.html", dict(common, page=page))
            sitemap.append({"page": page, "lastmod": changed(s["file"], story_img[n]["src"]),
                            "images": [absu(story_img[n]["w960"])]})
            # короткий адрес с номером (/ru/7/) перенаправляет на адрес с названием
            write(u(f"/{lang}/{n}/"), "redirect.html",
                  dict(html_lang=ui["hreflang"], title=s["title"], target=url, target_abs=absu(url)))
            redirects += 1

        # ---- эпилог
        og = absu(imgs.versioned(imgs.generated(
            f"img/og/{lang}/epilogue.jpg", [file_digest(epi_img["src"]), brand, epilogue["title"], og_footer, this_script],
            lambda: make_og_story(epi_img["src"], brand, epilogue["title"], og_footer))))
        url = page_url(lang, "epilogue")
        ld = {"@context": "https://schema.org", "@type": "Chapter", "name": epilogue["title"], "url": absu(url),
              "inLanguage": ui["hreflang"], "isPartOf": {"@type": "Book", "@id": book_id, "name": book["title"]}}
        page = mkpage("epilogue", kind="epilogue", title=f'{epilogue["title"]} — {brand}', og_title=f'{brand}. {epilogue["title"]}',
                      description=plain_excerpt(epilogue["paras"]), og_image=og, og_image_alt=epilogue["title"],
                      jsonld=jsonld(ld), story=epilogue, kicker=brand, img=epi_img,
                      img_alt=fmt(ui["illustration_alt"], title=epilogue["title"]))
        write(url, "story.html", dict(common, page=page))
        sitemap.append({"page": page, "lastmod": changed(epilogue["file"]), "images": [absu(epi_img["w960"])]})

        # ---- о книге
        page = mkpage("about", kind="about", title=f'{ui["about"]} — {brand}', og_type="website",
                      description=book["description"], og_image=og_home, og_image_alt=book["home_title"],
                      jsonld=jsonld({"@context": "https://schema.org", **book_ld}), cover=cover_img[lang])
        write(page["url"], "about.html", dict(common, page=page))
        sitemap.append({"page": page, "lastmod": changed(CONTENT / lang / "book.toml"), "images": []})

    # ---- корень сайта: выбор языка
    root_lang = "ru" if "ru" in langs else langs[0]
    R = data[root_lang]
    titles = list(dict.fromkeys(data[l]["book"]["title"] for l in langs))
    root_title = " · ".join(titles)
    # в превью ссылки на корень — только русская обложка и русское название
    og_root = absu(imgs.versioned(imgs.generated(
        "img/og/root.jpg", [file_digest(cover_img[root_lang]["src"]), this_script],
        lambda: make_og_cover(cover_img[root_lang]["src"]))))
    site_ld = {"@context": "https://schema.org", "@type": "WebSite", "@id": absu(root_url) + "#website",
               "url": absu(root_url), "name": R["book"]["title"],
               "inLanguage": [data[l]["ui"]["hreflang"] for l in langs]}
    if len(titles) > 1:
        site_ld["alternateName"] = [t for t in titles if t != R["book"]["title"]]
    page = dict(kind="root", slug="root", url=root_url, canonical=absu(root_url), alternates=alternates("home"),
                langlinks=lang_links("home", None), prev=None, next=None,
                title=f"{root_title} — " + " / ".join(data[l]["book"]["count_label"] for l in langs),
                og_title=R["book"]["home_title"], description=R["book"]["description"], og_type="website",
                og_image=og_root, og_image_alt=R["ui"]["cover_alt"], jsonld=jsonld(site_ld))
    root_ctx = dict(lang=root_lang, html_lang=R["ui"]["hreflang"], ui=R["ui"], book=R["book"], toc=[], js_ui={},
                    home_url=root_url, about_url="", epilogue_url="", covers=cover_img,
                    lang_homes={l: page_url(l, "home") for l in langs})
    write(root_url, "root.html", dict(root_ctx, page=page))
    sitemap.insert(0, {"page": page, "lastmod": max([e["lastmod"] for e in sitemap] or [today]), "images": []})

    # ---- страница 404 (GitHub Pages показывает её для любого несуществующего адреса)
    page404 = dict(page, kind="404", slug="404", url=u("/404.html"), canonical="", alternates=[], jsonld="",
                   title=" / ".join(data[l]["ui"]["not_found_title"] for l in langs))
    write(u("/404.html"), "404.html", dict(root_ctx, page=page404))

    # ---- sitemap.xml, robots.txt, manifest
    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml"'
          ' xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
    for e in sitemap:
        p = e["page"]
        sm.append(f"<url><loc>{html.escape(p['canonical'])}</loc><lastmod>{e['lastmod']}</lastmod>")
        for a in p["alternates"]:
            sm.append(f'  <xhtml:link rel="alternate" hreflang="{a["hreflang"]}" href="{html.escape(a["href"])}"/>')
        for im in e["images"]:
            sm.append(f"  <image:image><image:loc>{html.escape(im)}</image:loc></image:image>")
        sm.append("</url>")
    sm.append("</urlset>")
    (out / "sitemap.xml").write_text("\n".join(sm) + "\n", "utf-8", newline="\n")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {absu(u('/sitemap.xml'))}\n", "utf-8", newline="\n")
    manifest = {"name": f'{R["book"]["title"]} — {R["book"]["subtitle"]}', "short_name": R["book"]["title"],
                "lang": R["ui"]["hreflang"], "start_url": root_url, "scope": root_url, "display": "standalone",
                "background_color": "#ffffff", "theme_color": "#ec193c", "description": R["book"]["description"],
                "icons": [{"src": u("/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                          {"src": u("/icon-512.png"), "sizes": "512x512", "type": "image/png"},
                          {"src": u("/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]}
    (out / "manifest.webmanifest").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8", newline="\n")
    (out / ".nojekyll").write_text("", "utf-8")
    imgs.prune()

    pages = sum(1 for _ in out.rglob("*.html")) - redirects
    print(f"Готово: {pages} HTML-страниц и {redirects} перенаправлений со старых адресов; "
          f"картинок создано {imgs.made}, взято из кэша {imgs.reused} → {out}")


def serve(out: Path, port: int) -> None:
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(out), **kw)

        def send_error(self, code, message=None, explain=None):
            page = out / "404.html"
            if code == 404 and page.exists():  # как на GitHub Pages
                body = page.read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                super().send_error(code, message, explain)

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    with Server(("127.0.0.1", port), Handler) as httpd:
        print(f"Сайт: http://localhost:{port}/  (остановить — Ctrl+C)")
        httpd.serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description="Сборка сайта книги «Аялдама»")
    ap.add_argument("--out", default=str(ROOT / "_site"), help="папка для готового сайта (по умолчанию _site)")
    ap.add_argument("--force-images", action="store_true", help="пересоздать все картинки, не глядя в кэш")
    ap.add_argument("--serve", action="store_true", help="после сборки запустить локальный сервер")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out = Path(args.out).resolve()
    build(out, force_images=args.force_images)
    if args.serve:
        serve(out, args.port)


if __name__ == "__main__":
    main()
