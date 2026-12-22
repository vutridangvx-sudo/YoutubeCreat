#!/usr/bin/env python3
"""
Japanese Editorial Quality & Two-Layer Kana Sanitizer (`ja_editorial.py`)

Provides two production safeguards for Japanese channels (`hokai_keizai_jp`, `map_keizai_jp`, `conflict_osint_jp`):
  1. Two-Layer TTS Kana Sanitizer:
     - Converts error-prone financial/legal Kanji (`証拠金` -> `しょうこきん`), acronyms (`FINMA` -> `フィンマ`),
       and Katakana nakaguro compounds (`クレディ・スイス` -> `クレディスイス`) ONLY for TTS audio synthesis,
       while returning an exact restoration map so burned Telop / `.srt` subtitles preserve crisp original Kanji/Katakana.
  2. Japanese Documentary Editorial Guard (`audit_japanese_editorial_quality`):
     - Foreign Currency -> Japanese Yen (`兆円 / 億円 / 万円 / 円`) conversion check.
     - Post-Hook Historical Detour Gate (`<= 25s` rule: blocks multi-scene 18th/19th-century flashbacks right after Hook).
     - Anti-Translationese Second-Person Pronoun Gate (blocks `あなた` outside direct `「...」` quotes).
     - Dark Data Card & Sequential Law Order Gate (`法則1 -> 法則2 -> 法則3` / `第1の罠 -> 第2の罠 -> 第3の罠` + blocks bright white strobe cards on dark channels).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


_JA_NO_LINE_START_CHARS = frozenset("、。！？!?）」』】〉》ー〜…・っッゃゅょャュョぁぃぅぇぉァィゥェォ")
_JA_PARTICLE_BREAK_AFTER_RE = re.compile(r"(?:[、。！？）」』]|(?:から|まで|けれど|ながら|ても|では|には|とは|へは|[はがをにでとへもやの]))$")


def repair_ja_cue_boundaries(cues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep closing punctuation and tiny orphan sentence-ending tails (`ね。`, `た。`, `ました。`) attached."""
    stage1: list[dict[str, Any]] = []
    for cue in cues:
        current = cue.copy()
        if stage1:
            match = re.match(r"^[、。！？）」』】〉》ー〜…]+", current["text"])
            if match:
                stage1[-1]["text"] += match.group()
                current["text"] = current["text"][match.end():].lstrip()
                if not current["text"]:
                    stage1[-1]["end"] = current["end"]
                    continue
        stage1.append(current)

    out: list[dict[str, Any]] = []
    for cue in stage1:
        current = cue.copy()
        if out:
            prev = out[-1]
            cur_txt = str(current.get("text") or "").strip()
            prev_txt = str(prev.get("text") or "").strip()
            body_only = re.sub(r"[\s、。！？!?「」『』（）【】…―ー〜]", "", cur_txt)
            gap_s = float(current.get("start", 0.0)) - float(prev.get("end", 0.0))
            cur_dur = float(current.get("end", 0.0)) - float(current.get("start", 0.0))
            is_orphan_tail = (
                len(body_only) <= 4
                and gap_s <= 0.32
                and len(prev_txt) + len(cur_txt) <= 40
                and not prev_txt.endswith(("、", "。", "！", "？", "」", "』"))
            )
            if is_orphan_tail:
                prev["text"] = prev_txt + cur_txt
                prev["end"] = current["end"]
                continue
        out.append(current)
    return out


def wrap_ja_telop_two_lines(text: str, max_line_chars: int = 19) -> str:
    """Wrap long Japanese 16:9 telop cleanly into at most 2 balanced lines honoring Kinsoku & bunsetsu."""
    s = (text or "").strip()
    if "\n" in s or len(s) <= max_line_chars:
        return s
    mid = len(s) // 2
    best_idx = -1
    best_score = 10_000
    lo = max(5, mid - 8)
    hi = min(len(s) - 4, mid + 9)
    for idx in range(lo, hi + 1):
        if idx < len(s) and s[idx] in _JA_NO_LINE_START_CHARS:
            continue
        left = s[:idx]
        right = s[idx:]
        if len(left) > max_line_chars + 4 or len(right) > max_line_chars + 5:
            continue
        dist = abs(idx - mid)
        if left.endswith(("、", "。", "！", "？", "」", "』")):
            bonus = -6
        elif _JA_PARTICLE_BREAK_AFTER_RE.search(left):
            # Avoid splitting inside compound particle like から / けれど
            if right.startswith(("ら", "れど", "がら", "も", "は", "て", "で")):
                bonus = 5
            else:
                bonus = -3
        else:
            bonus = 4
        score = dist + bonus
        if score < best_score:
            best_score = score
            best_idx = idx
    if best_idx <= 0:
        best_idx = min(max_line_chars, len(s) - 3)
        while best_idx < len(s) - 1 and s[best_idx] in _JA_NO_LINE_START_CHARS:
            best_idx += 1
    return s[:best_idx] + "\n" + s[best_idx:]

DEFAULT_PRON_JA_PATH = Path(__file__).resolve().parent.parent / "config" / "pronunciation_ja.json"

# Katakana compounds separated by middle dot `・` (e.g. クレディ・スイス, アルケゴス・キャピタル)
_KATAKANA_NAKAGURO_RE = re.compile(r"[\u30A1-\u30FAー]{2,}(?:・[\u30A1-\u30FAー]{2,})+")

# Foreign currency markers without Yen conversion
_FOREIGN_CURRENCY_RE = re.compile(
    r"(?:\d[\d,._]*\s*(?:兆|億|万)?\s*(?:スイスフラン|フラン|米ドル|ドル|ユーロ|ポンド|人民元|ウォン|CHF|USD|EUR|GBP))"
    r"|(?:[\$€£]\s*\d[\d,._]*)",
    flags=re.UNICODE,
)
_JPY_UNIT_RE = re.compile(r"\d[\d,._]*\s*(?:兆|億|万|千)?円|日本円で|円換算", flags=re.UNICODE)

# Deep historical detour markers right after the opening hook (scenes 2-4)
_DEEP_HISTORY_YEAR_RE = re.compile(r"(?:17\d{2}|18\d{2}|190\d|191\d)年|(?:18|19)世紀|農業国だった|蒸気機関|鉄道網の建設")

# Western translationese 2nd-person `あなた` outside direct quotes
_QUOTED_SPAN_RE = re.compile(r"「[^」]*」|『[^』]*』")
_ANATA_RE = re.compile(r"あなた(?:方|たち|自身|の|は|が|を|に|も|と)?")

# Numbered law / trap / principle extractors for visual <-> narration order lock
_LAW_VISUAL_RE = re.compile(
    r"(?:法則|原則|教訓|罠|要因|条件|理由|ステップ)\s*[#＃第]?\s*([1-9１-９一二三四五①②③④⑤])"
    r"|第\s*([1-9１-９一二三四五①②③④⑤])\s*の?(?:法則|原則|教訓|罠|要因|条件|理由)",
    flags=re.UNICODE,
)
_FULLWIDTH_DIGIT_MAP = str.maketrans("１２３４５６７８９一二三四五①②③④⑤", "1234567891234512345")

_LIGHT_CARD_THEMES = frozenset({"editorial_print", "editorial_light", "archival_dossier", "warm_paper"})
_GENERIC_STOCK_HINTS = ("office", "classroom", "meeting", "teamwork", "high five", "celebrat", "party", "techno")
_SPECIFIC_GEO_TAG_RE = re.compile(
    r"(?:スイス|ベルン|チューリッヒ|ジュネーブ|ロンドン|ニューヨーク|パリ|ベルリン|政府|連邦|議会|中央銀行|省庁)",
    flags=re.UNICODE,
)

_BRACKET_PAIRS: tuple[tuple[str, str], ...] = (
    ("【", "】"),
    ("「", "」"),
    ("『", "』"),
    ("（", "）"),
)
_TITLE_HASHTAG_RE = re.compile(r"[#＃](?![0-9]+(?:\b|\s|$))[^\s#＃]{2,}", flags=re.UNICODE)
_CROSS_EPISODE_ENTITIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("クレディ・スイス", ("クレディ・スイス", "クレディスイス", "credit suisse", "at1債", "ubs")),
    ("ノースボルト", ("ノースボルト", "northvolt")),
    ("スペイン帝国", ("スペイン帝国", "ポトシ", "セビリア")),
    ("アルケゴス", ("アルケゴス", "archegos")),
)
_ORG_DOMAIN_RE = re.compile(
    r"(?:組織|会社|企業|本部|加盟店|フランチャイズ|社員|部下|上司|管理職|経営|銀行|工場|部門|ガバナンス|取締役|下請け|倒産)",
    flags=re.UNICODE,
)
_BENCHMARK_ANCHOR_RE = re.compile(
    r"(?:内閣府|帝国データバンク|公正取引委員会|国土交通省|国交省|厚生労働省|経済産業省|総務省|金融庁|農林水産省|日本銀行|日銀|JEMA|協会|研究所|機構|裁判所|議会|FINMA|PUK|調査|統計|報告書|白書|平均|過去最多|データ|史料|記録)",
    flags=re.UNICODE,
)
_CLAUSE_TRAP_RE = re.compile(
    r"(?:期間|保証|ルール|契約|条項|手数料|ロイヤリティ|違約金|原状回復|保有|壁|上限|基準|金利|返済|歩留まり|賞与|破産|倒産|残債|年)",
    flags=re.UNICODE,
)
_DEBATE_PROMPT_RE = re.compile(
    r"(?:[？?]|でしょうか|教えてください|聞かせてください|どう思われ|どちらが)",
    flags=re.UNICODE,
)

# Zero-Placeholder Gate & YouTube Description Structural Gates (`@HokaiKozoJP` / `[JP-BIZ]`)
_JA_ZERO_PLACEHOLDER_RE = re.compile(
    r"(?:（ここに|ここに各動画|記入）|を入力）|\[TODO\]|TODO\s*:|〇〇|◯◯|\bXX:XX\b|\b00:XX\b|\[Tên\s+[^\]]+\]|\[MÔ\s*TẢ\s+[^\]]+\])",
    flags=re.IGNORECASE | re.UNICODE,
)
_JA_DESC_CHAPTER_LINE_RE = re.compile(
    r"(?m)^\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s+\S+"
)
_JA_PUBLIC_CITATION_RE = re.compile(
    r"(?:帝国データバンク|東京商工リサーチ|日本銀行|日銀|総務省|内閣府|国土交通省|国交省|経済産業省|経産省|厚生労働省|金融庁|公正取引委員会|農林水産省|財務省|ACEA|JEMA|FINMA|PUK|TeleGeography|CSIS|OECD|IMF|世界銀行|公開資料|公開決算|公的データ|統計データ|統計|白書|報告書|出典)",
    flags=re.UNICODE,
)

# Whisper / Narration Visual Beat Grouping Laws (`MERGE_TRIGGERS` vs `CUT_TRIGGERS`)
MERGE_TRIGGERS_JA: tuple[str, ...] = (
    "なぜなら",
    "例えば",
    "実際に",
    "具体的には",
    "その結果",
    "つまり",
    "さらに",
    "特に",
    "データを見ると",
)
CUT_TRIGGERS_JA: tuple[str, ...] = (
    "しかし",
    "ところが",
    "一方で",
    "だが",
    "では、なぜ",
    "問題はここから",
    "次に",
)


def starts_with_ja_trigger(text: str, triggers: tuple[str, ...]) -> str:
    """Return matched leading connector if `text` opens with one of `triggers`, else `""`."""
    cleaned = re.sub(r"^[\s「『（(・\-]+", "", (text or "").strip())
    for trig in triggers:
        if cleaned.startswith(trig):
            return trig
    return ""


def group_segments_into_visual_beats(
    segments: list[dict[str, Any]],
    *,
    cold_open_sec: float = 45.0,
    cold_open_min_sec: float = 6.5,
    min_beat_sec: float = 12.5,
    target_max_sec: float = 18.5,
    split_above_sec: float = 24.0,
) -> list[dict[str, Any]]:
    """
    Deterministic Whisper/sentence -> Visual Beat grouper for `@HokaiKozoJP` (`[JP-BIZ]`):
      1. `MIN_BEAT_DURATION`: After `00:45`, never close a beat below `12.5s` (target `14.0–18.5s`; split `> 24.0s`).
      2. `MERGE_TRIGGERS`: Sentences starting with `なぜなら / 例えば / 具体的には / その結果 / つまり...`
         stay on the SAME visual beat and trigger State 2 (`[DATA CARD]`) at their start timestamp.
      3. `CUT_TRIGGERS`: Sentences starting with `しかし / ところが / 一方で / 問題はここから...`
         open a new `Hard Cut` beat ONLY when the current beat has already reached `>= min_beat_sec`.
      4. `CHAPTER_BREAK`: Segments tagged `chapter_break=True` force a clean Act boundary (`Dip-to-Dark 0.6s`, `1.3s` pause).
    """
    beats: list[dict[str, Any]] = []
    cur_segs: list[dict[str, Any]] = []

    def _flush_beat(seg_group: list[dict[str, Any]]) -> None:
        if not seg_group:
            return
        b_start = float(seg_group[0].get("start", 0.0))
        b_end = float(seg_group[-1].get("end", b_start))
        b_dur = round(max(0.1, b_end - b_start), 3)
        texts = [str(s.get("text") or "").strip() for s in seg_group if str(s.get("text") or "").strip()]
        # Compute 3-state internal timestamps (State 1 Context -> State 2 Data Card -> State 3 Break Point)
        s2_ts = round(b_start + min(5.5, b_dur * 0.34), 3)
        for s in seg_group[1:]:
            if starts_with_ja_trigger(str(s.get("text") or ""), MERGE_TRIGGERS_JA):
                cand = float(s.get("start", s2_ts))
                if b_start + 2.5 <= cand <= b_end - 3.0:
                    s2_ts = round(cand, 3)
                    break
        s3_ts = round(max(s2_ts + 2.0, b_start + b_dur * 0.72), 3)
        if s3_ts >= b_end - 0.8:
            s3_ts = round(b_start + b_dur * 0.68, 3)
        beats.append(
            {
                "beat_index": len(beats) + 1,
                "start": round(b_start, 3),
                "end": round(b_end, 3),
                "duration_sec": b_dur,
                "is_cold_open": b_start < cold_open_sec,
                "chapter_title": str(seg_group[0].get("chapter_title") or ""),
                "chapter_break": bool(seg_group[0].get("chapter_break", False)),
                "narration": "".join(texts),
                "sentence_count": len(texts),
                "states": {
                    "state_1_context_start": round(b_start, 3),
                    "state_2_datacard_start": s2_ts,
                    "state_3_conclusion_start": s3_ts,
                },
            }
        )

    for seg in segments:
        if not isinstance(seg, dict):
            continue
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        st = float(seg.get("start", 0.0))
        en = float(seg.get("end", st + max(1.5, len(txt) / 5.8)))
        norm_seg = {**seg, "text": txt, "start": st, "end": en}

        if not cur_segs:
            cur_segs.append(norm_seg)
            continue

        cur_start = float(cur_segs[0]["start"])
        cur_dur = float(cur_segs[-1]["end"]) - cur_start
        prospective_dur = en - cur_start
        eff_min = cold_open_min_sec if cur_start < cold_open_sec else min_beat_sec

        is_ch_break = bool(norm_seg.get("chapter_break")) or (
            bool(norm_seg.get("chapter_title"))
            and str(norm_seg.get("chapter_title")) != str(cur_segs[0].get("chapter_title") or "")
        )
        has_merge_trig = bool(starts_with_ja_trigger(txt, MERGE_TRIGGERS_JA))
        has_cut_trig = bool(starts_with_ja_trigger(txt, CUT_TRIGGERS_JA))

        if is_ch_break:
            _flush_beat(cur_segs)
            cur_segs = [norm_seg]
        elif has_merge_trig and prospective_dur <= split_above_sec:
            # Rule 2: MERGE_TRIGGERS stay on current visual beat and activate State 2 [DATA CARD]
            cur_segs.append(norm_seg)
        elif cur_dur >= eff_min and (has_cut_trig or cur_dur >= target_max_sec or prospective_dur > split_above_sec):
            # Rule 1 & 3: Cut cleanly at CUT_TRIGGERS or target ceiling once MIN_BEAT_DURATION is satisfied
            _flush_beat(cur_segs)
            cur_segs = [norm_seg]
        else:
            cur_segs.append(norm_seg)

    _flush_beat(cur_segs)
    return beats


def _find_unbalanced_ja_brackets(text: str) -> list[str]:
    issues: list[str] = []
    for open_b, close_b in _BRACKET_PAIRS:
        depth = 0
        broken = False
        for ch in text:
            if ch == open_b:
                depth += 1
            elif ch == close_b:
                depth -= 1
                if depth < 0:
                    broken = True
                    break
        if broken or depth != 0:
            issues.append(f"{open_b}...{close_b}")
    return issues


def normalize_reading_notes(notes: Any) -> dict[str, str]:
    """Episode-level `tts_reading_notes` (`[{surface, reading_hiragana}]` or `{surface: reading}`) -> dict."""
    out: dict[str, str] = {}
    if isinstance(notes, dict):
        items = list(notes.items())
    elif isinstance(notes, list):
        items = [
            (n.get("surface"), n.get("reading_hiragana") or n.get("reading"))
            for n in notes
            if isinstance(n, dict)
        ]
    else:
        items = []
    for k, v in items:
        ks, vs = str(k or "").strip(), str(v or "").strip()
        if ks and vs and ks != vs:
            out[ks] = vs
    return out


def load_ja_pronunciation_config(
    dict_path: Path | None = None,
    extra_entries: dict[str, str] | None = None,
) -> tuple[list[tuple[str, str]], bool, str]:
    """
    Returns `(sorted_entries, smooth_nakaguro, sha16_fingerprint)`.
    Entries are sorted longest-first so compound words (`追加証拠金`) match before substrings (`証拠金`).
    `extra_entries` (episode `tts_reading_notes`) override the global dictionary and change the fingerprint.
    """
    p = dict_path or DEFAULT_PRON_JA_PATH
    entries: dict[str, str] = {
        "CATL": "シーエーティーエル",
        "無錫": "むしゃく",
        "証拠金": "しょうこきん",
        "FINMA": "フィンマ",
    }
    smooth_nakaguro = True
    raw_bytes = b""
    if p.exists():
        raw_bytes = p.read_bytes()
        try:
            data = json.loads(raw_bytes.decode("utf-8"))
            if isinstance(data.get("entries"), dict):
                for k, v in data["entries"].items():
                    ks = str(k).strip()
                    vs = str(v).strip()
                    if ks and vs and ks != vs:
                        entries[ks] = vs
            if "smooth_katakana_nakaguro" in data:
                smooth_nakaguro = bool(data["smooth_katakana_nakaguro"])
        except Exception:
            pass
    fp_src = raw_bytes or json.dumps(entries, sort_keys=True).encode("utf-8")
    if extra_entries:
        entries.update(extra_entries)
        fp_src += json.dumps(extra_entries, sort_keys=True, ensure_ascii=False).encode("utf-8")
    fp = hashlib.sha256(fp_src).hexdigest()[:16]
    sorted_pairs = sorted(entries.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    return sorted_pairs, smooth_nakaguro, fp


_JA_SENT_END = "。！？!?"
_JA_OPEN_Q = "「『"
_JA_CLOSE_Q = "」』"
SCENE_BREAK_RE = re.compile(r"\s*[＊*]\s*[＊*]\s*[＊*]\s*")


def _pause_value(v: Any, default: float) -> float:
    """Range `[a, b]` -> midpoint; number -> itself."""
    if isinstance(v, (list, tuple)) and v:
        nums = [float(x) for x in v]
        return round(sum(nums) / len(nums), 3)
    if isinstance(v, (int, float)):
        return float(v)
    return default


def split_ja_for_pauses(text: str, profile: dict[str, Any] | None) -> list[tuple[str, float]]:
    """
    Split Japanese narration into TTS segments with the silence (seconds) to insert after each.
    Boundaries: after `。！？` (absorbing trailing `」』`), before `「『` and after `」』`;
    after `、` only when `profile["split_on_comma"]` is true (splitting on commas breaks Edge prosody).
    The last segment's pause is 0 (the scene-level `pause_after_s` follows it).
    """
    prof = profile or {}
    p_comma = _pause_value(prof.get("after_comma"), 0.35)
    p_period = _pause_value(prof.get("after_period"), 0.95)
    p_quote = _pause_value(prof.get("around_dialogue_quote"), 0.7)
    split_comma = bool(prof.get("split_on_comma", False))

    segs: list[list[Any]] = []

    def push(buf: str, pause: float) -> None:
        if buf.strip():
            segs.append([buf.strip(), pause])
        elif segs:
            segs[-1][1] = max(segs[-1][1], pause)

    buf = ""
    i, n = 0, len(text or "")
    while i < n:
        c = text[i]
        if c in _JA_OPEN_Q and buf.strip():
            push(buf, p_quote)
            buf = ""
        buf += c
        if c in _JA_SENT_END:
            while i + 1 < n and (text[i + 1] in _JA_CLOSE_Q or text[i + 1] in _JA_SENT_END):
                i += 1
                buf += text[i]
            push(buf, max(p_period, p_quote) if buf.rstrip()[-1:] in _JA_CLOSE_Q else p_period)
            buf = ""
        elif c in _JA_CLOSE_Q:
            push(buf, p_quote)
            buf = ""
        elif c == "、" and split_comma:
            push(buf, p_comma)
            buf = ""
        i += 1
    push(buf, 0.0)
    if segs:
        segs[-1][1] = 0.0
    return [(s, float(p)) for s, p in segs]


def parse_ja_dialogue_turns(
    text: str,
    dialogue_speakers: list[str] | tuple[str, ...] | None = None,
    *,
    default_narrator: str = "narrator",
) -> list[dict[str, str]]:
    """
    Split plain Japanese prose into alternating narrator / outer `「...」` dialogue turns.
    Nested `『...』` inside `「...」` stay inside the same dialogue turn.
    The k-th `「...」` quote is assigned to `dialogue_speakers[k]` when provided, else `default_narrator`.
    """
    speakers = [str(s or "").strip() for s in (dialogue_speakers or [])]
    turns: list[dict[str, str]] = []
    buf = ""
    in_quote = False
    quote_idx = 0
    for ch in text or "":
        if not in_quote and ch == "「":
            if buf.strip():
                turns.append({"speaker": default_narrator, "text": buf.strip()})
            buf = "「"
            in_quote = True
            continue
        buf += ch
        if in_quote and ch == "」":
            spk = speakers[quote_idx] if quote_idx < len(speakers) and speakers[quote_idx] else default_narrator
            quote_idx += 1
            if buf.strip():
                turns.append({"speaker": spk, "text": buf.strip()})
            buf = ""
            in_quote = False
    if buf.strip():
        spk = (
            speakers[quote_idx]
            if in_quote and quote_idx < len(speakers) and speakers[quote_idx]
            else default_narrator
        )
        turns.append({"speaker": spk, "text": buf.strip()})
    return turns


def _inter_turn_pause_ja(prev_seg: str, next_seg: str, profile: dict[str, Any] | None) -> float:
    """Exact punctuation pause (間) between the end of one turn and the start of the next turn."""
    prof = profile or {}
    p_comma = _pause_value(prof.get("after_comma"), 0.35)
    p_period = _pause_value(prof.get("after_period"), 0.95)
    p_quote = _pause_value(prof.get("around_dialogue_quote"), 0.7)

    s_end = (prev_seg or "").rstrip()
    s_next = (next_seg or "").lstrip()
    if not s_end:
        return 0.0
    if s_end[-1] in _JA_CLOSE_Q:
        core = s_end.rstrip(_JA_CLOSE_Q)
        base = max(p_period, p_quote) if (core and core[-1] in _JA_SENT_END) else p_quote
    elif s_end[-1] in _JA_SENT_END:
        base = p_period
    elif s_end[-1] == "、":
        base = p_comma
    else:
        base = p_quote if (s_next[:1] in _JA_OPEN_Q) else p_comma
    if s_next[:1] in _JA_OPEN_Q:
        base = max(base, p_quote)
    return float(base)


def split_ja_turns_for_pauses(
    turns: list[dict[str, Any]],
    profile: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """
    Split speaker-attributed Japanese `turns` (`[{speaker, text, style?}, ...]`) into
    sentence-level TTS segments `[{text, pause, speaker, style}, ...]` while preserving
    the exact punctuation/quote pause architecture (`間`) of `split_ja_for_pauses`.
    """
    grouped: list[list[dict[str, Any]]] = []
    for t in turns or []:
        if not isinstance(t, dict):
            continue
        t_text = str(t.get("text") or "").strip()
        if not t_text:
            continue
        spk = str(t.get("speaker") or "narrator").strip() or "narrator"
        style = str(t.get("style") or "").strip()
        sub_segs = split_ja_for_pauses(t_text, profile)
        if not sub_segs:
            continue
        grouped.append(
            [{"text": seg_txt, "pause": float(seg_p), "speaker": spk, "style": style} for seg_txt, seg_p in sub_segs]
        )
    if not grouped:
        return []
    for idx in range(len(grouped) - 1):
        last_item = grouped[idx][-1]
        next_item = grouped[idx + 1][0]
        last_item["pause"] = _inter_turn_pause_ja(last_item["text"], next_item["text"], profile)
    out = [item for grp in grouped for item in grp]
    if out:
        out[-1]["pause"] = 0.0
    return out


def prepare_ja_tts_text(
    text: str,
    dict_path: Path | None = None,
    extra_entries: dict[str, str] | None = None,
    skip_surfaces: Any = None,
) -> tuple[str, list[tuple[str, str]], str]:
    """
    `skip_surfaces`: words already enforced by the AivisSpeech user dictionary; they keep their Kanji.

    Two-Layer Japanese Kana Sanitizer:
      - `tts_text`: safe phonetic string sent ONLY to Edge TTS (`証拠金` -> `しょうこきん`, `FINMA` -> `フィンマ`,
        `クレディ・スイス` -> `クレディスイス` without robotic middle-dot pause).
      - `active_restore_map`: `[(display_surface, spoken_reading), ...]` ordered longest-reading-first so
        `video_builder.py` restores original Kanji/Latin/Katakana-with-nakaguro on Telop subtitles (`subtitles.srt`/`.ass`).
      - `dict_fingerprint`: 16-char hash for incremental TTS cache invalidation.
    """
    if not text:
        _, _, fp = load_ja_pronunciation_config(dict_path, extra_entries)
        return "", [], fp

    pairs, smooth_nakaguro, fp = load_ja_pronunciation_config(dict_path, extra_entries)
    tts_text = text
    active_map: dict[str, str] = {}

    # Pass 1: Smooth Katakana proper-noun nakaguro (`クレディ・スイス` -> `クレディスイス`) BEFORE dictionary replacements
    if smooth_nakaguro:
        for m in sorted(set(_KATAKANA_NAKAGURO_RE.findall(tts_text)), key=len, reverse=True):
            smoothed = m.replace("・", "")
            if smoothed and smoothed != m:
                tts_text = tts_text.replace(m, smoothed)
                active_map[m] = smoothed

    # Pass 2: Explicit Kanji / Acronym -> Kana readings (longest surface form first, placeholder-protected so substrings never double-replace)
    placeholders: list[tuple[str, str, str]] = []
    skip = set(skip_surfaces or ())
    for idx, (disp, reading) in enumerate(pairs):
        if disp in skip:
            continue
        if disp in tts_text:
            token = f"__JAPRON{idx:04d}__"
            tts_text = tts_text.replace(disp, token)
            placeholders.append((token, disp, reading))
            active_map[disp] = reading

    for token, _disp, reading in placeholders:
        tts_text = tts_text.replace(token, reading)

    # Sort restoration pairs by reading length descending so multi-mora compounds restore cleanly first
    restore_list = sorted(active_map.items(), key=lambda kv: (-len(kv[1]), -len(kv[0])))
    return tts_text, restore_list, fp


_JA_RESTORE_OPEN_BRACKETS = set("「『（(【〔［[")
_JA_RESTORE_PUNCT_CHARS = set("「『（(【〔［[。、！？．,.!?;:」』）)】〕］]…—・〜~")
_JA_RESTORE_PUNCT_OR_WS_RE = re.compile(
    r"[\s" + re.escape("".join(_JA_RESTORE_PUNCT_CHARS)) + r"]+"
)


def restore_ja_word_events_to_display(
    text: str,
    active_ja_map: list[tuple[str, str]],
    word_events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Monotonically aligns Edge-TTS `WordBoundary` events (generated from `prepare_ja_tts_text(text)`)
    back onto the exact display `text`, guaranteeing 100% character-for-character subtitle/telop
    restoration even when:
      - `reading` contains spaces (`"東芝 ER-4"` -> `"とうしば イーアールよん"`, `"山田正吾"` -> `"やまだ しょうご"`),
      - Edge-TTS glues adjacent hiragana across dictionary boundaries (`"ない1955年、なぜ"` ->
        `"ないせんきゅう"` / `"ひゃく"` / `"ごじゅうごねんな"`), or
      - Multiple dictionary entries appear adjacent around kinsoku quotes/punctuation (`自動式電気釜、「東芝 ER-4」`).
    """
    if not text or not word_events:
        return word_events

    sorted_disp = sorted(active_ja_map or [], key=lambda kv: (-len(kv[0]), kv[0]))
    work = text
    ph_map: dict[str, tuple[str, str]] = {}
    for idx, (disp, reading) in enumerate(sorted_disp):
        if disp and disp in work:
            tok = f"\x00{idx:04d}\x00"
            work = work.replace(disp, tok)
            ph_map[tok] = (disp, reading)

    blocks: list[list[Any]] = []  # [disp_piece, tts_spoken, kind, t0, t1]
    t_cur = 0
    for part in re.split(r"(\x00\d{4}\x00)", work):
        if not part:
            continue
        if part in ph_map:
            disp, reading = ph_map[part]
            spoken = _JA_RESTORE_PUNCT_OR_WS_RE.sub("", reading)
            blocks.append([disp, spoken, "spoken" if spoken else "close", t_cur, t_cur + len(spoken)])
            t_cur += len(spoken)
        else:
            for ch in part:
                if ch.isspace() or ch in _JA_RESTORE_PUNCT_CHARS:
                    kind = "open" if ch in _JA_RESTORE_OPEN_BRACKETS else "close"
                    blocks.append([ch, "", kind, t_cur, t_cur])
                else:
                    blocks.append([ch, ch, "spoken", t_cur, t_cur + 1])
                    t_cur += 1

    tts_stream = "".join(b[1] for b in blocks)
    if not tts_stream:
        return word_events

    valid_evs: list[dict[str, Any]] = []
    ev_cur = 0
    for ev in word_events:
        tok = _JA_RESTORE_PUNCT_OR_WS_RE.sub("", str(ev.get("text") or ""))
        if not tok:
            continue
        pos = tts_stream.find(tok, ev_cur)
        if pos == -1:
            pos = ev_cur
        ev_t0 = pos
        ev_t1 = min(len(tts_stream), pos + len(tok))
        ev_cur = ev_t1
        valid_evs.append(
            {"start": float(ev["start"]), "end": float(ev["end"]), "t0": ev_t0, "t1": ev_t1}
        )
    if not valid_evs:
        return word_events

    n_ev = len(valid_evs)
    owners: list[int | None] = [None] * len(blocks)
    prev_k = 0
    for bi, b in enumerate(blocks):
        if b[4] > b[3]:
            mid = (b[3] + b[4]) * 0.5
            best_k = prev_k
            best_dist = float("inf")
            for k in range(prev_k, n_ev):
                et0, et1 = valid_evs[k]["t0"], valid_evs[k]["t1"]
                dist = 0.0 if (et0 <= mid <= et1) else (et0 - mid if mid < et0 else mid - et1)
                if dist < best_dist:
                    best_dist = dist
                    best_k = k
                elif et0 > mid and dist > best_dist:
                    break
            owners[bi] = best_k
            prev_k = best_k

    next_spoken: list[int] = [n_ev - 1] * len(blocks)
    nxt = n_ev - 1
    for bi in range(len(blocks) - 1, -1, -1):
        if owners[bi] is not None:
            nxt = owners[bi]
        next_spoken[bi] = nxt

    prev_s = next_spoken[0]
    for bi, b in enumerate(blocks):
        if owners[bi] is not None:
            prev_s = owners[bi]
        else:
            owners[bi] = next_spoken[bi] if b[2] == "open" else prev_s
        if bi > 0 and owners[bi] < owners[bi - 1]:  # type: ignore[operator]
            owners[bi] = owners[bi - 1]

    grouped_texts: list[list[str]] = [[] for _ in range(n_ev)]
    grouped_t_spans = [[valid_evs[k]["t0"], valid_evs[k]["t1"]] for k in range(n_ev)]
    for bi, b in enumerate(blocks):
        k_own = int(owners[bi] or 0)
        grouped_texts[k_own].append(b[0])
        if b[4] > b[3]:
            grouped_t_spans[k_own][0] = min(grouped_t_spans[k_own][0], b[3])
            grouped_t_spans[k_own][1] = max(grouped_t_spans[k_own][1], b[4])

    out: list[dict[str, Any]] = []
    for k in range(n_ev):
        raw_grp = "".join(grouped_texts[k]).strip("\r\n\t")
        if not raw_grp.strip():
            continue
        st, en = valid_evs[k]["start"], valid_evs[k]["end"]
        gt0, gt1 = grouped_t_spans[k]
        for j in range(n_ev):
            if not grouped_texts[j] and valid_evs[j]["t1"] > gt0 and valid_evs[j]["t0"] < gt1:
                st = min(st, valid_evs[j]["start"])
                en = max(en, valid_evs[j]["end"])
        out.append({"start": st, "end": en, "text": raw_grp})
    return out


def _norm_law_num(s: str) -> int | None:
    if not s:
        return None
    tr = s.translate(_FULLWIDTH_DIGIT_MAP)
    return int(tr) if tr.isdigit() else None


def audit_japanese_editorial_quality(
    plan: dict[str, Any],
    *,
    channel_id: str = "",
    strict_dark_cards: bool = False,
) -> dict[str, Any]:
    """
    Audits Japanese script & visual plan against empirically identified retention & trust killers:
      1. Foreign currency figures (`フラン`, `ドル`, `ユーロ`...) without Japanese Yen (`兆円`/`億円`/`万円`) conversion.
      2. Post-hook deep historical detour (`> 1` scene in 18th/19th century right after Hook in `s02..s04`).
      3. Western translationese `あなた` outside direct quotes.
      4. Flashing light/white synthetic cards on dark documentary channels (`hokai_keizai_jp`).
      5. Out-of-order or skipped numbered conclusion cards (`法則1 -> 法則2 -> 法則3`).
      6. Specific geopolitical `loc_tag` stamped onto generic office/classroom stock videos.
    """
    errors: list[str] = []
    warnings: list[str] = []

    scenes = plan.get("scenes") if isinstance(plan.get("scenes"), list) else []
    is_hokai = (channel_id or str(plan.get("channel_id") or "")).strip().lower() == "hokai_keizai_jp"
    enforce_dark = strict_dark_cards or is_hokai

    unconverted_fx_scenes: list[str] = []
    early_history_scenes: list[str] = []
    anata_scenes: list[str] = []
    light_card_refs: list[str] = []
    suspicious_geo_tags: list[str] = []
    visual_law_sequence: list[tuple[str, int]] = []

    early_history_chars = 0
    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sc_id = str(sc.get("scene_id") or f"s{idx + 1:02d}")
        narr = str(sc.get("narration") or "").strip()

        # 1. Foreign currency -> JPY conversion check
        fx_hits = _FOREIGN_CURRENCY_RE.findall(narr)
        if len(fx_hits) >= 2 and not _JPY_UNIT_RE.search(narr):
            # Allow if immediately preceding scene already established the JPY conversion
            prev_narr = str(scenes[idx - 1].get("narration") or "") if idx > 0 and isinstance(scenes[idx - 1], dict) else ""
            if not _JPY_UNIT_RE.search(prev_narr):
                unconverted_fx_scenes.append(f"{sc_id} ({', '.join(fx_hits[:2])})")

        # 2. Post-hook deep historical detour check (scenes #2..#4, right after Hook ~60-180s; ~145 JA chars ≈ 25s)
        if 1 <= idx <= 3 and (_DEEP_HISTORY_YEAR_RE.search(narr) or "1世紀半" in narr or "物語は1" in narr):
            early_history_scenes.append(sc_id)
            early_history_chars += len(re.sub(r"\s+", "", narr))

        # 3. Translationese `あなた` check outside quotes
        narr_unquoted = _QUOTED_SPAN_RE.sub("", narr)
        if _ANATA_RE.search(narr_unquoted):
            anata_scenes.append(sc_id)

        # 4 & 5 & 6. Shot-level checks
        for sh_i, sh in enumerate(sc.get("shots") or [], 1):
            if not isinstance(sh, dict):
                continue
            ref = f"{sc_id}#shot{sh_i}"
            ko = sh.get("kinetic_overlay") if isinstance(sh.get("kinetic_overlay"), dict) else {}
            theme = str(ko.get("theme") or sh.get("theme") or "").strip().lower()
            is_synth = str(sh.get("source_type") or "").strip().lower() == "synthetic_card" or bool(sh.get("synthetic_card"))

            if enforce_dark and (theme in _LIGHT_CARD_THEMES or (is_synth and theme and theme not in ("tactile_doc_dark", "transparent_overlay", "science_slate", "cartography_dark"))):
                light_card_refs.append(f"{ref}({theme})")

            # Law / Principle sequence check on overlays & loc_tag
            card_text = " ".join(
                str(x or "")
                for x in (
                    ko.get("title"),
                    ko.get("headline"),
                    ko.get("label"),
                    ko.get("kicker"),
                    sh.get("loc_tag"),
                )
            )
            for m_law in _LAW_VISUAL_RE.finditer(card_text):
                n_val = _norm_law_num(m_law.group(1) or m_law.group(2) or "")
                if n_val is not None:
                    if not visual_law_sequence or visual_law_sequence[-1][1] != n_val:
                        visual_law_sequence.append((ref, n_val))

            # Geo `loc_tag` vs generic stock path/metadata hint
            loc_tag = str(sh.get("loc_tag") or "").strip()
            src_hint = " ".join(
                str(sh.get(k) or "") for k in ("source_video_path", "visual_verified")
            ).lower()
            if loc_tag and _SPECIFIC_GEO_TAG_RE.search(loc_tag):
                if any(h in src_hint for h in _GENERIC_STOCK_HINTS):
                    suspicious_geo_tags.append(f"{ref}:'{loc_tag}'")

    if unconverted_fx_scenes:
        warnings.append(
            f"[JA-FX-YEN] Phát hiện cảnh nêu nhiều số liệu ngoại tệ nhưng thiếu quy đổi Yên Nhật (`兆円/億円`): {', '.join(unconverted_fx_scenes[:5])}. Khán giả nghe bằng tai dễ mất cảm giác quy mô."
        )

    if len(early_history_scenes) >= 2 or early_history_chars > 145:
        errors.append(
            f"[JA-HOOK-DETOUR] Lùi lịch sử thế kỷ 18–19 kéo dài quá 25 giây ({early_history_chars} ký tự ~ {round(early_history_chars / 5.6)}s tại {', '.join(early_history_scenes)}) ngay sau Hook — điểm gãy AVD 02:25. Hãy nhảy thẳng vào mổ xẻ dòng tiền / mâu thuẫn lợi ích hiện tại."
        )
    elif len(early_history_scenes) == 1:
        warnings.append(
            f"[JA-HOOK-DETOUR] Cảnh {early_history_scenes[0]} ngay sau Hook có yếu tố lịch sử xa — đảm bảo thời lượng <= 25 giây rồi vào thẳng cơ chế cốt lõi."
        )

    if anata_scenes:
        errors.append(
            f"[JA-TRANSLATIONESE] Kịch bản dùng đại từ dịch máy `あなた` ngoài trích dẫn tại {', '.join(anata_scenes)} — đổi sang lối dẫn khách quan chuẩn NHK / TV Tokyo (`私たちの暮らし`, `日本の家計`, `多くの職場`)."
        )

    if light_card_refs:
        errors.append(
            f"[JA-STROBE-CARD] Kênh nền tối đang gắn thẻ nền sáng gây chớp nháy nhức mắt tại {', '.join(light_card_refs[:6])} — bắt buộc đồng bộ `tactile_doc_dark` (`#0B0F17`/`#141413`) hoặc `transparent_overlay`."
        )

    if len(visual_law_sequence) >= 2:
        nums = [n for _, n in visual_law_sequence]
        expected = list(range(nums[0], nums[0] + len(nums)))
        if nums != expected:
            seq_desc = " -> ".join(f"{r}(#{n})" for r, n in visual_law_sequence)
            errors.append(
                f"[JA-LAW-ORDER] Thứ tự thẻ tổng kết quy luật/bẫy bị nhảy lộn xộn hoặc thiếu số ({seq_desc}) — bắt buộc khớp tuần tự 1 -> 2 -> 3 với lời đọc."
            )

    if suspicious_geo_tags:
        errors.append(
            f"[JA-FAKE-GEOTAG] Gắn `loc_tag` địa danh/chính phủ cụ thể lên clip stock văn phòng/lớp học chung chung ({', '.join(suspicious_geo_tags[:5])}) — xóa `loc_tag` hoặc thay đúng footage địa danh thật."
        )

    # 7. Title bracket balance & zero-hashtag-in-title checks (all JA channels)
    raw_titles: list[str] = []
    if str(plan.get("title") or "").strip():
        raw_titles.append(str(plan.get("title")).strip())
    for t_opt in plan.get("title_options") or []:
        ts = str(t_opt or "").strip()
        if ts and ts not in raw_titles:
            raw_titles.append(ts)

    broken_bracket_titles: list[str] = []
    hashtag_titles: list[str] = []
    for t_str in raw_titles:
        ub = _find_unbalanced_ja_brackets(t_str)
        if ub:
            broken_bracket_titles.append(f"'{t_str[:28]}…' ({','.join(ub)})")
        if _TITLE_HASHTAG_RE.search(t_str):
            hashtag_titles.append(f"'{t_str[:32]}…'")

    if broken_bracket_titles:
        errors.append(
            f"[JA-BRACKET-BROKEN] Tiêu đề tiếng Nhật bị cụt/lệch cặp dấu ngoặc ({'; '.join(broken_bracket_titles[:3])}) — lỗi làm sập CTR ngay ký tự đầu trên YouTube Nhật."
        )
    if hashtag_titles:
        errors.append(
            f"[JA-TITLE-HASHTAG] Cấm nhét `#hashtag` vào ô Tiêu đề ({'; '.join(hashtag_titles[:3])}) — chỉ đặt 3–5 hashtag ở dòng cuối Mô tả."
        )

    # 8. Cross-episode entity bleed & audience psychology / debate hooks (`hokai_keizai_jp`)
    full_narr = "\n".join(str(sc.get("narration") or "") for sc in scenes if isinstance(sc, dict))
    full_body_low = (
        full_narr
        + "\n"
        + str(plan.get("video_description") or "")
        + "\n"
        + "\n".join(str(x or "") for x in (plan.get("research_sources") or []))
    ).lower()
    hashtags_list = [str(h or "").strip() for h in (plan.get("hashtags") or []) if str(h or "").strip()]
    yt_tags_list = [str(t or "").strip() for t in (plan.get("youtube_tags") or []) if str(t or "").strip()]
    meta_surface_low = " ".join(raw_titles + hashtags_list + yt_tags_list).lower()

    bleed_entities: list[str] = []
    for canon_name, aliases in _CROSS_EPISODE_ENTITIES:
        if any(a in meta_surface_low for a in aliases) and not any(a in full_body_low for a in aliases):
            bleed_entities.append(canon_name)
    if bleed_entities:
        errors.append(
            f"[JA-EPISODE-TAG-BLEED] Tiêu đề/Hashtag/Tags bị dính nhầm thực thể của tập khác không có trong kịch bản ({', '.join(bleed_entities)}) — xóa sạch để tránh phân phối sai tệp."
        )

    if is_hokai:
        has_org_vocab = bool(_ORG_DOMAIN_RE.search(full_narr + "\n" + str(plan.get("video_description") or "")))
        if not has_org_vocab and any("組織論" in h for h in hashtags_list):
            errors.append(
                "[JA-COHORT-MISMATCH] Tập chủ đề tiêu dùng/gia đình không phân tích tổ chức nhưng lại gắn `#組織論` trong `hashtags` — đổi sang `#家計防衛` / `#消費者心理` để đúng tệp Shorts/Browse."
            )
        elif not has_org_vocab and any("組織論" in t for t in yt_tags_list):
            warnings.append(
                "[JA-COHORT-MISMATCH] Tập tiêu dùng hộ gia đình đang để `組織論` trong `youtube_tags` — cân nhắc thay bằng từ khóa sát hành vi mua sắm/chi tiêu."
            )

        if len(scenes) >= 5:
            corpus_ja = (
                full_narr
                + "\n"
                + str(plan.get("video_description") or "")
                + "\n"
                + "\n".join(str(x or "") for x in (plan.get("research_sources") or []))
            )
            has_benchmark = bool(_BENCHMARK_ANCHOR_RE.search(corpus_ja))
            has_clause = bool(_CLAUSE_TRAP_RE.search(corpus_ja))
            if not (has_benchmark and has_clause):
                errors.append(
                    "[JA-NORM-VS-TRAP] Kịch bản `hokai_keizai_jp` thiếu cặp neo tâm lý khán giả Nhật: phải đối chiếu đồng thời (1) số liệu/thống kê chuẩn mực công khai (`内閣府/JEMA/帝国データバンク/調査/平均...`) và (2) điều khoản/thời hạn ngầm (`保証期間/保有期間/ルール/契約/壁...`)."
                )

            pinned = str(plan.get("pinned_comment") or "").strip()
            if pinned and not _DEBATE_PROMPT_RE.search(pinned):
                errors.append(
                    "[JA-DEBATE-HOOK] `pinned_comment` của `hokai_keizai_jp` chỉ quảng cáo một chiều mà thiếu câu hỏi thước đo kích hoạt bình luận (`？` / `皆さんのご自宅・現場では何年・いくらですか？`)."
                )
            elif not pinned:
                warnings.append(
                    "[JA-DEBATE-HOOK] Chưa khai báo `pinned_comment` có câu hỏi thước đo (`国の平均は◯年ですが、皆さんは何年ですか？`) để kích nổ tranh luận phần bình luận."
                )

        # 9. Zero-Placeholder Gate, >=6 Chapters Gate, Public Citation & Hybrid Visual Beat Pacing (`@HokaiKozoJP`)
        vdesc_raw = str(plan.get("video_description") or "").strip()
        placeholder_hits: list[str] = []
        for fld_name, fld_val in (
            ("video_description", vdesc_raw),
            ("caption", str(plan.get("caption") or "")),
            ("pinned_comment", str(plan.get("pinned_comment") or "")),
            ("source_disclaimer", str(plan.get("source_disclaimer") or "")),
            *(("title_options", t_s) for t_s in raw_titles),
        ):
            m_ph = _JA_ZERO_PLACEHOLDER_RE.search(fld_val)
            if m_ph:
                placeholder_hits.append(f"{fld_name}:'{m_ph.group(0)}'")
        if placeholder_hits:
            errors.append(
                f"[JA-ZERO-PLACEHOLDER] Phát hiện chuỗi nhắc mẫu chưa điền trong gói xuất bản ({', '.join(placeholder_hits[:4])}) — bắt buộc xóa sạch placeholder và viết hoàn chỉnh nội dung thật."
            )

        video_fmt = str(plan.get("video_format") or "long_16x9").strip().lower()
        if video_fmt == "long_16x9" and len(scenes) >= 10:
            # 9a. Opening 2-line Above-the-Fold summary check (before 00:00 chapters)
            pre_chapter_intro = re.split(r"(?m)^\s*(?:■\s*目次|📌\s*チャプター|0?0:00\b)", vdesc_raw)[0].strip()
            pre_chapter_chars = len(re.sub(r"\s+", "", pre_chapter_intro))
            if pre_chapter_chars < 65:
                errors.append(
                    f"[JA-DESC-INTRO] 2 dòng mở đầu `video_description` quá ngắn ({pre_chapter_chars} ký tự trước mục lục) — bắt buộc viết hoàn chỉnh 120–160 ký tự tóm tắt nghịch lý cấu trúc + từ khóa SEO chính hiển thị ngoài trang tìm kiếm."
                )

            # 9b. Minimum 6 Chapters (`00:00` + >=5 chapters/acts) check
            ch_matches = list(_JA_DESC_CHAPTER_LINE_RE.finditer(vdesc_raw))
            explicit_chs = plan.get("chapters") if isinstance(plan.get("chapters"), list) else []
            total_ch_count = max(len(ch_matches), len(explicit_chs))
            has_zero_start = bool(re.search(r"(?m)^\s*0?0:00\s+\S+", vdesc_raw)) or any(
                isinstance(c, dict) and str(c.get("time") or "").strip() in ("00:00", "0:00")
                for c in explicit_chs
            )
            if total_ch_count < 6 or not has_zero_start:
                errors.append(
                    f"[JA-CHAPTERS-MIN6] Video dài `hokai_keizai_jp` bắt buộc có tối thiểu 6 mốc `■ 目次（チャプター）` thực tế bắt đầu từ `00:00` (hiện có {total_ch_count} mốc, start_00:00={has_zero_start})."
                )

            # 9c. Public Data / Official Source Citation check (`■ 参考データ・出典`)
            citation_blob = "\n".join(
                [
                    vdesc_raw,
                    str(plan.get("source_disclaimer") or ""),
                    "\n".join(str(x or "") for x in (plan.get("research_sources") or [])),
                ]
            )
            if not _JA_PUBLIC_CITATION_RE.search(citation_blob):
                errors.append(
                    "[JA-DATA-CITATION] Phần Mô tả / `source_disclaimer` thiếu tên tổ chức thống kê hoặc nguồn dữ liệu công khai (`■ 参考データ・出典`: 帝国データバンク、日本銀行統計、総務省、公開決算資料...)."
                )

            # 9d. Anti-100%-AI-Image Overload & Visual Beat Merge-Trigger Check
            all_shots = [
                sh
                for sc in scenes
                if isinstance(sc, dict)
                for sh in (sc.get("shots") or [])
                if isinstance(sh, dict)
            ]
            if all_shots:
                static_img_shots = sum(
                    1
                    for sh in all_shots
                    if str(sh.get("source_image_path") or "").strip()
                    and not str(sh.get("source_video_path") or "").strip()
                    and str(sh.get("source_type") or "").strip().lower() != "synthetic_card"
                )
                static_ratio = static_img_shots / max(1, len(all_shots))
                if static_ratio > 0.20:
                    errors.append(
                        f"[JA-AI-IMAGE-OVERLOAD] Tỷ lệ ảnh tĩnh/AI chiếm {static_ratio*100:.1f}% ({static_img_shots}/{len(all_shots)} shots > trần 15–20%) gây cảm giác AI hàng loạt (AI違和感) & tốn tài nguyên — bắt buộc dùng Hybrid TV Tokyo (`35–45%` B-roll thật + `45–55%` Sơ đồ/Data Card 2D + `<=15%` ảnh tư liệu)."
                    )

            merge_cut_scenes: list[str] = []
            est_cum_sec = 0.0
            strict_beat_mode = bool(plan.get("visual_beat_mode"))
            for s_i, sc in enumerate(scenes):
                if not isinstance(sc, dict):
                    continue
                s_narr = str(sc.get("narration") or "").strip()
                s_chars = len(re.sub(r"\s+", "", s_narr))
                s_est_sec = s_chars / 5.8
                if est_cum_sec >= 45.0 and s_i > 0:
                    m_trig = starts_with_ja_trigger(s_narr, MERGE_TRIGGERS_JA)
                    if m_trig and s_est_sec < 12.5:
                        merge_cut_scenes.append(f"{sc.get('scene_id') or f's{s_i+1:02d}'}('{m_trig}', ~{s_est_sec:.1f}s)")
                est_cum_sec += s_est_sec + 0.65

            if merge_cut_scenes:
                msg_merge = (
                    f"[JA-MERGE-TRIGGER-CUT] Phát hiện cảnh sau `00:45` mở đầu bằng từ nối giải thích (`MERGE_TRIGGERS`) nhưng bị tách vụn < 12.5s ({', '.join(merge_cut_scenes[:4])}) — hãy gộp vào Visual Beat trước và bật Trạng thái 2 `[DATA CARD]` thay vì cắt cảnh mới."
                )
                if strict_beat_mode:
                    errors.append(msg_merge)
                else:
                    warnings.append(msg_merge)

        if video_fmt == "short_9x16" and scenes:
            total_ja_chars = len(re.sub(r"\s+", "", full_narr))
            if total_ja_chars > 360:
                warnings.append(
                    f"[JA-SHORT-DURATION] Kịch bản Short dài {total_ja_chars} ký tự (~{round(total_ja_chars / 6.6)}s) dễ kéo lố >55s làm tụt AVP xuống <50% (như ep03 64.7s -> 47.4%) — ưu tiên nén gọn 210–340 ký tự (~34–48s)."
                )
            last_narr = str(scenes[-1].get("narration") or "").strip()
            last_sentences = [s.strip() for s in re.split(r"[。！？!?]+", last_narr) if s.strip()]
            if last_sentences:
                tail_sent = last_sentences[-1]
                if ("関連動画" in tail_sent or "本編" in tail_sent) and len(tail_sent) > 42:
                    warnings.append(
                        f"[JA-SHORT-CTA-TAIL] Câu outro trỏ `関連動画` cuối Short dài {len(tail_sent)} ký tự (>6s) làm người xem vuốt sớm — rút gọn <= 35 ký tự kèm câu hỏi thước đo."
                    )

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "unconverted_fx_scenes": unconverted_fx_scenes,
            "early_history_scenes": early_history_scenes,
            "anata_scenes": anata_scenes,
            "light_card_refs": light_card_refs,
            "visual_law_sequence": visual_law_sequence,
            "suspicious_geo_tags": suspicious_geo_tags,
            "broken_bracket_titles": broken_bracket_titles,
            "hashtag_titles": hashtag_titles,
            "bleed_entities": bleed_entities,
        },
    }


def _parse_compact_segments_file(seg_path: Path) -> list[dict[str, Any]]:
    """
    Parse `segments_compact.txt` (`[00.00 - 04.20] テキスト` or `0.00\t4.20\tテキスト`) or JSON list into segment dicts.
    """
    raw = seg_path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    if raw.startswith("[") and raw.endswith("]"):
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
        except Exception:
            pass

    line_re = re.compile(
        r"^\s*\[?\s*(?:(\d{1,2}):)?(\d{1,3}(?:\.\d+)?)\s*(?:[-–>→,|\t]+)\s*(?:(\d{1,2}):)?(\d{1,3}(?:\.\d+)?)\s*\]?\s*[:|\t\-]?\s*(.+?)\s*$"
    )
    out: list[dict[str, Any]] = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        m = line_re.match(s)
        if m:
            st = (int(m.group(1)) * 60.0 if m.group(1) else 0.0) + float(m.group(2))
            en = (int(m.group(3)) * 60.0 if m.group(3) else 0.0) + float(m.group(4))
            out.append({"start": round(st, 3), "end": round(en, 3), "text": m.group(5).strip()})
    return out


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Japanese Editorial Quality & Visual Beat Grouper (`ja_editorial.py`)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_aud = sub.add_parser("audit-plan", help="Audit a Japanese `script_draft.json` / `script_plan.json`")
    p_aud.add_argument("--plan", required=True, help="Path to script_draft.json or script_plan.json")
    p_aud.add_argument("--channel", default="", help="Optional channel_id override (e.g. hokai_keizai_jp)")
    p_aud.add_argument("--strict-exit", action="store_true", help="Exit 1 on errors")

    p_grp = sub.add_parser("group-beats", help="Group Whisper/sentence segments into 14-18.5s 3-state Visual Beats")
    p_grp.add_argument("--segments", required=True, help="Path to segments_compact.txt or JSON segments")
    p_grp.add_argument("--out", default="", help="Optional output JSON path")
    p_grp.add_argument("--min-beat-sec", type=float, default=12.5)
    p_grp.add_argument("--target-max-sec", type=float, default=18.5)

    args = ap.parse_args()
    if args.cmd == "audit-plan":
        plan_obj = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        rep = audit_japanese_editorial_quality(plan_obj, channel_id=args.channel)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        raise SystemExit(1 if (args.strict_exit and not rep["passed"]) else 0)
    elif args.cmd == "group-beats":
        segs = _parse_compact_segments_file(Path(args.segments))
        grouped = group_segments_into_visual_beats(
            segs,
            min_beat_sec=args.min_beat_sec,
            target_max_sec=args.target_max_sec,
        )
        payload = {"beats_count": len(grouped), "beats": grouped}
        txt_out = json.dumps(payload, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(txt_out, encoding="utf-8")
        print(txt_out)
