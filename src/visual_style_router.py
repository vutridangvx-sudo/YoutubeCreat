#!/usr/bin/env python3
"""
Smart Visual Treatment & Style Filter (`visual_style_router.py`)

Deterministic editorial director filter that decides WHEN to use real B-roll,
WHEN to float a single transparent stat overlay, and WHICH exact motion-graphic
template & palette fits each spoken scene — maximizing viewer clarity and
engagement while preventing visual clutter, PowerPoint-slide fatigue, or
mismatched themes (e.g., never putting bright paper slides in night-time cosmos
sleep videos).

Zero LLM tokens required.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

_YEAR_RE = re.compile(r"\b(?:19\d{2}|20[0-3]\d)\b")
_NUMBER_STAT_RE = re.compile(
    r"(?:[\$€£¥]\s*\d[\d.,]*|\d[\d.,]*\s*(?:%|tỷ|triệu|nghìn|lần|năm|con|điểm|billion|million|trillion|億|兆|万|mld|mln|x\b))",
    re.IGNORECASE,
)
_TREND_KW_RE = re.compile(
    r"(?:rơi\s+từ|giảm\s+từ|tăng\s+từ|lao\s+dốc|sụp\s+đổ|thị\s+phần|biểu\s+đồ|xu\s+hướng|giai\s+đoạn|từ\s+\d|tăng\s+vọt|tụt\s+dốc|"
    r"下落|推移|シェア|急落|spadek|wzrost|udział|trend|collapse|plunge|surge)",
    re.IGNORECASE,
)
_COMPARE_KW_RE = re.compile(
    r"(?:so\s+với|trong\s+khi|gấp\s+\d|trái\s+ngược|đối\s+lập|ngược\s+lại|chênh\s+lệch|bên\s+trái|bên\s+phải|"
    r"\bvs\.?\b|versus|一方|対比|比較|w\s+porównaniu|natomiast|im\s+vergleich)",
    re.IGNORECASE,
)
_CAUSAL_KW_RE = re.compile(
    r"(?:cơ\s+chế|vòng\s+xoáy|chuỗi|dẫn\s+đến|hệ\s+quả|bước\s+1|đầu\s+tiên.*tiếp\s+theo|nguyên\s+nhân.*kết\s+quả|"
    r"構造|連鎖|メカニズム|mechanizm|łańcuch|spowodował|causes|triggers)",
    re.IGNORECASE,
)
_GEO_KW_RE = re.compile(
    r"(?:tuyến\s+đường|eo\s+biển|hành\s+lang|biên\s+giới|bản\s+đồ|khu\s+vực|vận\s+chuyển\s+qua|cảng\s+biển|"
    r"海峡|ルート|地図|szlak|cieśnina|mapa|corridor|strait|shipping\s+lane)",
    re.IGNORECASE,
)
_ARCHIVE_KW_RE = re.compile(
    r"(?:tài\s+liệu|hồ\s+sơ|báo\s+cáo|bức\s+ảnh|nhân\s+chứng|lịch\s+sử|tuyên\s+bố|hiệp\s+định|văn\s+bản|"
    r"資料|歴史|文書|archiwum|raport|dokument|archive|treaty)",
    re.IGNORECASE,
)

SLEEP_COSMOS_CHANNELS = frozenset({"kosmos_nauka_pl", "kosmos_wissen_de"})
MAP_CHANNELS = frozenset({"map_keizai_jp", "mapa_ekonomii_pl"})


def resolve_channel_style_profile(channel_id: str, archetype: str = "", target_market: str = "") -> dict[str, Any]:
    """Return the visual palette, max graphic budget, and allowed templates for a channel."""
    cid = (channel_id or "").strip().lower()
    arch = (archetype or "").strip().lower()
    mkt = (target_market or "").strip().lower().split("-")[0]

    if cid in SLEEP_COSMOS_CHANNELS or arch == "audio_first_ambient":
        return {
            "palette": "cosmos_night",
            "palette_label": "Cosmos Night (Dịu mắt ban đêm — CẤM nền giấy sáng)",
            "max_full_graphic_ratio": 0.45,
            "max_consecutive_full_graphics": 2,
            "allow_intl_map": True,
            "preferred_full_templates": ("cosmos_deep_card",),
        }

    if cid in MAP_CHANNELS or arch == "map_motion_doc":
        return {
            "palette": "editorial_paper",
            "palette_label": "Editorial Paper (#F4EFE6) + Bản đồ quốc tế",
            "max_full_graphic_ratio": 0.40,
            "max_consecutive_full_graphics": 2,
            "allow_intl_map": (mkt != "vi"),
            "preferred_full_templates": ("intl_corridor_map", "editorial_motion_story", "metric_comparison", "living_dossier_card"),
        }

    return {
        "palette": "editorial_paper",
        "palette_label": "Editorial Paper (#F4EFE6 — giấy báo chí The Economist / Vox)",
        "max_full_graphic_ratio": 0.30,
        "max_consecutive_full_graphics": 1,
        "allow_intl_map": (mkt != "vi" and bool(mkt)),
        "preferred_full_templates": ("editorial_motion_story", "living_dossier_card", "metric_comparison", "causal_flow_diagram"),
    }


def recommend_scene_visual(
    narration: str,
    *,
    channel_id: str = "",
    archetype: str = "",
    target_market: str = "",
    scene_position: str = "body",
    has_real_broll: bool = True,
    has_archival_photo: bool = False,
    prev_treatment: str = "",
    prev_template: str = "",
    consecutive_full_graphics: int = 0,
    current_full_graphic_ratio: float = 0.0,
) -> dict[str, Any]:
    """
    Filter a single spoken scene to its clearest, least cluttered visual treatment.

    Returns dict with:
      - `treatment`: real_broll | real_broll_with_overlay | full_graphic
      - `template`: exact HyperFrames/Remotion template name (or "" for pure real B-roll)
      - `palette`: editorial_paper | cosmos_night
      - `reason`: plain-language editorial justification
      - `clutter_guard_triggered`: bool (True when cooldown/hook/budget guard prevented overuse)
    """
    profile = resolve_channel_style_profile(channel_id, archetype, target_market)
    text = " ".join((narration or "").split())
    years = _YEAR_RE.findall(text)
    stats = _NUMBER_STAT_RE.findall(text)
    has_trend = bool(_TREND_KW_RE.search(text))
    has_compare = bool(_COMPARE_KW_RE.search(text))
    has_causal = bool(_CAUSAL_KW_RE.search(text))
    has_geo = bool(_GEO_KW_RE.search(text))
    has_archive = bool(_ARCHIVE_KW_RE.search(text))

    # Sleep/cosmos channel override: calm dark sky cards & space footage only
    if profile["palette"] == "cosmos_night":
        if stats or len(set(years)) >= 2 or has_compare or has_trend:
            if consecutive_full_graphics < profile["max_consecutive_full_graphics"]:
                return {
                    "treatment": "full_graphic",
                    "template": "cosmos_deep_card",
                    "palette": "cosmos_night",
                    "reason": "Kênh vũ trụ nghe ngủ: dùng thẻ đêm dịu mắt cosmos_deep_card để minh họa thông số mà không gây chói.",
                    "clutter_guard_triggered": False,
                }
        return {
            "treatment": "real_broll",
            "template": "",
            "palette": "cosmos_night",
            "reason": "Kênh vũ trụ nghe ngủ: ưu tiên footage thiên văn NASA/ESA chuyển động chậm dịu mắt.",
            "clutter_guard_triggered": False,
        }

    # Guard 1: First-15s Hook Firewall — never open with heavy full-screen graphic when real footage exists
    if scene_position == "hook_0_15s" and has_real_broll:
        if stats:
            return {
                "treatment": "real_broll_with_overlay",
                "template": "editorial_overlay_card",
                "palette": profile["palette"],
                "reason": "0–15s đầu (Hook): giữ B-roll quay thật chạy nền + nổi đúng 1 con số neo trong suốt, cấm dựng slide che hình.",
                "clutter_guard_triggered": True,
            }
        return {
            "treatment": "real_broll",
            "template": "",
            "palette": profile["palette"],
            "reason": "0–15s đầu (Hook): ưu tiên B-roll thực tế xác nhận trực diện lời hứa Tiêu đề/Thumbnail.",
            "clutter_guard_triggered": True,
        }

    # Guard 2: Anti-Fatigue Cooldown & Max Graphic Budget
    over_cooldown = consecutive_full_graphics >= int(profile["max_consecutive_full_graphics"])
    over_budget = current_full_graphic_ratio >= float(profile["max_full_graphic_ratio"])
    if (over_cooldown or over_budget) and has_real_broll:
        if (has_trend or len(set(years)) >= 2) and stats and prev_template != "sync_playhead_overlay":
            return {
                "treatment": "real_broll_with_overlay",
                "template": "sync_playhead_overlay",
                "palette": profile["palette"],
                "reason": "Bộ lọc chống ngợp đồ họa: giữ B-roll thật chạy nền + nổi biểu đồ trục Playhead sync_playhead_overlay thay vì mở slide đặc.",
                "clutter_guard_triggered": True,
            }
        if has_archive and stats and prev_template != "evidence_loupe_overlay":
            return {
                "treatment": "real_broll_with_overlay",
                "template": "evidence_loupe_overlay",
                "palette": profile["palette"],
                "reason": "Bộ lọc chống ngợp đồ họa: giữ B-roll thật chạy nền + nổi kính lúp soi bằng chứng evidence_loupe_overlay.",
                "clutter_guard_triggered": True,
            }
        if stats:
            return {
                "treatment": "real_broll_with_overlay",
                "template": "editorial_overlay_card",
                "palette": profile["palette"],
                "reason": "Bộ lọc chống ngợp đồ họa: vừa có cảnh đồ họa toàn màn hình hoặc chạm trần tỷ lệ đồ họa -> chuyển về B-roll thật + 1 thẻ số liệu gọn góc.",
                "clutter_guard_triggered": True,
            }
        return {
            "treatment": "real_broll",
            "template": "",
            "palette": profile["palette"],
            "reason": "Bộ lọc chống ngợp đồ họa: xen kẽ B-roll quay thật để mắt người xem nghỉ và giữ nhịp phim tài liệu.",
            "clutter_guard_triggered": True,
        }

    # Decision 0: Archival reference + live footage -> optical evidence loupe overlay
    if has_real_broll and has_archive and len(stats) >= 1 and prev_template != "evidence_loupe_overlay":
        return {
            "treatment": "real_broll_with_overlay",
            "template": "evidence_loupe_overlay",
            "palette": profile["palette"],
            "reason": "Câu thoại dẫn tài liệu/báo cáo/hồ sơ kèm số liệu trên B-roll thật -> nổi kính lúp evidence_loupe_overlay khoanh vùng bằng chứng.",
            "clutter_guard_triggered": False,
        }

    # Decision 1: Geographic corridor / map (non-VN markets only per sovereignty policy)
    if has_geo and profile["allow_intl_map"] and prev_template != "intl_corridor_map":
        return {
            "treatment": "full_graphic",
            "template": "intl_corridor_map",
            "palette": profile["palette"],
            "reason": "Câu thoại nhắc tuyến địa lý/hành lang/eo biển (thị trường quốc tế) -> dùng bản đồ chuyển động intl_corridor_map.",
            "clutter_guard_triggered": False,
        }

    # Decision 2: Time-series trend (>= 2 years OR trend verb + >= 2 stats) -> clean Economist trajectory
    if (len(set(years)) >= 2 or (has_trend and len(stats) >= 2)) and prev_template != "editorial_motion_story":
        return {
            "treatment": "full_graphic",
            "template": "editorial_motion_story",
            "palette": profile["palette"],
            "reason": "Có chuỗi biến động theo thời gian/số liệu rõ ràng -> dùng editorial_motion_story tối giản (1 điểm bước ngoặt) để người xem nhìn 1 giây hiểu ngay xu hướng.",
            "clutter_guard_triggered": False,
        }

    # Decision 3: Direct 2-side comparison -> metric_comparison
    if has_compare and (len(stats) >= 2 or len(years) >= 1) and prev_template != "metric_comparison":
        return {
            "treatment": "full_graphic",
            "template": "metric_comparison",
            "palette": profile["palette"],
            "reason": "Câu thoại đối chiếu trực diện 2 phe / 2 con số -> dùng metric_comparison chia đôi khung hình cho dễ so sánh.",
            "clutter_guard_triggered": False,
        }

    # Decision 4: Archival photo / historical document without moving footage -> living_dossier_card
    if (has_archival_photo and not has_real_broll) or (has_archival_photo and has_archive and prev_template != "living_dossier_card"):
        return {
            "treatment": "full_graphic",
            "template": "living_dossier_card",
            "palette": profile["palette"],
            "reason": "Cần trưng ảnh tư liệu/hồ sơ lịch sử -> đặt vào khung hồ sơ living_dossier_card (không kéo dãn pixel ảnh).",
            "clutter_guard_triggered": False,
        }

    # Decision 5: Explicit cause-effect mechanism chain -> causal_flow_diagram (used sparingly!)
    if has_causal and not stats and prev_template != "causal_flow_diagram":
        return {
            "treatment": "full_graphic",
            "template": "causal_flow_diagram",
            "palette": profile["palette"],
            "reason": "Câu thoại giải thích chuỗi cơ chế nhân–quả trừu tượng -> dùng causal_flow_diagram tối đa 3 bước ngắn.",
            "clutter_guard_triggered": False,
        }

    # Decision 6: Real scene + 1 punchy stat -> floating transparent overlay over live B-roll
    if has_real_broll and len(stats) >= 1:
        return {
            "treatment": "real_broll_with_overlay",
            "template": "editorial_overlay_card",
            "palette": profile["palette"],
            "reason": "Bối cảnh thực tế có kèm con số điểm nhấn -> giữ B-roll thật chạy nền và chỉ nổi 1 thẻ số liệu trong suốt.",
            "clutter_guard_triggered": False,
        }

    # Default: Pure real B-roll (cleanest, highest retention, zero artificial clutter)
    return {
        "treatment": "real_broll",
        "template": "",
        "palette": profile["palette"],
        "reason": "Câu dẫn bối cảnh/kể chuyện tự nhiên -> dùng B-roll quay thật sạch chữ, không chèn đồ họa thừa.",
        "clutter_guard_triggered": False,
    }


def route_plan_visuals(plan: dict[str, Any], *, archetype: str = "") -> dict[str, Any]:
    """Run the visual filter across every scene in a script_plan.json and return an actionable visual mix report."""
    channel_id = str(plan.get("channel_id") or "")
    target_market = str(plan.get("target_market") or plan.get("language") or "")
    profile = resolve_channel_style_profile(channel_id, archetype, target_market)
    scenes = plan.get("scenes") or []

    decisions: list[dict[str, Any]] = []
    counts = {"real_broll": 0, "real_broll_with_overlay": 0, "full_graphic": 0}
    prev_treatment = ""
    prev_template = ""
    consec_full = 0
    est_elapsed = 0.0

    for idx, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("scene_id") or f"scene_{idx:02d}")
        narr = str(sc.get("narration") or "")
        shots = [sh for sh in (sc.get("shots") or []) if isinstance(sh, dict)]
        has_photo = any(bool(sh.get("source_image_path")) for sh in shots)
        has_broll = any(bool(sh.get("source_video_path")) for sh in shots) or not has_photo
        pos = "hook_0_15s" if est_elapsed < 15.0 else ("outro" if idx == len(scenes) else "body")
        cur_ratio = counts["full_graphic"] / max(1, len(decisions))

        rec = recommend_scene_visual(
            narr,
            channel_id=channel_id,
            archetype=archetype,
            target_market=target_market,
            scene_position=pos,
            has_real_broll=has_broll,
            has_archival_photo=has_photo,
            prev_treatment=prev_treatment,
            prev_template=prev_template,
            consecutive_full_graphics=consec_full,
            current_full_graphic_ratio=cur_ratio,
        )
        counts[rec["treatment"]] = counts.get(rec["treatment"], 0) + 1
        if rec["treatment"] == "full_graphic":
            consec_full += 1
        else:
            consec_full = 0
        prev_treatment = rec["treatment"]
        prev_template = rec["template"]

        sc_dur = sum(
            max(0.5, float(sh["end"]) - float(sh["start"]))
            if (sh.get("start") is not None and sh.get("end") is not None)
            else max(0.5, float(sh.get("duration_sec") or 3.5))
            for sh in shots
        ) or 10.0
        est_elapsed += sc_dur

        decisions.append(
            {
                "scene_id": sid,
                "position": pos,
                **rec,
                "narration_preview": narr[:85] + ("…" if len(narr) > 85 else ""),
            }
        )

    total = max(1, len(decisions))
    return {
        "channel_id": channel_id,
        "style_profile": profile,
        "total_scenes": len(decisions),
        "visual_mix_pct": {
            "real_broll": round(counts["real_broll"] / total * 100.0, 1),
            "real_broll_with_overlay": round(counts["real_broll_with_overlay"] / total * 100.0, 1),
            "full_graphic": round(counts["full_graphic"] / total * 100.0, 1),
        },
        "decisions": decisions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Smart Visual Style & Treatment Filter (Anti-Clutter Director)")
    parser.add_argument("--plan", required=True, help="Path to script_plan.json")
    parser.add_argument("--archetype", default="", help="Optional channel production_archetype")
    args = parser.parse_args()

    plan = json.loads(Path(args.plan).resolve().read_text(encoding="utf-8-sig"))
    report = route_plan_visuals(plan, archetype=args.archetype)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
