"""
Japanese Kanji Reading Audit for AivisSpeech (`ja_reading_audit.py`)
====================================================================

Before synthesizing a Japanese episode with `tts_engine: "aivis"`, asks the running AivisSpeech
Engine how it will read every sentence (`/audio_query` -> katakana moras) after the same text
preparation `video_builder.py` applies (narration sanitizer, `split_ja_for_pauses`, kana sanitizer
with the engine user dictionary synced from `config/pronunciation_ja.json`).

Outputs `reading_report.md` next to the plan:
  - Every polyphonic word from `config/ja_reading_watchlist.json` found in the narration, with the
    reading the engine chose. Each hit must be resolved in `script_plan.json` by either
      `tts_reading_notes`: [{"surface": "一日", "reading_hiragana": "ついたち"}]   (force a reading), or
      `tts_reading_confirmed`: ["市場"]                                          (engine reading is right).
    Words covered by the global dictionary are resolved automatically.
  - The full sentence -> katakana reading list for a quick human skim.

`--strict-exit` returns 1 while any watchlist hit is unresolved (used by `studio_pipeline.py gate-plan`).

Usage:
  python src/ja_reading_audit.py --plan runs/<channel>/<slug>/long/script_plan.json [--channel <id>] [--strict-exit]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from aivis_tts import AivisSpeechClient, AivisSpeechError, hira_to_kata  # noqa: E402
from ja_editorial import (  # noqa: E402
    load_ja_pronunciation_config,
    normalize_reading_notes,
    prepare_ja_tts_text,
    split_ja_for_pauses,
)
from vn_editorial import sanitize_narration_and_extract_highlights  # noqa: E402

WATCHLIST_PATH = ROOT_DIR / "config" / "ja_reading_watchlist.json"
CHANNELS_DIR = ROOT_DIR / "config" / "channels"

_VOWEL_ROWS = {
    "ア": "アカガサザタダナハバパマヤラワャァ",
    "イ": "イキギシジチヂニヒビピミリィ",
    "ウ": "ウクグスズツヅヌフブプムユルュゥヴ",
    "エ": "エケゲセゼテデネヘベペメレェ",
    "オ": "オコゴソゾトドノホボポモヨロヲョォ",
}
_VOWEL_OF = {c: v for v, row in _VOWEL_ROWS.items() for c in row}
_FOLD = str.maketrans({"ヅ": "ズ", "ヂ": "ジ", "ヲ": "オ"})


def normalize_mora_kana(s: str) -> str:
    """Fold spelling differences so a dictionary reading (`ジョウズ`) matches engine moras (`ジョオズ`)."""
    out: list[str] = []
    for c in hira_to_kata(s or "").translate(_FOLD):
        if c == "ー":
            if out and out[-1] in _VOWEL_OF:
                out.append(_VOWEL_OF[out[-1]])
            continue
        if not ("ァ" <= c <= "ヺ"):
            continue
        prev_v = _VOWEL_OF.get(out[-1]) if out else None
        if c == "ウ" and prev_v == "オ":
            c = "オ"
        elif c == "イ" and prev_v == "エ":
            c = "エ"
        out.append(c)
    return "".join(out)


def load_watchlist(path: Path | None = None) -> list[dict[str, Any]]:
    p = path or WATCHLIST_PATH
    if not p.is_file():
        return []
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    words = []
    for w in data.get("words") or []:
        surface = str(w.get("surface") or "").strip()
        readings = w.get("readings") if isinstance(w.get("readings"), dict) else {}
        if surface and readings:
            pattern = str(w.get("pattern") or "") or re.escape(surface)
            words.append({
                "surface": surface,
                "pattern": re.compile(pattern),
                "readings": {hira_to_kata(k): str(v) for k, v in readings.items()},
            })
    return words


def _mask(text: str, surfaces: list[str]) -> str:
    for s in sorted(surfaces, key=len, reverse=True):
        if s:
            text = text.replace(s, "□" * len(s))
    return text


def audit_plan_readings(
    plan: dict[str, Any],
    client: AivisSpeechClient,
    *,
    watchlist: list[dict[str, Any]] | None = None,
    sync_dict: bool = True,
) -> dict[str, Any]:
    watch = load_watchlist() if watchlist is None else watchlist
    extra = normalize_reading_notes(plan.get("tts_reading_notes"))
    confirmed = [str(x).strip() for x in (plan.get("tts_reading_confirmed") or []) if str(x).strip()]
    global_pairs, _, _ = load_ja_pronunciation_config()
    dict_errors: list[str] = []
    if sync_dict:
        dict_errors = client.sync_user_dict(dict(global_pairs))["errors"]
    skip = set(client.dict_surfaces) - set(extra)
    covered = [s for s, _ in global_pairs] + list(extra) + confirmed
    pause_profile = plan.get("ja_pause_profile") if isinstance(plan.get("ja_pause_profile"), dict) else None

    sentences: list[dict[str, Any]] = []
    hits: list[dict[str, Any]] = []
    for s_idx, sc in enumerate(plan.get("scenes") or []):
        raw = str(sc.get("narration") or "").strip()
        if not raw:
            continue
        scene_id = str(sc.get("scene_id") or sc.get("id") or f"#{s_idx + 1}")
        clean, _, _ = sanitize_narration_and_extract_highlights(raw)
        for seg, _pause in split_ja_for_pauses(clean, pause_profile):
            tts_text, _, _ = prepare_ja_tts_text(seg, extra_entries=extra or None, skip_surfaces=skip)
            reading = client.reading(tts_text)
            sentences.append({"scene_id": scene_id, "text": seg, "tts_text": tts_text, "reading": reading})
            norm = normalize_mora_kana(reading)
            masked = _mask(seg, covered)
            for w in watch:
                pat = w.get("pattern") or re.compile(re.escape(w["surface"]))
                if not pat.search(seg):
                    continue
                heard = [r for r in w["readings"] if normalize_mora_kana(r) in norm]
                hits.append({
                    "scene_id": scene_id,
                    "surface": w["surface"],
                    "sentence": seg,
                    "heard": heard,
                    "readings": w["readings"],
                    "resolved": not pat.search(masked),
                })
    unresolved = [h for h in hits if not h["resolved"]]
    return {
        "status": "PASSED" if not unresolved else "NEEDS_REVIEW",
        "sentence_count": len(sentences),
        "dict_words": len(client.dict_surfaces),
        "dict_errors": dict_errors,
        "hits": hits,
        "unresolved": unresolved,
        "sentences": sentences,
    }


def render_report_md(rep: dict[str, Any], plan_path: Path) -> str:
    lines = [
        "# Reading Report (AivisSpeech)",
        "",
        f"- Plan: `{plan_path}`",
        f"- Status: **{rep['status']}**",
        f"- Câu: {rep['sentence_count']} · Từ trong user dict: {rep['dict_words']} · "
        f"Từ đa âm: {len(rep['hits'])} (chưa xử lý: {len(rep['unresolved'])})",
        "",
    ]
    if rep["hits"]:
        lines += [
            "## Từ đa âm cần xác nhận",
            "",
            "Chưa xử lý → thêm vào `script_plan.json`: `tts_reading_notes` (ép cách đọc) hoặc "
            "`tts_reading_confirmed` (engine đọc đúng).",
            "",
            "| Trạng thái | Scene | Từ | Engine đọc | Các cách đọc | Câu |",
            "|---|---|---|---|---|---|",
        ]
        for h in sorted(rep["hits"], key=lambda x: x["resolved"]):
            heard = ", ".join(f"{r} ({h['readings'][r]})" for r in h["heard"]) or "không xác định"
            opts = " / ".join(f"{r}={m}" for r, m in h["readings"].items())
            state = "✅ đã xử lý" if h["resolved"] else "⚠ chưa xử lý"
            lines.append(f"| {state} | {h['scene_id']} | {h['surface']} | {heard} | {opts} | {h['sentence']} |")
        lines.append("")
    lines += ["## Toàn bộ cách đọc", ""]
    for s in rep["sentences"]:
        lines.append(f"- `{s['scene_id']}` {s['text']}")
        if s["tts_text"] != s["text"]:
            lines.append(f"  - TTS: {s['tts_text']}")
        lines.append(f"  - → {s['reading']}")
    return "\n".join(lines) + "\n"


def _aivis_config(plan: dict[str, Any], channel_id: str) -> dict[str, Any]:
    cfg: dict[str, Any] = {}
    ch_path = CHANNELS_DIR / f"{channel_id}.json" if channel_id else None
    if ch_path and ch_path.is_file():
        dna = json.loads(ch_path.read_text(encoding="utf-8-sig"))
        a = (dna.get("voice_and_style") or {}).get("aivis")
        if isinstance(a, dict):
            cfg.update(a)
    if isinstance(plan.get("aivis"), dict):
        cfg.update(plan["aivis"])
    return cfg


def make_client(plan: dict[str, Any], channel_id: str, speaker: str = "") -> AivisSpeechClient:
    cfg = _aivis_config(plan, channel_id)
    if speaker:
        cfg["speaker"] = speaker
    client = AivisSpeechClient.from_config(cfg)
    if not str(client.speaker or "").strip():
        # Readings come from the text front-end + user dict, not the voice: any installed style works.
        styles = [st for sp in client.speakers() for st in (sp.get("styles") or [])]
        if not styles:
            raise AivisSpeechError("AivisSpeech chưa cài model giọng nào.")
        client.speaker = int(styles[0]["id"])
    client.resolve_style_id()
    return client


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audit AivisSpeech Kanji readings for a Japanese script_plan.json")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--channel", default="", help="channel_id (default: plan.channel_id)")
    ap.add_argument("--speaker", default="", help="Override voice (name or style id)")
    ap.add_argument("--out", default="", help="Report path (default: <plan dir>/reading_report.md)")
    ap.add_argument("--no-sync", action="store_true", help="Do not push pronunciation_ja.json into the engine user dict")
    ap.add_argument("--strict-exit", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    plan_path = Path(args.plan)
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    channel_id = args.channel or str(plan.get("channel_id") or "")
    try:
        client = make_client(plan, channel_id, args.speaker)
        rep = audit_plan_readings(plan, client, sync_dict=not args.no_sync)
    except AivisSpeechError as e:
        print(f"[ja_reading_audit] {e}", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else plan_path.parent / "reading_report.md"
    out.write_text(render_report_md(rep, plan_path), encoding="utf-8")
    if args.json:
        print(json.dumps({k: v for k, v in rep.items() if k != "sentences"}, ensure_ascii=False, indent=2))
    else:
        print(f"Reading audit: {rep['status']} — {len(rep['unresolved'])} từ đa âm chưa xử lý → {out}")
        if rep["dict_errors"]:
            print(f"  ⚠ {len(rep['dict_errors'])} từ không vào được user dict (vẫn thay kana): {rep['dict_errors'][0][:160]}")
        for h in rep["unresolved"][:20]:
            heard = ",".join(h["heard"]) or "?"
            print(f"  ⚠ [{h['scene_id']}] {h['surface']} → {heard}: {h['sentence']}")
    return 1 if (args.strict_exit and rep["unresolved"]) else 0


if __name__ == "__main__":
    sys.exit(main())
