#!/usr/bin/env python3
"""
Polish Editorial & TTS Normalization Guard (`pl_editorial.py`).

Fixes Edge-TTS (`pl-PL-MarekNeural` / `pl-PL-ZofiaNeural`) mis-declensions and
pronunciation artifacts observed on live `rozsadny_portfel_pl` uploads:
  1. Bare small cardinal digits (`5`..`20`) before Polish plural noun phrases
     being mis-read as compound prefixes (`7 cichych pożeraczy` -> `siedmio...`,
     `6 codziennych zakupów` -> `sześciu...`).
  2. Thousands-separated integers (`10 000 zł`) being mis-parsed as `100 000`
     or slurred with `zł`.
  3. Abbreviated `zł` being clipped by neural TTS -> expanded to proper Polish
     declension (`złoty` / `złote` / `złotych`) ONLY in TTS input while keeping
     clean `zł` display symbols in subtitles/SRT.
"""

from __future__ import annotations

import re
from typing import Any

# Cardinal words (nominative/accusative non-virile) for 5..20.
# Numbers 2..4 vary by gender (dwa/dwie/dwóch, trzy/trzech, cztery/czterech),
# so we only auto-expand 5..20 where nominative/accusative non-virile is invariant.
_PL_CARDINAL_NON_VIRILE: dict[int, str] = {
    5: "pięć",
    6: "sześć",
    7: "siedem",
    8: "osiem",
    9: "dziewięć",
    10: "dziesięć",
    11: "jedenaście",
    12: "dwanaście",
    13: "trzynaście",
    14: "czternaście",
    15: "piętnaście",
    16: "szesnaście",
    17: "siedemnaście",
    18: "osiemnaście",
    19: "dziewiętnaście",
    20: "dwadzieścia",
}

# Prepositions that govern genitive/dative/locative/instrumental cases where
# `pięć/sześć/siedem` would be ungrammatical (e.g. "od 5 do 10 lat" -> "od pięciu do dziesięciu").
_PL_OBLIQUE_PREPOSITIONS = {
    "od",
    "do",
    "z",
    "ze",
    "bez",
    "dla",
    "u",
    "według",
    "wokół",
    "obok",
    "po",
    "przy",
    "w",
    "we",
    "o",
    "przed",
    "nad",
    "pod",
    "między",
    "pomiędzy",
    "za",
    "około",
    "ponad",
    "poniżej",
    "powyżej",
    "prawie",
    "blisko",
    "przynajmniej",
    "co",  # e.g. "co 5 minut" -> often genitive/accusative, skip to be safe
    "tych",
    "tamtych",
    "naszych",
    "waszych",
    "wszystkich",
    "usunięciu",
    "eliminacji",
    "wyeliminowaniu",
}

# Measurement units / currency / abbreviations that should NOT trigger cardinal expansion
_PL_UNIT_TOKENS = {
    "zł",
    "pln",
    "eur",
    "usd",
    "kwh",
    "wh",
    "kw",
    "w",
    "m",
    "cm",
    "mm",
    "km",
    "l",
    "ml",
    "kg",
    "g",
    "s",
    "ms",
    "h",
    "min",
    "proc",
    "procent",
    "tys",
    "mln",
    "mld",
    "stopni",
    "st",
}

# Masculine-personal (virile) plural nouns where Polish requires `pięciu/sześciu/siedmiu`
_PL_VIRILE_NOUNS = {
    "polaków",
    "mężczyzn",
    "chłopców",
    "serwisantów",
    "pracowników",
    "klientów",
    "kierowców",
    "lekarzy",
    "ekspertów",
    "specjalistów",
    "sąsiadów",
    "lokatorów",
    "mieszkańców",
    "konsumentów",
    "kupujących",
    "użytkowników",
    "właścicieli",
    "najemców",
    "dostawców",
    "sprzedawców",
    "fachowców",
    "elektryków",
    "hydraulików",
    "ludzi",
}

_PL_WORD_RE = re.compile(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+")


def _polish_zloty_form(num_str: str) -> str:
    """Return proper Polish declension of `zł` for an integer/decimal string."""
    cleaned = re.sub(r"\s+", "", num_str).replace(",", ".")
    if "." in cleaned:
        return "złotego"
    try:
        n = abs(int(cleaned))
    except ValueError:
        return "złotych"
    if n == 1:
        return "złoty"
    if 12 <= (n % 100) <= 14:
        return "złotych"
    if (n % 10) in (2, 3, 4):
        return "złote"
    return "złotych"


def prepare_pl_tts_text(text: str) -> tuple[str, list[tuple[str, str]], list[str]]:
    """
    Prepare Polish narration text for Edge-TTS (`pl-PL-MarekNeural` / `ZofiaNeural`).

    Returns `(tts_text, restore_pairs, applied_notes)`:
      - `tts_text`: normalized Polish string sent to Edge-TTS.
      - `restore_pairs`: list of `(display_token, tts_token)` for subtitle restoration.
      - `applied_notes`: diagnostic strings of transformations performed.
    """
    if not text:
        return "", [], []

    out = str(text)
    restore_pairs: list[tuple[str, str]] = []
    notes: list[str] = []

    # 1. Compact thousands-spaced numbers (`10 000`, `1 500`, `30 000`) so Edge-TTS
    #    never splits `10 000` into separate tokens or misreads as `100 000`.
    def _compact_thousands(m: re.Match[str]) -> str:
        raw = m.group(0)
        compact = re.sub(r"\s+", "", raw)
        if raw != compact:
            restore_pairs.append((raw, compact))
            notes.append(f"thousands:{raw}->{compact}")
        return compact

    out = re.sub(r"\b\d{1,3}(?:\s+\d{3})+\b", _compact_thousands, out)

    # 2. Expand abbreviated `zł` after numbers to full Polish declension (`złoty/złote/złotych`)
    #    to stop Edge-TTS from clipping `zł`.
    def _expand_zl(m: re.Match[str]) -> str:
        num = m.group(1)
        form = _polish_zloty_form(num)
        orig = m.group(0)
        repl = f"{num} {form}"
        restore_pairs.append((f"{num} zł", repl))
        notes.append(f"currency:{orig}->{repl}")
        return repl

    out = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*zł\b", _expand_zl, out, flags=re.IGNORECASE)

    # 3. Expand bare small cardinal digits (5..20) before non-virile Polish plural phrases
    #    to explicit Polish words (`7 cichych pożeraczy` -> `siedem cichych pożeraczy`),
    #    preventing Edge-TTS from reading `siedmio-` or `sześciu`.
    def _expand_small_cardinal(m: re.Match[str]) -> str:
        digit_str = m.group(1)
        next_word = m.group(2)
        num = int(digit_str)
        word_form = _PL_CARDINAL_NON_VIRILE.get(num)
        if not word_form:
            return m.group(0)

        # Skip if followed by unit/abbreviation or virile-masculine noun
        low_next = next_word.lower()
        if low_next in _PL_UNIT_TOKENS or low_next in _PL_VIRILE_NOUNS:
            return m.group(0)

        # Check a small lookahead window (next 3 words) for virile nouns
        after_slice = out[m.end() : m.end() + 45].lower()
        ahead_words = _PL_WORD_RE.findall(after_slice)[:3]
        if any(w in _PL_VIRILE_NOUNS for w in ahead_words):
            return m.group(0)

        # Check preceding character & word: skip ordinals, decimals, ranges, or oblique prepositions
        start_pos = m.start()
        before_char = out[start_pos - 1] if start_pos > 0 else ""
        if before_char in (".", ",", "-", "–", "—", ":", "/"):
            return m.group(0)
        before_slice = out[max(0, start_pos - 28) : start_pos].strip().lower()
        prev_words = _PL_WORD_RE.findall(before_slice)
        if prev_words and prev_words[-1] in _PL_OBLIQUE_PREPOSITIONS:
            return m.group(0)

        repl = f"{word_form} {next_word}"
        notes.append(f"cardinal:{digit_str} {next_word}->{repl}")
        return repl

    out = re.sub(
        r"\b(5|6|7|8|9|10|11|12|13|14|15|16|17|18|19|20)\s+([a-ząćęłńóśźż]{3,})\b",
        _expand_small_cardinal,
        out,
    )

    # Deduplicate restore_pairs keeping longest tts_token first for safe replacement
    seen: set[tuple[str, str]] = set()
    uniq_pairs: list[tuple[str, str]] = []
    for pair in restore_pairs:
        if pair not in seen:
            seen.add(pair)
            uniq_pairs.append(pair)
    uniq_pairs.sort(key=lambda x: len(x[1]), reverse=True)

    return out, uniq_pairs, notes


def audit_pl_narration_for_tts_hazards(text: str) -> list[str]:
    """
    Detect explicit Polish grammar mistakes or TTS numeral hazards in script text.
    Returns a list of human-readable warning/error strings.
    """
    issues: list[str] = []
    if not text:
        return issues

    # Explicit broken compound prefix `siedmio ` / `sześcio ` written as standalone word
    for m in re.finditer(r"\b(siedmio|sześcio|pięcio|ośmio|dziewięcio)\s+[a-ząćęłńóśźż]+", text, re.IGNORECASE):
        issues.append(
            f"Lỗi biến cách số từ tiếng Ba Lan `{m.group(0)}`: tiền tố `{m.group(1)}-` không đứng độc lập, phải dùng số từ đếm chuẩn (`pięć/sześć/siedem/osiem/dziewięć`)."
        )

    # Explicit `sześciu` / `siedmiu` directly before common non-virile household/finance nouns
    for m in re.finditer(
        r"\b(pięciu|sześciu|siedmiu|ośmiu)\s+(?:[a-ząćęłńóśźż]+\s+)?(zakupów|wydatków|błędów|nawyków|pułapek|pożeraczy|sposobów|zasad)\b",
        text,
        re.IGNORECASE,
    ):
        # Allow if preceded by oblique preposition like `od`, `do`, `z`, `bez`, `po`, `przy`
        before = text[max(0, m.start() - 18) : m.start()].strip().lower()
        prev_words = _PL_WORD_RE.findall(before)
        if prev_words and prev_words[-1] in _PL_OBLIQUE_PREPOSITIONS:
            continue
        issues.append(
            f"Sai giống số từ tiếng Ba Lan `{m.group(0)}`: `{m.group(1)}` là dạng giống người nam (męskoosobowy), không dùng cho danh từ đồ vật/hành vi `{m.group(2)}`."
        )

    return issues
