#!/usr/bin/env python3
"""
Broadcast Motion & Visual Mix Compliance Guard (`graphics_guard.py`)

Enforces `broadcast-motion-director` & channel visual-mix standards in code:
  1. Whitelist Remotion compositions, chart types (Strict Chart Grammar), and editorial palettes.
  2. Blocks AI-slop aesthetics: cyber dark-blue gradients (`#0d131f`, `#070a10`), neon colors,
     emoji icons, oversized rounded cards (`borderRadius >= 20`), `linear` easing, and `idleWobble`.
  3. Enforces Real B-roll vs Synthetic/Slide/Static visual mix ratio per channel policy.
  4. Blocks oversized static/graphics/map shots exceeding `max_single_cut_sec`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from project_isolation import is_trusted_generated_manifest

DEFAULT_ALLOWED_COMPOSITIONS = frozenset(
    {
        "KineticHeadline",
        "MetricCounter",
        "EditorialVersus",
        "QuoteCard",
        "TimelineMilestone",
    }
)

DEFAULT_ALLOWED_CHART_TYPES = frozenset(
    {
        "bar",
        "horizontal_bar",
        "line",
        "donut",
        "ranking",
        "stacked_bar",
        "flow",
        "chart_diverge",
        "press_highlight",
        "mechanism_flow",
        "ratio_grid",
        "dossier_card",
        "geo_map",
        "archival_clean",
    }
)

FORBIDDEN_CHART_TYPES = frozenset(
    {
        "numbered_grid",
        "calendar_grid",
        "radar",
        "spider",
        "3d_pie",
        "3d_bar",
        "pie_3d",
        "gauge",
        "heatmap_calendar",
        "word_cloud",
    }
)

DEFAULT_ALLOWED_PALETTES = frozenset(
    {
        "editorial_print",
        "tactile_doc_dark",
        "dark_editorial",
        "obsidian_0d1117",
        "archival_dossier",
        "transparent_overlay",
        "editorial_light",
    }
)

# Per-genre Production Archetypes — decouples non-commentary channels from `goc_nhin_vu` editorial defaults
PRODUCTION_ARCHETYPE_DEFAULTS: dict[str, dict[str, Any]] = {
    "editorial_commentary": {
        "enforce_broadcast_motion_guard": True,
        "min_real_broll_ratio": 0.0,
        "max_synthetic_slide_ratio": 1.0,
        "max_static_image_ratio": 0.15,
        "max_consecutive_static_shots": 2,
        "allow_long_ambient_shots": False,
        "extra_palettes": frozenset(),
    },
    "documentary_broll": {
        "enforce_broadcast_motion_guard": True,
        "min_real_broll_ratio": 0.50,
        "max_synthetic_slide_ratio": 0.50,
        "max_static_image_ratio": 0.25,
        "max_consecutive_static_shots": 3,
        "allow_long_ambient_shots": False,
        "extra_palettes": frozenset({"cinematic_warm", "natural_earth", "minimal_clean"}),
    },
    "map_motion_doc": {
        "enforce_broadcast_motion_guard": True,
        "min_real_broll_ratio": 0.25,
        "max_synthetic_slide_ratio": 0.75,
        "max_static_image_ratio": 0.25,
        "max_consecutive_static_shots": 6,
        "allow_long_ambient_shots": False,
        "extra_palettes": frozenset({"cartography_light", "cartography_dark", "minimal_clean"}),
    },
    "explainer_motion_2d": {
        "enforce_broadcast_motion_guard": True,
        "min_real_broll_ratio": 0.0,
        "max_synthetic_slide_ratio": 1.0,
        "max_static_image_ratio": 0.35,
        "max_consecutive_static_shots": 0,
        "allow_long_ambient_shots": False,
        "extra_palettes": frozenset(
            {"health_calm", "finance_clean", "science_slate", "minimal_clean", "warm_paper"}
        ),
    },
    "illustrated_storytelling": {
        "enforce_broadcast_motion_guard": True,
        "min_real_broll_ratio": 0.0,
        "max_synthetic_slide_ratio": 1.0,
        "max_static_image_ratio": 1.0,
        "max_consecutive_static_shots": 0,
        "allow_long_ambient_shots": False,
        "extra_palettes": frozenset(
            {"noir_mystery", "warm_storybook", "stoic_monochrome", "cinematic_warm"}
        ),
    },
    "audio_first_ambient": {
        "enforce_broadcast_motion_guard": False,
        "min_real_broll_ratio": 0.0,
        "max_synthetic_slide_ratio": 1.0,
        "max_static_image_ratio": 1.0,
        "max_consecutive_static_shots": 0,
        "allow_long_ambient_shots": True,
        "extra_palettes": frozenset(
            {"noir_mystery", "warm_storybook", "sleep_dusk", "minimal_clean"}
        ),
    },
}


def resolve_archetype_policy(dna: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Resolve channel production archetype defaults without breaking legacy channel configs."""
    comp_policy = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    raw_arch = str(
        comp_policy.get("production_archetype")
        or dna.get("production_archetype")
        or "editorial_commentary"
    ).strip().lower()
    if raw_arch not in PRODUCTION_ARCHETYPE_DEFAULTS:
        raw_arch = "editorial_commentary"
    return raw_arch, PRODUCTION_ARCHETYPE_DEFAULTS[raw_arch]

FORBIDDEN_AI_SLOP_COLORS = (
    "#0d131f",
    "#070a10",
    "#00ffff",
    "#00ffcc",
    "#ff00ff",
    "#39ff14",
    "#38bdf8",
    "#18253a",
    "#090d13",
    "#4eff8e",
    "#52ff98",
    "#2ed4a8",
    "#ff5858",
)

FORBIDDEN_OVERLAY_MODES_EDITORIAL = frozenset({"unit_grid"})

# Quantitative charts / maps vs generic text/progress cards (prevents 38-card single-template monoculture like ep13)
TRUE_QUANT_CHART_TEMPLATES = frozenset(
    {
        "bar",
        "horizontal_bar",
        "line",
        "donut",
        "ranking",
        "stacked_bar",
        "chart_diverge",
        "geo_map",
        "bar_chart",
        "line_chart",
        "donut_breakdown",
        "sankey_flow",
        "map_zoom",
        "metriccounter",
        "editorialversus",
        "spec_counter",
        "versus_split",
        "reticle_stat",
    }
)

GENERIC_TEXT_CARD_TEMPLATES = frozenset(
    {
        "battlecry_backdrop_progress",
        "chapter_card",
        "kineticheadline",
        "quotecard",
        "timelinemilestone",
        "dossier_card",
        "press_highlight",
        "mechanism_flow",
    }
)

_RENDERER_SLOP_HEX_RE = re.compile(
    r"#(?:0d131f|070a10|00ffff|00ffcc|ff00ff|39ff14|38bdf8|18253a|090d13)\b",
    re.I,
)
_RENDERER_SLOP_RGB_RE = re.compile(
    r"\(\s*(?:78\s*,\s*255\s*,\s*142|82\s*,\s*255\s*,\s*152|46\s*,\s*212\s*,\s*168|255\s*,\s*88\s*,\s*88)\s*\)"
)
_RENDERER_PY_RADIUS_RE = re.compile(r"rounded_rectangle\([^)]*\bradius\s*=\s*(?:2[0-9]|3[0-9])\b")
_RENDERER_CSS_RADIUS_RE = re.compile(r"border-radius\s*:\s*(?:2[0-9]|3[0-9])px\b", re.I)
_RENDERER_WEB_CYBER_RE = re.compile(r"(?:\bambient-orb\b|\borb-[ab]\b|28px\s+28px)")


def audit_graphics_renderers_for_ai_slop(src_dir: Path | None = None) -> list[str]:
    """Static gate blocking AI-slop neon/glass/SaaS card regressions inside graphic renderers."""
    base = Path(src_dir) if src_dir is not None else Path(__file__).resolve().parent
    issues: list[str] = []
    targets = [
        ("tactical_graphics.py", True),
        ("web_graphics.py", False),
        ("editorial_graphics.py", False),
    ]
    for fname, is_pil in targets:
        fpath = base / fname
        if not fpath.exists():
            continue
        for lineno, line in enumerate(fpath.read_text(encoding="utf-8").splitlines(), 1):
            m_hex = _RENDERER_SLOP_HEX_RE.search(line)
            if m_hex:
                issues.append(f"AI-SLOP HEX ({m_hex.group(0)}) tại {fname}:{lineno}")
            m_rgb = _RENDERER_SLOP_RGB_RE.search(line)
            if m_rgb:
                issues.append(f"AI-SLOP NEON RGB {m_rgb.group(0)} tại {fname}:{lineno}")
            if is_pil:
                if _RENDERER_PY_RADIUS_RE.search(line):
                    issues.append(f"AI-SLOP GLASS RADIUS>=20 tại {fname}:{lineno}")
            else:
                if _RENDERER_CSS_RADIUS_RE.search(line):
                    issues.append(f"AI-SLOP CSS RADIUS>=20px tại {fname}:{lineno}")
                m_web = _RENDERER_WEB_CYBER_RE.search(line)
                if m_web:
                    issues.append(f"AI-SLOP CYBER DECORATION ({m_web.group(0)}) tại {fname}:{lineno}")
    return issues

# Excludes editorial symbols like →←↑↓▲▼≥≤•✓✖★☆§°€£¥₫
EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\U00002600-\U00002604\U00002614-\U00002615"
    r"\U00002648-\U00002653\U0000267F\U00002693\U000026A1\U000026AA-\U000026AB"
    r"\U000026BD-\U000026BE\U000026C4-\U000026C5\U000026CE\U000026D4\U000026EA"
    r"\U000026F2-\U000026F5\U000026FA\U000026FD\U00002705\U0000270A-\U0000270B"
    r"\U00002728\U0000274C\U0000274E\U00002753-\U00002755\U00002757"
    r"\U00002795-\U00002797\U000027B0\U000027BF]",
    flags=re.UNICODE,
)


def _scan_ai_slop_in_obj(
    obj: Any,
    *,
    location: str,
    allowed_palettes: frozenset[str],
    violations: list[str],
) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl in ("palette", "theme") and isinstance(v, str) and v.strip():
                pv = v.strip().lower()
                if pv not in allowed_palettes:
                    violations.append(
                        f"AI-SLOP PALETTE tại {location}: `{k}='{v}'` không thuộc bảng màu chuẩn {sorted(allowed_palettes)}."
                    )
            elif kl in ("borderradius", "border_radius") and isinstance(v, (int, float)):
                if float(v) >= 20.0:
                    violations.append(
                        f"AI-SLOP BO GÓC LỚN tại {location}: `{k}={v}` (>= 20px bị cấm theo chuẩn Broadcast Motion)."
                    )
            elif kl == "easing" and isinstance(v, str) and v.strip().lower() == "linear":
                violations.append(
                    f"AI-SLOP EASING tại {location}: `easing='linear'` bị cấm (dùng cubic-bezier hoặc spring)."
                )
            elif kl in ("idlewobble", "idle_wobble", "wobble", "float_idle", "glow_pill", "cyber_grid") and bool(v) is True:
                violations.append(
                    f"AI-SLOP EFFECT tại {location}: `{k}=true` bị cấm theo chuẩn Broadcast Motion."
                )
            elif isinstance(v, str):
                sv = v.strip()
                if sv and EMOJI_RE.search(sv):
                    violations.append(
                        f"AI-SLOP EMOJI tại {location}.{k}: phát hiện emoji trong '{sv[:50]}' (cấm dùng emoji làm icon)."
                    )
                low_sv = sv.lower()
                for c_hex in FORBIDDEN_AI_SLOP_COLORS:
                    if c_hex in low_sv:
                        violations.append(
                            f"AI-SLOP COLOR tại {location}.{k}: phát hiện màu cyber/neon bị cấm '{c_hex}'."
                        )
            elif isinstance(v, (dict, list)):
                _scan_ai_slop_in_obj(v, location=f"{location}.{k}", allowed_palettes=allowed_palettes, violations=violations)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            if isinstance(item, str):
                if EMOJI_RE.search(item):
                    violations.append(
                        f"AI-SLOP EMOJI tại {location}[{idx}]: phát hiện emoji trong '{item[:50]}'."
                    )
                low_it = item.lower()
                for c_hex in FORBIDDEN_AI_SLOP_COLORS:
                    if c_hex in low_it:
                        violations.append(
                            f"AI-SLOP COLOR tại {location}[{idx}]: phát hiện màu cyber/neon bị cấm '{c_hex}'."
                        )
            elif isinstance(item, (dict, list)):
                _scan_ai_slop_in_obj(item, location=f"{location}[{idx}]", allowed_palettes=allowed_palettes, violations=violations)


def _classify_red_accent(ko: dict[str, Any]) -> tuple[bool, bool]:
    """
    Returns `(is_red_accent, is_garish_neon_red)` for a `kinetic_overlay` dict.
    Enforces the 75/20/5 Anti-Red-Overuse rule: blocks screaming pure red (`#FF0000` / `#E60012`)
    and caps muted editorial red (`#C84B31`) at `<= 25%` of graphic shots & max 2 consecutive shots.
    """
    rgb = ko.get("accent_rgb")
    if isinstance(rgb, (list, tuple)) and len(rgb) >= 3:
        try:
            r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
            if r >= 225 and g <= 40 and b <= 40:
                return True, True
            if r >= 175 and (r - g) >= 65 and (r - b) >= 65:
                return True, False
        except Exception:
            pass
    for ck in ("accent_color", "color", "secondary_color"):
        cv = str(ko.get(ck) or "").strip().lower()
        if cv in ("#ff0000", "#e60012", "#ff1111", "#ff0033"):
            return True, True
        if cv in ("#ef4444", "#dc2626", "#c81e28", "#c84b31", "#b83b2a", "#b91c1c"):
            return True, False
    return False, False


def _read_manifest_cached(src_path: str, cache: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if not src_path:
        return {}
    parent_key = str(Path(src_path).parent)
    if parent_key not in cache:
        mf_path = Path(src_path).parent / "manifest.json"
        if mf_path.exists():
            try:
                cache[parent_key] = json.loads(mf_path.read_text(encoding="utf-8"))
            except Exception:
                cache[parent_key] = {}
        else:
            cache[parent_key] = {}
    return cache[parent_key]


_HF_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")


def estimate_hyperframes_min_hold_sec(spec: dict[str, Any]) -> tuple[float, int]:
    """
    Estimate minimum safe reading hold (seconds) and total readable non-space characters
    across primary text fields of a HyperFrames clip/overlay spec.
    """
    props = spec.get("props") if isinstance(spec.get("props"), dict) else spec
    if not isinstance(props, dict):
        return 0.0, 0
    fields = ("headline", "title", "subtitle", "body", "highlight", "excerpt", "sublabel", "subtext")
    parts: list[str] = []
    for k in fields:
        v = props.get(k)
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
    joined = " ".join(parts)
    cjk = 0
    other = 0
    for ch in joined:
        if ch.isspace():
            continue
        if _HF_CJK_RE.match(ch):
            cjk += 1
        else:
            other += 1
    total_chars = cjk + other
    if total_chars == 0:
        return 0.0, 0
    est = round(max(1.5, cjk / 4.5 + other / 15.0 + 1.1), 2)
    return est, total_chars


def audit_graphics_and_visual_mix(
    plan: dict[str, Any],
    dna: dict[str, Any],
    clips: list[dict[str, Any]],
    *,
    max_allowed_cut: float,
    min_cuts: int,
) -> dict[str, Any]:
    """
    Audits broadcast-motion compliance (`remotion`, `visual_layer`, `kinetic_overlay`, `thumbnail`, `callouts`)
    and enforces Real B-roll vs Synthetic/Slide/Static visual mix ratios per channel DNA.
    """
    comp_policy = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    archetype_name, arch_defaults = resolve_archetype_policy(dna)
    enforce_motion = bool(
        comp_policy.get("enforce_broadcast_motion_guard", arch_defaults["enforce_broadcast_motion_guard"])
    )
    allow_long_ambient = bool(
        comp_policy.get("allow_long_ambient_shots", arch_defaults["allow_long_ambient_shots"])
    )

    allowed_comps = frozenset(
        str(x).strip()
        for x in (comp_policy.get("allowed_remotion_compositions") or DEFAULT_ALLOWED_COMPOSITIONS)
        if str(x).strip()
    )
    allowed_charts = frozenset(
        str(x).strip().lower()
        for x in (comp_policy.get("allowed_chart_types") or DEFAULT_ALLOWED_CHART_TYPES)
        if str(x).strip()
    )
    default_palettes_for_arch = DEFAULT_ALLOWED_PALETTES | arch_defaults["extra_palettes"]
    allowed_palettes = frozenset(
        str(x).strip().lower()
        for x in (comp_policy.get("allowed_palettes") or default_palettes_for_arch)
        if str(x).strip()
    )

    violations: list[str] = []
    warnings: list[str] = []

    if enforce_motion:
        for r_issue in audit_graphics_renderers_for_ai_slop():
            violations.append(f"RENDERER AI-SLOP GATE: {r_issue}")
        thumb = plan.get("thumbnail")
        if isinstance(thumb, dict):
            for k in ("kicker", "headline", "subline", "highlight_metric", "sub_badge"):
                val = str(thumb.get(k) or "").strip()
                if val and EMOJI_RE.search(val):
                    violations.append(
                        f"AI-SLOP EMOJI tại `thumbnail.{k}`: '{val[:50]}' (cấm emoji trên thumbnail)."
                    )
        for c_i, co in enumerate(plan.get("callouts") or [], 1):
            co_txt = str(co.get("text") if isinstance(co, dict) else co or "").strip()
            if co_txt and EMOJI_RE.search(co_txt):
                violations.append(f"AI-SLOP EMOJI tại `callouts[{c_i}]`: '{co_txt[:50]}'.")

    vis_rules = dna.get("visual_and_editing_rules") if isinstance(dna.get("visual_and_editing_rules"), dict) else {}
    tactile_cfg = (
        vis_rules.get("tactile_dossier_direction")
        if isinstance(vis_rules.get("tactile_dossier_direction"), dict)
        else {}
    )
    video_backed_only = bool(
        comp_policy.get("video_backed_overlay_only", tactile_cfg.get("video_backed_overlay_only", False))
    )
    video_format_early = str(plan.get("video_format") or "short_9x16").strip().lower()
    stream_cfg_early = (dna.get("dual_video_streams") or {}).get(video_format_early) or {}
    min_broll_early = float(
        stream_cfg_early.get(
            "min_real_broll_ratio",
            comp_policy.get("min_real_broll_ratio", arch_defaults["min_real_broll_ratio"]),
        )
    )
    cold_open_video_first_sec = (
        (15.0 if video_format_early == "long_16x9" else 5.0)
        if (enforce_motion and (video_backed_only or min_broll_early >= 0.45))
        else 0.0
    )
    opaque_card_templates = frozenset(
        {
            "chapter_card",
            "odometer",
            "odometer_stat",
            "quote_evidence_card",
            "article_highlighter",
            "kineticheadline",
            "quotecard",
        }
    )

    default_src = str(plan.get("source_video_path") or "").strip()
    manifest_cache: dict[str, dict[str, Any]] = {}
    real_sec = 0.0
    synth_sec = 0.0
    static_img_sec = 0.0
    frozen_static_sec = 0.0
    fullscreen_chart_shots = 0
    total_sec = 0.0
    cur_consec_static = 0
    max_consec_seen = 0
    cur_consec_frozen_static = 0
    max_consec_frozen_static = 0
    last_explicit_cam_motion = ""
    cur_consec_same_cam_motion = 0
    max_consec_same_cam_motion = 0
    max_consec_same_cam_label = ""
    cur_consec_synth = 0
    max_consec_synth_seen = 0
    overlay_shot_count = 0
    red_overlay_count = 0
    cur_consec_red = 0
    max_consec_red = 0
    synth_template_counts: dict[str, int] = {}
    last_card_template = ""
    cur_consec_same_card = 0
    max_consec_same_card = 0
    max_consec_same_card_name = ""

    for idx, cl in enumerate(clips, 1):
        loc = f"shot #{idx}"
        st = float(cl.get("start", 0.0))
        en = float(cl.get("end", 0.0))
        spd = max(0.5, float(cl.get("speed", 1.04)))
        if en > st:
            out_len = max(0.4, (en - st) / spd)
        else:
            out_len = max(0.4, float(cl.get("duration_sec") or cl.get("exact_out_dur") or 0.4) / spd)

        rem = cl.get("remotion") if isinstance(cl.get("remotion"), dict) else None
        hf = cl.get("hyperframes") if isinstance(cl.get("hyperframes"), dict) else None
        vl = cl.get("visual_layer") if isinstance(cl.get("visual_layer"), dict) else None
        if hf is None and vl and str(vl.get("type") or "").strip().lower() == "hyperframes":
            hf = vl
        ko = cl.get("kinetic_overlay") if isinstance(cl.get("kinetic_overlay"), dict) else None

        plan_mkt = str(
            plan.get("target_market")
            or dna.get("target_market")
            or dna.get("language")
            or "vi"
        ).strip().lower().split("-")[0]

        if hf or (ko and str(ko.get("engine") or "").strip().lower() == "hyperframes"):
            from hyperframes_renderer import enforce_hyperframes_map_policy

            hf_obj = hf or ko
            assert isinstance(hf_obj, dict)
            try:
                enforce_hyperframes_map_policy(
                    target_market=str(hf_obj.get("target_market") or plan_mkt),
                    template=hf_obj.get("template"),
                    composition_path=hf_obj.get("composition_path") or hf_obj.get("html"),
                    is_map=bool(hf_obj.get("is_map", False)),
                )
            except ValueError as map_err:
                violations.append(f"CHỦ QUYỀN BẢN ĐỒ TẠI {loc}: {map_err}")

            min_hold_est, char_cnt = estimate_hyperframes_min_hold_sec(hf_obj)
            if char_cnt >= 28 and out_len >= 0.5 and (out_len + 0.6) < min_hold_est:
                violations.append(
                    f"NGÂN SÁCH THỜI GIAN ĐỌC HYPERFRAMES TẠI {loc}: {char_cnt} ký tự cần ~{min_hold_est:.1f}s "
                    f"nhưng shot chỉ dài {out_len:.2f}s — hãy rút gọn chữ trên thẻ hoặc kéo dài shot."
                )
            if (
                enforce_motion
                and str(plan.get("video_format") or "").strip().lower() == "long_16x9"
                and total_sec < 25.0
                and char_cnt >= 68
            ):
                violations.append(
                    f"SƠ ĐỒ CHỮ NHỎ TRONG HOOK 25 GIÂY ĐẦU tại {loc} (t={total_sec:.1f}s, {char_cnt} ký tự): "
                    f"vùng 0–25s chỉ dùng B-roll thực tế hoặc 1 con số lớn đọc trong 1 giây, cấm đặt sơ đồ nhiều ô chữ nhỏ gây tụt giữ chân trên điện thoại!"
                )

        if enforce_motion:
            if hf:
                _scan_ai_slop_in_obj(
                    hf.get("props") if isinstance(hf.get("props"), dict) else hf,
                    location=f"{loc}.hyperframes",
                    allowed_palettes=allowed_palettes,
                    violations=violations,
                )
            if rem:
                comp = str(rem.get("composition") or rem.get("id") or "").strip()
                if comp and comp not in allowed_comps:
                    violations.append(
                        f"REMOTION NGOÀI WHITELIST tại {loc}: composition='{comp}' không nằm trong {sorted(allowed_comps)}."
                    )
                _scan_ai_slop_in_obj(rem.get("props") if isinstance(rem.get("props"), dict) else rem, location=f"{loc}.remotion", allowed_palettes=allowed_palettes, violations=violations)

            if vl:
                vl_type = str(vl.get("type") or "").strip().lower()
                if vl_type == "chart":
                    c_type = str(vl.get("chart_type") or (vl.get("spec") or {}).get("chart_type") or "").strip().lower()
                    if c_type in FORBIDDEN_CHART_TYPES or (c_type and c_type not in allowed_charts):
                        violations.append(
                            f"BIỂU ĐỒ NGOÀI CHUẨN (Strict Chart Grammar) tại {loc}: chart_type='{c_type}' bị cấm "
                            f"(chỉ dùng {sorted(allowed_charts)})."
                        )
                _scan_ai_slop_in_obj(vl, location=f"{loc}.visual_layer", allowed_palettes=allowed_palettes, violations=violations)

            if ko:
                ko_mode = str(ko.get("mode") or "").strip().lower()
                if ko_mode in FORBIDDEN_OVERLAY_MODES_EDITORIAL:
                    violations.append(
                        f"OVERLAY BỊ CẤM TRÊN KÊNH BIÊN TẬP tại {loc}.kinetic_overlay: mode='{ko_mode}' bị cấm (chỉ dùng đồ họa biên tập rõ nghĩa)."
                    )
                if ko_mode in ("bar_chart", "line_chart", "donut_breakdown"):
                    c_type = str(ko.get("chart_type") or "").strip().lower()
                    if c_type in FORBIDDEN_CHART_TYPES:
                        violations.append(
                            f"BIỂU ĐỒ NGOÀI CHUẨN tại {loc}.kinetic_overlay: chart_type='{c_type}' bị cấm."
                        )
                if video_backed_only and ko_mode not in ("map_zoom", "geo_map"):
                    ko_theme_low = str(ko.get("theme") or "dark_editorial").strip().lower()
                    if ko_mode in ("bar_chart", "line_chart", "donut_breakdown", "sankey_flow") and ko_theme_low != "transparent_overlay":
                        violations.append(
                            f"VI PHẠM VIDEO_BACKED_OVERLAY_ONLY tại {loc}.kinetic_overlay: kênh bật `video_backed_overlay_only: true` "
                            f"nên biểu đồ `{ko_mode}` bắt buộc dùng `theme: 'transparent_overlay'` đặt nổi trên B-roll quay thật (không dùng nền đặc '{ko.get('theme')}')."
                        )
                    elif len(clips) >= min_cuts and not str(cl.get("source_video_path") or default_src or "").strip():
                        violations.append(
                            f"VI PHẠM VIDEO_BACKED_OVERLAY_ONLY tại {loc}.kinetic_overlay: kênh bật `video_backed_overlay_only: true` "
                            f"nên overlay `{ko_mode}` bắt buộc có `source_video_path` (B-roll quay thật chạy nền phía dưới), cấm để trống thành thẻ slide!"
                        )
                _scan_ai_slop_in_obj(ko, location=f"{loc}.kinetic_overlay", allowed_palettes=allowed_palettes, violations=violations)
                overlay_shot_count += 1
                is_red, is_garish_red = _classify_red_accent(ko)
                if is_garish_red:
                    violations.append(
                        f"MÀU ĐỎ CHÓI BỊ CẤM (75/20/5 Anti-Red Gate) tại {loc}.kinetic_overlay: cấm đỏ tươi `#FF0000`/`#E60012` — chuyển sang Vàng Đồng `[240,189,79]`, Xanh Navy `[56,130,186]` hoặc Đỏ Đất tiết chế `#C84B31` `[200,75,49]`."
                    )
                if is_red:
                    red_overlay_count += 1
                    cur_consec_red += 1
                    if cur_consec_red > max_consec_red:
                        max_consec_red = cur_consec_red
                else:
                    cur_consec_red = 0

        src_raw = str(cl.get("source_video_path") or default_src or "").strip()
        img_raw = str(cl.get("source_image_path") or "").strip()
        sh_src_type = str(cl.get("source_type") or "").strip().lower()
        mf = _read_manifest_cached(src_raw, manifest_cache) if src_raw else {}
        mf_src_type = str(mf.get("source_type") or "").strip().lower()

        has_parallax_move = bool(cl.get("depth_parallax")) or str(cl.get("parallax_move") or "").strip().lower() not in ("", "none")
        is_static_img = bool(img_raw) and not bool(src_raw)
        is_parallax_illustration = (
            is_static_img
            and archetype_name == "illustrated_storytelling"
            and has_parallax_move
            and not (
                rem
                or hf
                or vl
                or sh_src_type in ("synthetic_card", "generated_editorial_graphics", "generated_tactical_hud")
            )
        )
        is_synth = False
        if is_parallax_illustration:
            # Animated 2.5D illustrations on illustrated_storytelling channels are governed by
            # max_static_image_ratio & max_allowed_cut, not misclassified as flat SVG/text slides.
            is_synth = False
        elif rem or hf or vl or img_raw or sh_src_type in ("synthetic_card", "generated_editorial_graphics", "generated_tactical_hud"):
            is_synth = True
        elif not src_raw:
            is_synth = True
        elif mf_src_type.startswith(("generated_", "synthetic")) or is_trusted_generated_manifest(mf)[0]:
            is_synth = True
        elif ko and str(ko.get("mode") or "").strip().lower() in {
            "map_zoom", "chapter_card", "parchment_diagram",
            "bar_chart", "line_chart", "sankey_flow", "donut_breakdown",
        } and not Path(src_raw).exists():
            is_synth = True

        is_fullscreen_chart = False
        if vl and str(vl.get("type") or "").strip().lower() in ("chart", "flow"):
            is_fullscreen_chart = True
        elif ko and str(ko.get("mode") or "").strip().lower() in {
            "bar_chart", "line_chart", "sankey_flow", "donut_breakdown",
        } and str(ko.get("theme") or "dark_editorial").strip().lower() != "transparent_overlay" and not src_raw:
            is_fullscreen_chart = True
        if is_fullscreen_chart:
            fullscreen_chart_shots += 1

        shot_start_sec = total_sec
        total_sec += out_len
        if is_static_img:
            static_img_sec += out_len
            cur_consec_static += 1
            if cur_consec_static > max_consec_seen:
                max_consec_seen = cur_consec_static

            explicit_cam = str(cl.get("camera_motion") or "").strip().lower()
            img_framing = str(cl.get("framing") or "auto").strip().lower()
            has_parallax = bool(cl.get("depth_parallax")) or str(cl.get("parallax_move") or "").strip().lower() not in ("", "none")
            is_frozen_img = (not has_parallax) and (
                explicit_cam in {"none", "static", "freeze", "off"} or img_framing == "blurred_frame"
            )
            if is_frozen_img:
                frozen_static_sec += out_len
                cur_consec_frozen_static += 1
                if cur_consec_frozen_static > max_consec_frozen_static:
                    max_consec_frozen_static = cur_consec_frozen_static
            else:
                cur_consec_frozen_static = 0

            if (not has_parallax) and explicit_cam and explicit_cam not in {"auto", "none", "static", "freeze", "off"}:
                if explicit_cam == last_explicit_cam_motion:
                    cur_consec_same_cam_motion += 1
                else:
                    last_explicit_cam_motion = explicit_cam
                    cur_consec_same_cam_motion = 1
                if cur_consec_same_cam_motion > max_consec_same_cam_motion:
                    max_consec_same_cam_motion = cur_consec_same_cam_motion
                    max_consec_same_cam_label = explicit_cam
            else:
                last_explicit_cam_motion = ""
                cur_consec_same_cam_motion = 0
        else:
            cur_consec_static = 0
            cur_consec_frozen_static = 0
            last_explicit_cam_motion = ""
            cur_consec_same_cam_motion = 0
        if is_synth:
            synth_sec += out_len
            cur_consec_synth += 1
            if cur_consec_synth > max_consec_synth_seen:
                max_consec_synth_seen = cur_consec_synth
            if not allow_long_ambient and out_len > max_allowed_cut + 0.4 and len(clips) >= min_cuts:
                violations.append(
                    f"SLIDE/ĐỒ HỌA TĨNH QUÁ DÀI tại {loc} ({out_len:.1f}s > {max_allowed_cut:.1f}s): "
                    f"cấm giữ 1 slide đồ họa/bản đồ/ảnh tĩnh quá lâu gây video dạng slide!"
                )
            gfx_tmpl = str(mf.get("template") or "").strip().lower()
            if not gfx_tmpl and rem:
                gfx_tmpl = str(rem.get("composition") or rem.get("id") or "").strip().lower()
            if not gfx_tmpl and hf:
                gfx_tmpl = str(hf.get("template") or hf.get("composition_path") or "").strip().lower()
            if not gfx_tmpl and vl:
                gfx_tmpl = str(
                    vl.get("chart_type") or (vl.get("spec") or {}).get("chart_type") or vl.get("type") or ""
                ).strip().lower()
            if not gfx_tmpl and ko:
                gfx_tmpl = str(ko.get("mode") or "").strip().lower()
            if gfx_tmpl:
                synth_template_counts[gfx_tmpl] = synth_template_counts.get(gfx_tmpl, 0) + 1
                is_quant_chart = gfx_tmpl in TRUE_QUANT_CHART_TEMPLATES or is_fullscreen_chart
                is_text_card = (
                    not is_quant_chart
                    and (gfx_tmpl in GENERIC_TEXT_CARD_TEMPLATES or mf_src_type == "generated_editorial_graphics")
                )
                if (
                    enforce_motion
                    and video_backed_only
                    and gfx_tmpl in opaque_card_templates
                    and not bool(mf.get("has_media_backdrop"))
                ):
                    violations.append(
                        f"VI PHẠM VIDEO_BACKED_OVERLAY_ONLY tại {loc}: thẻ slide nền đặc `{gfx_tmpl}` kiểu PowerPoint/AI bị cấm "
                        f"trên kênh bật `video_backed_overlay_only: true` — hãy đặt B-roll quay thật làm nền kèm `kinetic_overlay` "
                        f"(`theme: 'transparent_overlay'`, `bg_blur: true`) hoặc thanh định vị chương góc trên!"
                    )
                if is_quant_chart:
                    last_card_template = ""
                    cur_consec_same_card = 0
                elif is_text_card:
                    if gfx_tmpl == last_card_template:
                        cur_consec_same_card += 1
                    else:
                        last_card_template = gfx_tmpl
                        cur_consec_same_card = 1
                    if cur_consec_same_card > max_consec_same_card:
                        max_consec_same_card = cur_consec_same_card
                        max_consec_same_card_name = gfx_tmpl
            if (
                cold_open_video_first_sec > 0.0
                and len(clips) >= min_cuts
                and shot_start_sec < cold_open_video_first_sec
                and gfx_tmpl not in ("map_zoom", "geo_map")
            ):
                violations.append(
                    f"COLD OPEN BỊ CHẶN SLIDE/ẢNH TĨNH (Video-First Hook Gate) tại {loc} (t={shot_start_sec:.1f}s < {cold_open_video_first_sec:.0f}s): "
                    f"cấm mở màn bằng slide nền đặc `{gfx_tmpl or 'synthetic'}` hoặc ảnh tĩnh — 0–{cold_open_video_first_sec:.0f}s đầu bắt buộc vào thẳng B-roll quay thật sắc nét!"
                )
        else:
            if not is_parallax_illustration:
                real_sec += out_len
            elif not allow_long_ambient and out_len > max_allowed_cut + 0.4 and len(clips) >= min_cuts:
                violations.append(
                    f"SLIDE/ĐỒ HỌA TĨNH QUÁ DÀI tại {loc} ({out_len:.1f}s > {max_allowed_cut:.1f}s): "
                    f"cấm giữ 1 slide đồ họa/bản đồ/ảnh tĩnh quá lâu gây video dạng slide!"
                )
            cur_consec_synth = 0

    real_ratio = round(real_sec / total_sec, 4) if total_sec > 0 else 0.0
    synth_ratio = round(synth_sec / total_sec, 4) if total_sec > 0 else 0.0
    static_img_ratio = round(static_img_sec / total_sec, 4) if total_sec > 0 else 0.0
    frozen_static_ratio = round(frozen_static_sec / total_sec, 4) if total_sec > 0 else 0.0

    # Enforce Visual Mix ratios on full-length plans (avoid breaking tiny 1-clip unit fixtures)
    video_format = str(plan.get("video_format") or "short_9x16").strip().lower()
    stream_cfg = (dna.get("dual_video_streams") or {}).get(video_format) or {}
    min_broll = float(
        stream_cfg.get(
            "min_real_broll_ratio",
            comp_policy.get("min_real_broll_ratio", arch_defaults["min_real_broll_ratio"]),
        )
    )
    max_synth = float(
        stream_cfg.get(
            "max_synthetic_slide_ratio",
            comp_policy.get("max_synthetic_slide_ratio", arch_defaults["max_synthetic_slide_ratio"]),
        )
    )
    max_static_img = float(
        stream_cfg.get(
            "max_static_image_ratio",
            comp_policy.get("max_static_image_ratio", arch_defaults["max_static_image_ratio"]),
        )
    )
    max_consec_static = int(
        stream_cfg.get(
            "max_consecutive_static_shots",
            comp_policy.get("max_consecutive_static_shots", arch_defaults["max_consecutive_static_shots"]),
        )
    )

    max_consec_synth = int(
        stream_cfg.get(
            "max_consecutive_synth_shots",
            comp_policy.get("max_consecutive_synth_shots", 0),
        )
    )
    min_fs_charts = int(
        stream_cfg.get(
            "min_fullscreen_data_charts",
            comp_policy.get("min_fullscreen_data_charts", 0),
        )
    )

    narr_blob = " ".join(
        str(sc.get("narration") or "") for sc in (plan.get("scenes") or []) if isinstance(sc, dict)
    ).strip() or str(plan.get("narration") or "").strip()
    is_full_long_script = len(narr_blob.split()) >= 450 or len(plan.get("scenes") or []) >= 8

    if len(clips) >= min_cuts and total_sec > 0:
        if min_fs_charts > 0 and is_full_long_script and fullscreen_chart_shots < min_fs_charts:
            violations.append(
                f"THIẾU BIỂU ĐỒ DỮ LIỆU TOÀN MÀN HÌNH (#0D1117): Video mới có {fullscreen_chart_shots} shot biểu đồ toàn khung "
                f"(< {min_fs_charts} tối thiểu). Hãy thay các cảnh flycam vô nghĩa ở đoạn mổ xẻ con số bằng biểu đồ nền tối `#0D1117`!"
            )
        if min_broll > 0.0 and real_ratio < min_broll:
            violations.append(
                f"THIẾU B-ROLL THỰC TẾ (Visual Mix Gate): Video chỉ có {real_ratio * 100:.0f}% B-roll quay thật "
                f"(< {min_broll * 100:.0f}% tối thiểu của kênh). CẤM dựng video toàn slide/đồ họa/ảnh tĩnh!"
            )
        if max_synth < 1.0 and synth_ratio > max_synth:
            violations.append(
                f"LẠM DỤNG SLIDE/ĐỒ HỌA/ẢNH TĨNH: tỷ lệ synthetic/slide chiếm {synth_ratio * 100:.0f}% "
                f"(> {max_synth * 100:.0f}% tối đa cho phép). Hãy chèn thêm B-roll thực tế >=1080p!"
            )
        if max_static_img < 1.0 and static_img_ratio > max_static_img:
            violations.append(
                f"LẠM DỤNG ẢNH TĨNH (Video-First Gate): ảnh tĩnh chiếm {static_img_ratio * 100:.0f}% "
                f"(> {max_static_img * 100:.0f}% tối đa) — hãy thay bằng video quay thật >=1080p!"
            )
        if max_consec_static > 0 and max_consec_seen > max_consec_static:
            violations.append(
                f"CHUỖI SLIDE/ẢNH TĨNH LIÊN TIẾP: có {max_consec_seen} ảnh tĩnh đứng sát nhau "
                f"(> {max_consec_static} tối đa) — bắt buộc xen kẽ video quay thật ở giữa!"
            )
        if max_consec_synth > 0 and max_consec_synth_seen > max_consec_synth:
            violations.append(
                f"CHUỖI SLIDE/ẢNH TĨNH LIÊN TIẾP: có {max_consec_synth_seen} shot slide/đồ họa đứng liền nhau "
                f"(> {max_consec_synth} tối đa) — hãy xen kẽ B-roll thực tế để giữ nhịp sống động!"
            )
        if enforce_motion or archetype_name in ("illustrated_storytelling", "audio_first_ambient"):
            if frozen_static_ratio > 0.30 or max_consec_frozen_static >= 3:
                violations.append(
                    f"SLIDESHOW ẢNH ĐÓNG BĂNG (Anti-AI-Slop Gate): ảnh tĩnh không chuyển động "
                    f"(camera_motion=none/static hoặc blurred_frame) chiếm {frozen_static_ratio * 100:.0f}% "
                    f"({max_consec_frozen_static} shot liên tiếp) — YouTube quét mạnh video ghép ảnh tĩnh đứng yên, "
                    f"bắt buộc bật camera_motion đa hướng hoặc depth_parallax!"
                )
        if max_consec_same_cam_motion >= 5:
            violations.append(
                f"TEMPLATE SLIDESHOW LẶP MÁY MÓC (Anti-AI-Slop Gate): có {max_consec_same_cam_motion} ảnh tĩnh liên tiếp "
                f"dùng cứng 1 hiệu ứng camera_motion='{max_consec_same_cam_label}' — hãy để trống/'auto' để hệ thống tự đảo góc máy hoặc dùng depth_parallax!"
            )
        if enforce_motion and archetype_name not in ("illustrated_storytelling", "audio_first_ambient"):
            total_templated_synth = sum(synth_template_counts.values())
            if total_templated_synth >= 6:
                top_tmpl, top_cnt = max(synth_template_counts.items(), key=lambda kv: kv[1])
                top_share = top_cnt / max(1, total_templated_synth)
                if top_tmpl not in TRUE_QUANT_CHART_TEMPLATES and top_cnt >= 6 and top_share > 0.55:
                    violations.append(
                        f"LẶP ĐƠN ĐIỆU 1 KHUÔN THẺ ĐỒ HỌA (Template Monoculture Gate): mẫu thẻ chữ `{top_tmpl}` lặp lại "
                        f"{top_cnt}/{total_templated_synth} shot đồ họa ({top_share * 100:.0f}% > 55% tối đa) — gây mỏi mắt như slide chữ nhỏ! "
                        f"Hãy thay bằng biểu đồ/bảng tính số liệu chữ lớn (`bar`, `line`, `EditorialVersus`, `MetricCounter`)."
                    )
                elif max_consec_same_card >= 5:
                    violations.append(
                        f"LẶP LIÊN TIẾP CÙNG 1 THẺ ĐỒ HỌA (Template Monoculture Gate): `{max_consec_same_card_name}` xuất hiện "
                        f"{max_consec_same_card} lượt đồ họa liên tiếp không xen biểu đồ số liệu (`bar`/`line`/`versus`)!"
                    )

    if enforce_motion and overlay_shot_count >= 5:
        max_red_ratio = float(comp_policy.get("max_red_overlay_ratio", 0.25))
        red_ratio = red_overlay_count / max(1, overlay_shot_count)
        if red_ratio > max_red_ratio:
            violations.append(
                f"LẠM DỤNG MÀU ĐỎ TRONG ĐỒ HỌA (75/20/5 Anti-Red Gate): {red_overlay_count}/{overlay_shot_count} "
                f"({red_ratio * 100:.0f}% > {max_red_ratio * 100:.0f}%) shot đồ họa dùng màu đỏ! "
                f"Hãy đổi phần lớn `accent_rgb` sang Vàng Đồng `[240,189,79]`, Xanh Navy `[56,130,186]` hoặc Xanh Ngọc `[52,168,134]`, chỉ giữ đỏ đất cho đúng 1–2 đỉnh khủng hoảng."
            )
        if max_consec_red > 2:
            violations.append(
                f"LẶP MÀU ĐỎ LIÊN TIẾP (75/20/5 Anti-Red Gate): có {max_consec_red} shot đồ họa màu đỏ đứng sát nhau (> 2 tối đa) — gây mỏi mắt và cảm giác giật gân rẻ tiền."
            )

    return {
        "passed": len(violations) == 0,
        "production_archetype": archetype_name,
        "violations": violations,
        "warnings": warnings,
        "real_broll_ratio": round(real_ratio, 3),
        "synthetic_ratio": round(synth_ratio, 3),
        "static_image_ratio": round(static_img_ratio, 3),
        "frozen_static_ratio": round(frozen_static_ratio, 3),
        "real_sec": round(real_sec, 2),
        "synthetic_sec": round(synth_sec, 2),
        "static_image_sec": round(static_img_sec, 2),
        "max_consecutive_static_shots": max_consec_seen,
        "max_consecutive_frozen_shots": max_consec_frozen_static,
    }
