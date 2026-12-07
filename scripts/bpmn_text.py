"""Измерение и перенос текста по реальным метрикам шрифта.

Раньше ширина текста оценивалась по числу символов, поэтому подписи
упирались в рамку задачи, а аннотации вылезали за пул. Здесь ширина считается
через Pillow (Arial), с безопасным откатом на оценку, если шрифта нет.
"""
from __future__ import annotations

import os

_CACHE = {}
_SCALE = 4  # мерим в увеличенном кегле, чтобы не терять точность


def _font_path(bold: bool) -> str | None:
    candidates = [
        r"C:/Windows/Fonts/arialbd.ttf" if bold else r"C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold
        else "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _font(size: float, bold: bool):
    key = (round(size, 1), bold)
    if key in _CACHE:
        return _CACHE[key]
    font = None
    path = _font_path(bold)
    if path:
        try:
            from PIL import ImageFont
            font = ImageFont.truetype(path, max(4, int(round(size * _SCALE))))
        except Exception:
            font = None
    _CACHE[key] = font
    return font


def text_width(text: str, size: float, bold: bool = False) -> float:
    """Ширина строки в пикселях SVG-координат."""
    if not text:
        return 0.0
    font = _font(size, bold)
    if font is None:
        return len(text) * size * 0.55
    try:
        return font.getlength(text) / _SCALE
    except Exception:
        return len(text) * size * 0.55


def wrap(text, width: float, size: float, bold: bool = False):
    """Перенос по словам; слово длиннее строки режется, а не вылезает за рамку."""
    text = str(text or "").replace("\n", " ").strip()
    if not text:
        return [""]
    lines, cur = [], ""
    for word in text.split():
        candidate = f"{cur} {word}".strip()
        if text_width(candidate, size, bold) <= width:
            cur = candidate
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if text_width(word, size, bold) <= width:
            cur = word
            continue
        chunk = ""
        for ch in word:
            if text_width(chunk + ch, size, bold) <= width:
                chunk += ch
            else:
                if chunk:
                    lines.append(chunk)
                chunk = ch
        cur = chunk
    if cur:
        lines.append(cur)
    return lines or [""]


def longest_word(text: str, size: float, bold: bool = False) -> float:
    words = str(text or "").split() or [""]
    return max(text_width(w, size, bold) for w in words)


def fit_font(text, width: float, height: float, sizes=(11.5, 10.8, 10.0, 9.2, 8.4),
             bold: bool = False, max_lines: int | None = None):
    """Подобрать кегль, при котором текст помещается в рамку.

    Возвращает (size, lines). Если не помещается даже минимальным кеглем,
    возвращает минимальный — валидатор отметит переполнение.
    """
    for size in sizes:
        lines = wrap(text, width, size, bold)
        if max_lines is not None and len(lines) > max_lines:
            continue
        line_h = size * 1.22
        if text_width(max(lines, key=lambda l: text_width(l, size, bold)), size, bold) <= width + 0.5 \
                and len(lines) * line_h <= height + 0.5:
            return size, lines
    size = sizes[-1]
    return size, wrap(text, width, size, bold)


def text_block_size(lines, size: float, bold: bool = False):
    if not lines:
        return 0.0, 0.0
    return (max(text_width(l, size, bold) for l in lines), len(lines) * size * 1.22)
