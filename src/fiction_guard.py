"""
Original Fiction Guard (`fiction_guard.py`)
===========================================

YPP gate for story channels whose scripts are original fiction (e.g. `otonano_tomoshibi_jp`)
instead of fact-based commentary. Fiction plans are exempt from the `research_sources`
multi-source check, and in exchange must prove originality:

  1. `originality_declaration` with `content_type == "original_fiction"`,
     >= 3 distinct `unique_details` and `real_entity_check == "verified_fictional"`.
  2. No text-generating terms (`text`, `kanji`, `subtitle`, `letters`...) in any
     `image_prompt_en` / `thumbnail.background_prompt_en`, except in negations ("no text").
  3. Every `characters_present[]` id resolves to a character with a `visual_anchor_en`.
  4. The Japanese fiction disclaimer is present in `video_description` or `source_disclaimer`.
  5. `ai_disclosure.has_realistic_synthetic_media` is true (AI voice + AI illustrations).

A plan may only claim `original_fiction` on a channel whose config declares it
(`story_production_profile.content_type`), so fact channels cannot use the label to skip source checks.

`audit_illustration_reuse` (Inauthentic Content guard): each episode must carry >= N distinct
illustrations of its own, and none of them may be a (near-)copy of an illustration or thumbnail
background already used by another episode of the same channel (perceptual dHash, Hamming distance).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ORIGINAL_FICTION = "original_fiction"


def audit_story_pacing(plan: dict[str, Any], dna: dict[str, Any] | None,
                       timeline: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Use the authored scene boundaries first, then the actual audio-locked shot spans."""
    profile = (dna or {}).get("story_production_profile") or {}
    cfg = profile.get("story_pacing")
    result = {"errors": [], "warnings": [], "stats": {}}
    if not cfg or not (plan.get("_adapter") or {}).get("story_pacing"):
        return result
    errors, warnings = result["errors"], result["warnings"]
    scenes = plan.get("scenes") or []
    measured = timeline is not None
    if not scenes or (measured and len(timeline) != len(scenes)):
        errors.append("Thiếu cảnh hoặc timeline không khớp kịch bản.")
        return result
    cpm = sum(profile["tts"]["target_chars_per_min"]) / 2
    spans = []
    events = {}
    elapsed = 0.0
    prompts = {}
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict) or not sc.get("shots"):
            errors.append(f"scenes[{i}]: thiếu shot minh họa.")
            continue
        sid = sc.get("scene_id", str(i))
        kind = str(sc.get("beat_type") or "narration")
        if kind not in cfg["hold_sec"]:
            errors.append(f"{sid}: beat_type không hợp lệ: {kind}")
            kind = "narration"
        if measured:
            shots = timeline[i]["shots"]
            if not shots or timeline[i]["scene_id"] != sid:
                errors.append(f"{sid}: kiểm tra lại thứ tự cảnh và timeline.")
                continue
            intervals = [(sh["source"], sh["shot_start_s"], sh["shot_end_s"]) for sh in shots]
        else:
            prompt = str(sc.get("image_prompt_en") or "").strip()
            owner = sc.get("source_scene_id", sid)
            if not prompt:
                errors.append(f"{sid}: thiếu image_prompt_en riêng cho cảnh.")
            elif prompts.setdefault(prompt, owner) != owner:
                warnings.append(f"{sid}: prompt trùng {prompts[prompt]}, cần đổi hành động hoặc góc nhìn.")
            duration = len(re.sub(r"\s+", "", sc["narration"])) * 60 / cpm
            duration += float(sc.get("pause_after_s", plan.get("inter_scene_pause_sec", 0)))
            intervals = [(sc["shots"][0].get("source_image_path"), elapsed, elapsed + duration)]
        if sc.get("story_event"):
            events.setdefault(str(sc["story_event"]), intervals[0][1])
        for source, start, end in intervals:
            if not source:
                errors.append(f"{sid}: thiếu đường dẫn ảnh.")
                continue
            if spans and spans[-1]["source"] == source:
                spans[-1]["end"] = end
            else:
                spans.append(dict(source=source, start=start, end=end, sid=sid, kind=kind))
            elapsed = end

    opening = cfg["opening_sec"]
    if elapsed < opening:
        return result
    first = {s["source"] for s in spans if s["start"] < opening}
    count = len({s["source"] for s in spans})
    result["stats"] = dict(measured=measured, duration_sec=round(elapsed, 1), images=count,
                           opening_images=len(first), events_sec={k: round(v, 1) for k, v in events.items()})
    low, high = cfg["opening_images"]
    if len(first) < low:
        errors.append(f"{opening}s đầu chỉ có {len(first)} ảnh, cần ít nhất {low} cảnh riêng.")
    elif len(first) > high:
        warnings.append(f"{len(first)} ảnh trong {opening}s đầu, kiểm tra nhịp chuyển có quá nhanh.")
    for span in spans:
        duration = span["end"] - span["start"]
        minimum, limit = cfg["hold_sec"][span["kind"]]
        if span["start"] >= opening and duration < minimum:
            warnings.append(f"{span['sid']}: {duration:.1f}s dưới {minimum}s, rà nhịp chuyển.")
        if duration > limit + 0.05:
            errors.append(f"{span['sid']} ({span['start']:.1f}s): giữ ảnh {duration:.1f}s > {limit}s, tách tại hành động mới.")
    for value, bounds, unit in [(elapsed / 60, profile["structure_modes"]["single_arc"]["duration_min"], "phút"),
                                (count, cfg["episode_images"], "ảnh")]:
        if not bounds[0] <= value <= bounds[1]:
            warnings.append(f"{value:.1f} {unit} ngoài khoảng tham khảo {bounds}. Ưu tiên diễn biến truyện.")
    for event in ("conflict", "consequence", "resolution"):
        if event not in events:
            warnings.append(f"Chưa đánh dấu story_event={event}.")
    if events.get("conflict", 0) >= opening:
        warnings.append("Xung đột xuất hiện sau đoạn mở.")
    if events.get("consequence", 0) > elapsed * cfg["first_consequence_by_fraction"]:
        warnings.append("Hệ quả đầu tiên đến muộn. Rà lại hồi tưởng và lời giải thích lặp.")
    return result


MIN_UNIQUE_DETAILS = 3
DEFAULT_FICTION_DISCLAIMER_JA = (
    "※この物語はフィクションです。登場する人物・団体・名称等は架空のものであり、実在のものとは関係ありません。"
)
DEFAULT_BANNED_IMAGE_TERMS = ("text", "texts", "kanji", "subtitle", "subtitles", "letters", "lettering", "caption", "captions")
_NEGATION_WORDS = ("no", "without", "not", "never", "zero")


def channel_content_type(dna: dict[str, Any] | None) -> str:
    prof = (dna or {}).get("story_production_profile")
    if isinstance(prof, dict):
        return str(prof.get("content_type") or "").strip().lower()
    return ""


def plan_content_type(plan: dict[str, Any] | None) -> str:
    p = plan or {}
    raw = p.get("content_type")
    if not raw and isinstance(p.get("originality_declaration"), dict):
        raw = p["originality_declaration"].get("content_type")
    return str(raw or "").strip().lower()


def is_original_fiction(plan: dict[str, Any] | None, dna: dict[str, Any] | None = None) -> bool:
    """True only when the channel config declares original_fiction (a plan alone cannot opt in)."""
    if dna is None:
        cid = str((plan or {}).get("channel_id") or "").strip()
        if not cid:
            return False
        try:
            from channel_manager import load_channel_dna

            dna = load_channel_dna(cid)
        except Exception:
            return False
    return channel_content_type(dna) == ORIGINAL_FICTION


def _ypp_cfg(dna: dict[str, Any] | None) -> dict[str, Any]:
    prof = (dna or {}).get("story_production_profile")
    if isinstance(prof, dict) and isinstance(prof.get("ypp_guard"), dict):
        return prof["ypp_guard"]
    return {}


def find_banned_image_terms(prompt: str, banned_terms: tuple[str, ...] | list[str]) -> list[str]:
    """Return banned terms used affirmatively; terms inside a negation clause ("no text, letters, or logos") are allowed."""
    hits: list[str] = []
    low = (prompt or "").lower()
    for term in banned_terms:
        t = str(term).strip().lower()
        if not t:
            continue
        for m in re.finditer(rf"(?<![a-z]){re.escape(t)}(?![a-z])", low):
            clause_start = max(low.rfind(sep, 0, m.start()) for sep in (".", "!", "?", ";", "\n")) + 1
            before_clause = low[clause_start : m.start()]
            # Allow both short local negations ("no on-screen text") and comma-separated negation lists ("no text, letters, or logos")
            words = re.findall(r"[a-z]+", before_clause)
            local_ok = any(w in _NEGATION_WORDS for w in words[-4:])
            list_ok = bool(words) and any(w in _NEGATION_WORDS for w in words) and len(words) <= 14
            if local_ok or list_ok:
                continue
            hits.append(t)
            break
    return hits


def _iter_image_prompts(plan: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for i, sc in enumerate(plan.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("scene_id") or sc.get("id") or f"scenes[{i}]")
        if sc.get("image_prompt_en"):
            out.append((f"{sid}.image_prompt_en", str(sc["image_prompt_en"])))
        for j, sh in enumerate(sc.get("shots") or []):
            if isinstance(sh, dict) and sh.get("image_prompt_en"):
                out.append((f"{sid}.shots[{j}].image_prompt_en", str(sh["image_prompt_en"])))
    thumb = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
    if thumb.get("background_prompt_en"):
        out.append(("thumbnail.background_prompt_en", str(thumb["background_prompt_en"])))
    return out


def audit_original_fiction(plan: dict[str, Any], dna: dict[str, Any] | None = None) -> dict[str, Any]:
    """Audit a story plan / story_package. Returns {applies, passed, errors, warnings, stats}."""
    errors: list[str] = []
    warnings: list[str] = []
    claimed = plan_content_type(plan)
    channel_type = channel_content_type(dna) if dna is not None else ""
    applies = channel_type == ORIGINAL_FICTION if dna is not None else claimed == ORIGINAL_FICTION

    if claimed == ORIGINAL_FICTION and dna is not None and channel_type != ORIGINAL_FICTION:
        errors.append(
            "[FICTION-CHANNEL-MISMATCH] Plan tự khai `content_type: original_fiction` trên kênh không khai báo "
            "`story_production_profile.content_type = original_fiction` — không được dùng nhãn hư cấu để né kiểm tra nguồn."
        )
        return {"applies": False, "passed": False, "errors": errors, "warnings": warnings, "stats": {}}

    if not applies:
        return {"applies": False, "passed": True, "errors": [], "warnings": [], "stats": {}}

    ypp = _ypp_cfg(dna)
    min_details = int(ypp.get("require_originality_declaration_min_unique_details") or MIN_UNIQUE_DETAILS)
    banned_terms = tuple(ypp.get("banned_image_prompt_terms") or DEFAULT_BANNED_IMAGE_TERMS)
    disclaimer = str(ypp.get("fiction_disclaimer_ja") or DEFAULT_FICTION_DISCLAIMER_JA).strip()

    # 1. Content type + originality declaration
    if claimed and claimed != ORIGINAL_FICTION:
        errors.append(f"[FICTION-CONTENT-TYPE] Kênh truyện hư cấu nhưng plan khai `content_type: {claimed}`.")
    decl = plan.get("originality_declaration")
    unique_details: list[str] = []
    if not isinstance(decl, dict):
        errors.append("[FICTION-DECLARATION] Thiếu khối `originality_declaration`.")
    else:
        if str(decl.get("content_type") or "").strip().lower() != ORIGINAL_FICTION:
            errors.append("[FICTION-DECLARATION] `originality_declaration.content_type` phải là `original_fiction`.")
        seen: set[str] = set()
        for d in decl.get("unique_details") or []:
            s = str(d or "").strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                unique_details.append(s)
        if len(unique_details) < min_details:
            errors.append(
                f"[FICTION-DECLARATION] `unique_details` cần ≥ {min_details} chi tiết riêng không trùng nhau (hiện có {len(unique_details)})."
            )
        if str(decl.get("real_entity_check") or "").strip().lower() != "verified_fictional":
            errors.append("[FICTION-DECLARATION] `real_entity_check` phải là `verified_fictional`.")

    # 2. Image prompts must not ask for text
    prompts = _iter_image_prompts(plan)
    for loc, prompt in prompts:
        hits = find_banned_image_terms(prompt, banned_terms)
        if hits:
            errors.append(f"[FICTION-IMAGE-TEXT] `{loc}` chứa từ khóa sinh chữ {hits} — ảnh nền phải không có chữ.")

    # 2b. Image prompts must not pull the locked art style elsewhere (photo / 3D / watercolor...)
    banned_style = tuple(_visual_cfg(dna).get("banned_style_terms") or ())
    if banned_style:
        for loc, prompt in prompts:
            hits = find_banned_image_terms(prompt, banned_style)
            if hits:
                errors.append(
                    f"[FICTION-IMAGE-STYLE] `{loc}` chứa từ khóa lệch phong cách đã khóa {hits} — "
                    "xóa khỏi prompt, phong cách do style_prefix_en của kênh quyết định."
                )

    # 3. Character visual anchors
    characters = plan.get("characters") if isinstance(plan.get("characters"), list) else []
    anchors = {
        str(c.get("id") or "").strip(): str(c.get("visual_anchor_en") or "").strip()
        for c in characters
        if isinstance(c, dict) and str(c.get("id") or "").strip()
    }
    for i, sc in enumerate(plan.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("scene_id") or sc.get("id") or f"scenes[{i}]")
        for cid in sc.get("characters_present") or []:
            cid_s = str(cid or "").strip()
            if cid_s not in anchors:
                errors.append(f"[FICTION-CHARACTER] `{sid}` gọi nhân vật `{cid_s}` không có trong `characters[]`.")
            elif not anchors[cid_s]:
                errors.append(f"[FICTION-CHARACTER] Nhân vật `{cid_s}` thiếu `visual_anchor_en` (khóa ngoại hình).")
        dlg_turns = sc.get("dialogue_turns")
        if isinstance(dlg_turns, list) and dlg_turns:
            turn_texts: list[str] = []
            for t_idx, t_obj in enumerate(dlg_turns):
                if not isinstance(t_obj, dict):
                    errors.append(f"[FICTION-VOICE-CAST] `{sid}.dialogue_turns[{t_idx}]` không phải object.")
                    continue
                spk_id = str(t_obj.get("speaker") or "narrator").strip() or "narrator"
                if spk_id != "narrator" and spk_id not in anchors:
                    errors.append(
                        f"[FICTION-VOICE-CAST] `{sid}.dialogue_turns[{t_idx}]` gán người nói `{spk_id}` không có trong `characters[]`."
                    )
                turn_texts.append(str(t_obj.get("text") or ""))
            norm_ws = lambda s: re.sub(r"\s+", "", s)  # noqa: E731
            sc_narr = str(sc.get("narration") or sc.get("narration_ja") or "")
            if sc_narr and norm_ws("".join(turn_texts)) != norm_ws(sc_narr):
                errors.append(
                    f"[FICTION-VOICE-CAST] `{sid}` có `dialogue_turns` không khớp nguyên văn với `narration` (nguy cơ lệch phụ đề)."
                )

    voice_cast = plan.get("voice_cast")
    if isinstance(voice_cast, dict):
        for role_id, spec in voice_cast.items():
            rk = str(role_id or "").strip()
            if rk and rk != "narrator" and rk not in anchors:
                errors.append(f"[FICTION-VOICE-CAST] `voice_cast.{rk}` không khớp `characters[].id` nào.")
            if not isinstance(spec, (dict, str, int)) or (
                isinstance(spec, dict) and not str(spec.get("speaker") or spec.get("voice") or "").strip()
            ):
                errors.append(f"[FICTION-VOICE-CAST] `voice_cast.{rk}` thiếu tên `speaker` / `voice`.")

    # 4. Fiction disclaimer in the published description
    desc_blob = "\n".join(str(plan.get(k) or "") for k in ("video_description", "source_disclaimer"))
    norm = lambda s: re.sub(r"\s+", "", s)  # noqa: E731
    if norm(disclaimer) not in norm(desc_blob):
        errors.append(
            "[FICTION-DISCLAIMER] Mô tả thiếu câu miễn trừ hư cấu — đặt vào `source_disclaimer`: " + disclaimer
        )

    # 5. AI disclosure (AI voice + AI illustrations)
    if ypp.get("ai_disclosure_altered_synthetic", True):
        ai = plan.get("ai_disclosure") if isinstance(plan.get("ai_disclosure"), dict) else {}
        if ai.get("has_realistic_synthetic_media") is not True:
            errors.append(
                "[FICTION-AI-DISCLOSURE] Kênh truyện dùng giọng + ảnh AI: bắt buộc `ai_disclosure.has_realistic_synthetic_media: true`."
            )

    if not prompts:
        warnings.append("[FICTION-IMAGE-TEXT] Chưa có `image_prompt_en` nào để kiểm tra.")

    pacing = audit_story_pacing(plan, dna)
    errors.extend("[FICTION-PACING] " + msg for msg in pacing["errors"])
    warnings.extend("[FICTION-PACING] " + msg for msg in pacing["warnings"])
    return {
        "applies": True,
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            **pacing["stats"],
            "unique_details": len(unique_details),
            "image_prompts_checked": len(prompts),
            "characters": len(anchors),
        },
    }


# --------------------------------------------------------------------------------------------
# Cross-episode illustration reuse (Inauthentic Content guard)
# --------------------------------------------------------------------------------------------

DEFAULT_MIN_UNIQUE_IMAGES = 5
DEFAULT_REUSE_MAX_HAMMING = 6  # dHash 64-bit: <= 6 bits different == same picture (re-encode / resize / light crop)
_IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp")
_HASH_CACHE_NAME = "illustration_dhash.json"


def _visual_cfg(dna: dict[str, Any] | None) -> dict[str, Any]:
    prof = (dna or {}).get("story_production_profile")
    if isinstance(prof, dict) and isinstance(prof.get("visual"), dict):
        return prof["visual"]
    return {}


def dhash64(path: Path) -> int:
    """64-bit difference hash (9x8 grayscale, horizontal gradient)."""
    from PIL import Image

    with Image.open(path) as im:
        g = im.convert("L").resize((9, 8), Image.LANCZOS)
        px = list(g.tobytes())  # mode "L": 1 byte per pixel
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (1 if px[row * 9 + col] < px[row * 9 + col + 1] else 0)
    return bits


def hamming64(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def plan_illustration_paths(plan: dict[str, Any]) -> list[str]:
    """Distinct illustration paths used by the plan's shots (+ thumbnail background), in order."""
    out: list[str] = []
    seen: set[str] = set()
    for sc in plan.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        for sh in sc.get("shots") or []:
            p = str((sh or {}).get("source_image_path") or "").strip() if isinstance(sh, dict) else ""
            if p and p not in seen:
                seen.add(p)
                out.append(p)
    return out


def _episode_image_files(ep_root: Path) -> list[Path]:
    src = ep_root / "sources"
    files: list[Path] = []
    ill = src / "illustrations"
    if ill.is_dir():
        files += [p for p in sorted(ill.iterdir()) if p.suffix.lower() in _IMG_EXTS]
    for ext in _IMG_EXTS:
        tb = src / f"thumbnail_bg{ext}"
        if tb.is_file():
            files.append(tb)
    return files


class _HashCache:
    def __init__(self, path: Path | None):
        self.path = path
        self.data: dict[str, int] = {}
        self.dirty = False
        if path and path.is_file():
            try:
                self.data = {k: int(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
            except (OSError, ValueError, json.JSONDecodeError):
                self.data = {}

    def get(self, p: Path) -> int | None:
        try:
            st = p.stat()
        except OSError:
            return None
        key = f"{p.resolve()}|{st.st_size}|{st.st_mtime_ns}"
        if key in self.data:
            return self.data[key]
        try:
            h = dhash64(p)
        except Exception:
            return None
        self.data[key] = h
        self.dirty = True
        return h

    def save(self) -> None:
        if not (self.path and self.dirty):
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError:
            pass


def audit_illustration_reuse(
    plan: dict[str, Any],
    dna: dict[str, Any] | None,
    episode_root: Path,
    *,
    channel_runs_dir: Path | None = None,
) -> dict[str, Any]:
    """Block an episode whose illustrations are too few or copied from another episode of the channel.

    - `[FICTION-IMAGE-COUNT]`: fewer than `visual.min_unique_images_per_episode` distinct illustrations.
    - `[FICTION-IMAGE-REUSE]`: an illustration / thumbnail background of this episode is a near-copy
      (dHash Hamming <= `visual.illustration_reuse_max_hamming`) of one used in another episode.
    Missing image files (not generated yet) are a warning, not an error.
    """
    errors: list[str] = []
    warnings: list[str] = []
    if channel_content_type(dna) != ORIGINAL_FICTION:
        return {"applies": False, "passed": True, "errors": [], "warnings": [], "stats": {}}

    vis = _visual_cfg(dna)
    min_unique = int(vis.get("min_unique_images_per_episode") or DEFAULT_MIN_UNIQUE_IMAGES)
    max_ham = int(vis.get("illustration_reuse_max_hamming") if vis.get("illustration_reuse_max_hamming") is not None else DEFAULT_REUSE_MAX_HAMMING)

    episode_root = episode_root.resolve()
    used = plan_illustration_paths(plan)
    if len(used) < min_unique:
        errors.append(
            f"[FICTION-IMAGE-COUNT] Tập chỉ dùng {len(used)} ảnh minh họa khác nhau — cần ≥ {min_unique} ảnh riêng "
            "để mỗi tập có hình ảnh của chính nó (chính sách Inauthentic Content)."
        )

    thumb = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
    def _resolve_ep_img(raw_p: str) -> Path:
        cand = Path(raw_p)
        return cand if cand.is_absolute() else (episode_root / cand).resolve()

    own_paths = [_resolve_ep_img(p) for p in used]
    if str(thumb.get("bg_image_path") or "").strip():
        own_paths.append(_resolve_ep_img(str(thumb["bg_image_path"])))
    existing = [p for p in own_paths if p.is_file()]
    missing = len(own_paths) - len(existing)
    if missing:
        warnings.append(f"[FICTION-IMAGE-REUSE] {missing} ảnh chưa có trên đĩa — chưa so được độ giống với các tập khác.")

    runs_dir = (channel_runs_dir or episode_root.parent).resolve()
    cache = _HashCache(runs_dir / "_cache" / _HASH_CACHE_NAME)
    others: list[tuple[str, Path, int]] = []
    if runs_dir.is_dir():
        for ep in sorted(p for p in runs_dir.iterdir() if p.is_dir() and not p.name.startswith("_")):
            if ep.resolve() == episode_root:
                continue
            for f in _episode_image_files(ep):
                h = cache.get(f)
                if h is not None:
                    others.append((ep.name, f, h))

    reused = 0
    for p in existing:
        h = cache.get(p)
        if h is None:
            continue
        best: tuple[int, str, Path] | None = None
        for ep_name, f, oh in others:
            d = hamming64(h, oh)
            if d <= max_ham and (best is None or d < best[0]):
                best = (d, ep_name, f)
        if best:
            reused += 1
            errors.append(
                f"[FICTION-IMAGE-REUSE] `{p.name}` gần như trùng ảnh `{best[2].name}` của tập `{best[1]}` "
                f"(dHash lệch {best[0]}/64 bit ≤ {max_ham}) — mỗi tập phải có ảnh minh họa riêng."
            )
    cache.save()

    return {
        "applies": True,
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "unique_images": len(used),
            "min_unique_images": min_unique,
            "checked_files": len(existing),
            "compared_against": len(others),
            "reused": reused,
        },
    }
