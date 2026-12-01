from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass


CJK_RE = re.compile(r'[\u4e00-\u9fff]')
ENGLISH_WORD_RE = re.compile(r'\b[A-Za-z][A-Za-z0-9_.\'-]*\b')
FENCE_RE = re.compile(r'^\s*(```|~~~)')
HEADING_RE = re.compile(r'^\s*(#{1,6})\s+(.+?)\s*#*\s*$')
EXPLICIT_EN_MARKER_RE = re.compile(
    r'^\s*(?:#{1,6}\s*|\*{2}|__)?(?:english(?:\s+(?:version|translation|edition|summary|body))?|en\s+version)(?:\*{2}|__)?\s*[:：]?\s*$',
    re.I,
)
EXPLICIT_ZH_MARKER_RE = re.compile(
    r'^\s*(?:#{1,6}\s*|\*{2}|__)?(?:中文版|中文翻译|chinese(?:\s+(?:version|translation|edition))?)(?:\*{2}|__)?\s*[:：]?\s*$',
    re.I,
)
SOURCE_LINK_LINE_RE = re.compile(
    r'\[?原文链接\]?|原文[:：]|source\s*link|original\s*link',
    re.I,
)


@dataclass(frozen=True)
class BilingualSplitResult:
    zh_body: str
    en_body: str
    en_title: str
    was_stacked: bool


def count_cjk_chars(text: str) -> int:
    return len(CJK_RE.findall(text or ''))


def count_english_words(text: str) -> int:
    return len(ENGLISH_WORD_RE.findall(text or ''))


def strip_markdown_code_blocks(text: str) -> str:
    """Remove fenced code blocks and inline code before prose language analysis."""
    lines = []
    fence_token = None
    for line in (text or '').splitlines():
        fence_match = FENCE_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            if fence_token is None:
                fence_token = token
            elif token == fence_token:
                fence_token = None
            continue
        if fence_token is None:
            lines.append(line)
    cleaned = '\n'.join(lines)
    cleaned = re.sub(r'`[^`\n]+`', ' ', cleaned)
    cleaned = re.sub(r'https?://\S+', ' ', cleaned)
    return cleaned


def _strip_source_link_lines(text: str) -> str:
    kept = []
    for line in (text or '').splitlines():
        if SOURCE_LINK_LINE_RE.search(line.strip()):
            continue
        kept.append(line)
    return _trim_trailing_dividers('\n'.join(kept))


def _trim_trailing_dividers(text: str) -> str:
    lines = (text or '').splitlines()
    while lines and (not lines[-1].strip() or re.match(r'^\s*[-*_]{3,}\s*$', lines[-1])):
        lines.pop()
    while lines and (not lines[0].strip() or re.match(r'^\s*[-*_]{3,}\s*$', lines[0])):
        lines.pop(0)
    return '\n'.join(lines).strip()


def _extract_leading_h1(text: str) -> tuple[str, str]:
    lines = (text or '').splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines:
        match = re.match(r'^\s*#\s+(.+?)\s*#*\s*$', lines[0])
        if match:
            title = re.sub(r'\s+', ' ', match.group(1)).strip()
            body = '\n'.join(lines[1:]).strip()
            return title, body
    return '', (text or '').strip()


def _is_sustained_english_prose(text: str, *, min_words: int = 45, min_chars: int = 220) -> bool:
    prose = strip_markdown_code_blocks(text)
    cjk_count = count_cjk_chars(prose)
    en_words = count_english_words(prose)
    ascii_letters = sum(1 for ch in prose if ch.isascii() and ch.isalpha())
    total_alpha = cjk_count + ascii_letters
    if en_words < min_words or ascii_letters < min_chars:
        return False
    if total_alpha == 0:
        return False
    return cjk_count <= 3 or (cjk_count / total_alpha) < 0.02


def _is_sustained_chinese_prose(text: str, *, min_cjk: int = 30) -> bool:
    prose = strip_markdown_code_blocks(text)
    return count_cjk_chars(prose) >= min_cjk


def split_stacked_bilingual_markdown(text: str) -> BilingualSplitResult:
    """
    Detect and separate Markdown where a Chinese article and its full English
    translation are stacked vertically in a single field.
    """
    raw = (text or '').strip()
    if not raw:
        return BilingualSplitResult(zh_body='', en_body='', en_title='', was_stacked=False)

    lines = raw.splitlines()
    in_fence = None
    candidate_boundaries = []

    for idx, line in enumerate(lines):
        fence_match = FENCE_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            if in_fence is None:
                in_fence = token
            elif token == in_fence:
                in_fence = None
            continue
        if in_fence is not None:
            continue

        stripped = line.strip()
        if EXPLICIT_EN_MARKER_RE.match(stripped):
            candidate_boundaries.append((idx, True, True))
            continue

        if re.match(r'^\s*[-*_]{3,}\s*$', stripped):
            candidate_boundaries.append((idx + 1, False, False))
            continue

        heading_match = HEADING_RE.match(stripped)
        if heading_match:
            level = len(heading_match.group(1))
            heading_text = heading_match.group(2)
            if level == 1 and idx > 0 and count_cjk_chars(heading_text) == 0 and count_english_words(heading_text) >= 2:
                candidate_boundaries.append((idx, True, False))
            elif level == 2 and idx > 0 and count_cjk_chars(heading_text) == 0 and count_english_words(heading_text) >= 2:
                candidate_boundaries.append((idx, False, False))

    for split_idx, is_explicit, drop_marker_line in candidate_boundaries:
        before_text = '\n'.join(lines[:split_idx])
        after_start = split_idx + 1 if drop_marker_line else split_idx
        after_text = '\n'.join(lines[after_start:])

        before_clean = _strip_source_link_lines(before_text)
        after_clean = _strip_source_link_lines(after_text)
        if not before_clean or not after_clean:
            continue

        if not _is_sustained_chinese_prose(before_clean):
            continue

        min_words = 20 if is_explicit else 35
        min_chars = 90 if is_explicit else 160
        if _is_sustained_english_prose(after_clean, min_words=min_words, min_chars=min_chars):
            en_title, en_body = _extract_leading_h1(after_clean)
            if not en_body:
                en_body = after_clean
            return BilingualSplitResult(
                zh_body=before_clean,
                en_body=en_body,
                en_title=en_title,
                was_stacked=True,
            )

    return BilingualSplitResult(zh_body=raw, en_body='', en_title='', was_stacked=False)


def clean_english_body_leakage(text: str) -> str:
    """Remove stacked Chinese duplication from an English article body if present."""
    raw = (text or '').strip()
    if not raw:
        return ''

    lines = raw.splitlines()
    in_fence = None
    for idx, line in enumerate(lines):
        fence_match = FENCE_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            if in_fence is None:
                in_fence = token
            elif token == in_fence:
                in_fence = None
            continue
        if in_fence is not None:
            continue

        stripped = line.strip()
        is_explicit_zh = bool(EXPLICIT_ZH_MARKER_RE.match(stripped))
        is_divider_or_zh_h1 = (
            bool(re.match(r'^\s*[-*_]{3,}\s*$', stripped))
            or (bool(HEADING_RE.match(stripped)) and count_cjk_chars(stripped) >= 4)
        )
        if idx > 0 and (is_explicit_zh or is_divider_or_zh_h1):
            before = _trim_trailing_dividers('\n'.join(lines[:idx]))
            after_start = idx + 1 if is_explicit_zh else idx
            after = _trim_trailing_dividers('\n'.join(lines[after_start:]))
            if _is_sustained_english_prose(before, min_words=20, min_chars=90) and _is_sustained_chinese_prose(after):
                return before

    return raw


def extract_json_object(raw_text: str) -> dict | None:
    """
    Extract the first JSON object from an LLM response, tolerating markdown fences
    or short explanatory preamble/postamble text.
    """
    raw = (raw_text or '').strip()
    if not raw:
        return None

    decoder = json.JSONDecoder()
    for match in re.finditer(r'\{', raw):
        start = match.start()
        try:
            obj, _end = decoder.raw_decode(raw[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def looks_like_malformed_json_payload(raw_text: str) -> bool:
    raw = (raw_text or '').strip()
    if not raw:
        return False
    if raw.startswith('{'):
        return True
    if raw.startswith('```') and '{' in raw:
        return True
    return bool(re.search(r'"(?:title_zh|body_zh|title_en|body_en|seo_description_en)"\s*:', raw))


def compute_reading_minutes(text: str, words_per_minute: int = 200) -> int:
    clean = re.sub(r'<[^>]*>', ' ', text or '')
    tokens = re.findall(r'[\u4e00-\u9fff]|\w+', clean)
    minutes = math.ceil(len(tokens) / max(words_per_minute, 1))
    return max(minutes, 1)
