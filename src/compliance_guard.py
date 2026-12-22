#!/usr/bin/env python3
"""
Platform Legal, Copyright & Monetization Compliance Guard (`compliance_guard.py`)
Protects the channel against:
  1. Copyright Strikes & Content ID Claims (Movies, TV, Sports Broadcasts, Music Labels)
  2. YouTube YPP "Reused Content" Denials (enforces short <=4.8s cuts, multi-cut density,
     source extraction ratio cap, multi-source B-roll bonus, and substantive commentary)
  3. YouTube "Inauthentic / Repetitious Content" Denials (blocks AI clichés & checks
     n-gram similarity against previous scripts in `channel_registry.db`)
  4. Community & Commerce Policy Violations (medical guarantees, gambling, rival platform names)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from channel_manager import (
    NARRATIVE_ARCHETYPES,
    extract_canonical_source_id,
    get_conn,
    get_status_payload,
    load_channel_dna,
)
from project_isolation import (
    audit_project_source_isolation,
    is_same_episode_slug,
    is_trusted_generated_manifest,
    resolve_effective_ai_disclosure,
    resolve_episode_root,
)
from visual_matcher import audit_scenes_semantic_alignment
from ja_editorial import audit_japanese_editorial_quality
from vn_editorial import (
    audit_vietnamese_editorial_quality,
    compute_forensic_grounding,
    compute_script_burstiness,
    sanitize_narration_and_extract_highlights,
)

console = Console()

HIGH_STRIKE_ENTITIES = [
    "netflix",
    "disney",
    "marvel",
    "warner bros",
    "sony pictures",
    "universal pictures",
    "paramount",
    "hbo",
    "espn",
    "premier league",
    "uefa",
    "champions league",
    "fifa",
    "nba",
    "ufc",
    "wwe",
    "olympics",
    "formula 1",
    "vtv",
    "k+ sports",
    "fpt play",
    "vevo",
    "official music video",
    "mv official",
    "full movie",
    "vietsub full",
]

BLOCKED_CATEGORIES = {"music", "movies", "shows", "trailers"}

POLICY_BANNED_PHRASES = [
    "chữa khỏi 100%",
    "trị dứt điểm 100%",
    "cam kết khỏi bệnh",
    "thuốc đặc trị dứt điểm",
    "cam kết lợi nhuận",
    "x2 tài khoản",
    "cá cược",
    "tài xỉu",
    "nổ hũ",
    "tự tử",
    "tự sát",
    "máu me kinh dị",
    "thi thể đẫm máu",
    "chặt đầu",
    "hành quyết tù binh",
    "đường lưỡi bò",
    "đường chín đoạn",
    "đường chữ u",
    "nine-dash",
    "nine dash",
    "u-shaped line",
    "xisha",
    "nansha",
    "tam sa",
    "tây sa",
    "nam sa",
    "thông tấn xã chúng tôi",
    "cơ quan báo chí chúng tôi",
]

RIVAL_PLATFORM_WATERMARK_WORDS = ["tiktok", "douyin", "capcut", "kwai", "snackvideo"]

STOCK_WATERMARK_MARKERS = [
    "shutterstock",
    "gettyimages",
    "getty images",
    "istockphoto",
    "istock",
    "pond5",
    "storyblocks",
    "envato elements",
    "depositphotos",
    "123rf",
    "alamy",
    "dreamstime",
    "motionarray",
    "artgrid",
    "videoblocks",
    "all footage",
    "all rights reserved",
    "are rights reserved",
    "stock footage",
    "buy footage",
    "mua footage",
    "bán footage",
    "footage bán",
    "mua video gốc",
    "liên hệ mua",
    "không watermark",
    "bản không logo",
    "bản gốc liên hệ",
    "preview watermark",
]

PHONE_CONTACT_RE = re.compile(
    r"(?<!\d)(?:0[35789]\d{1,2}[\s.\-]?\d{3}[\s.\-]?\d{3,4}|\+84[\s.\-]?\d{8,10})(?!\d)"
)

STOCK_CONTEXT_HINTS = (
    "footage", "stock", "flycam", "drone", "b-roll", "broll", "rights",
    "license", "mua", "bán", "zalo", "hotline", "liên hệ", "watermark", "copyright",
)

ANALYTICAL_MARKERS_JA = [
    "なぜ", "理由", "構造", "経済", "背景", "要因", "仕組み",
    "データ", "結果", "比較", "影響", "実は", "しかし", "つまり", "地図",
]

ANALYTICAL_MARKERS_VI = [
    "nguyên lý",
    "cơ chế",
    "nhờ",
    "bởi vì",
    "đơn giản là vì",
    "tức là",
    "cho nên",
    "so với",
    "gấp",
    "vì sao",
    "tại sao",
    "khác với",
    "thực tế",
    "tuy nhiên",
    "nhược điểm",
    "ưu điểm",
    "cấu tạo",
    "cảm biến",
    "thuật toán",
    "vật lý",
    "thiết kế",
    "chiến thuật",
    "hậu cần",
    "tầm bắn",
    "đánh chặn",
    "địa chính trị",
    "chi phí",
    "rada",
    "radar",
    "cục diện",
    "chuỗi cung ứng",
    "nội địa",
]


def probe_video_stream_safe(video_path: Path) -> tuple[int, int, float]:
    """Return (width, height, fps) for the first video stream, or (0, 0, 0.0) on failure."""
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,r_frame_rate",
                "-of",
                "csv=p=0:s=,",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        line = res.stdout.strip().splitlines()[0]
        parts = [x.strip() for x in line.split(",")]
        w = int(parts[0])
        h = int(parts[1])
        fps = 0.0
        if len(parts) >= 3 and parts[2]:
            if "/" in parts[2]:
                num_s, den_s = parts[2].split("/", 1)
                den = float(den_s)
                fps = float(num_s) / den if den > 0 else 0.0
            else:
                fps = float(parts[2])
        return w, h, fps
    except Exception:
        return 0, 0, 0.0


def probe_video_dims_safe(video_path: Path) -> tuple[int, int]:
    w, h, _ = probe_video_stream_safe(video_path)
    return w, h


def probe_duration_safe(video_path: Path) -> float:
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return float(res.stdout.strip() or 0.0)
    except Exception:
        return 0.0


def word_trigrams(text: str) -> set[str]:
    words = re.findall(r"\w+", (text or "").lower())
    if len(words) < 3:
        return set(words)
    return {" ".join(words[i : i + 3]) for i in range(len(words) - 2)}


def _content_shingles(text: str, market: str = "vi") -> set[str]:
    mkt = (market or "vi").strip().lower().split("-")[0]
    if mkt in ("ja", "zh"):
        compact = re.sub(r"\s+", "", text or "")
        if len(compact) < 5:
            return {compact} if compact else set()
        return {compact[i : i + 5] for i in range(len(compact) - 4)}
    return word_trigrams(text)


_CLEARED_LICENSE_TOKENS = (
    "creative commons",
    "cc-by",
    "cc by",
    "cc0",
    "public domain",
    "royalty-free",
    "royalty free",
    "pexels",
    "pixabay",
    "wikimedia",
    "pd-old",
    "pd-us",
    "pd-japan",
)
_CLEARED_DOMAINS = (
    "dvidshub.net",
    "nasa.gov",
    "csb.gov",
    "wikimedia.org",
    "commons.wikimedia.org",
    "pexels.com",
    "pixabay.com",
    "archive.org",
    "mixkit.co",
    "coverr.co",
)


def restricted_cc(license_str: str) -> bool:
    return bool(re.search(r"\b(?:nc|nd|non[ -]?commercial|no[ -]?deriv(?:s|atives)?)\b",
                          license_str or "", re.I))


def _is_cleared_license(
    license_str: str = "",
    url: str = "",
    channel: str = "",
    source_type: str = "",
    manifest: dict[str, Any] | None = None,
) -> bool:
    if restricted_cc(license_str):
        return False
    st = str(source_type or "").strip().lower()
    if st == "synthetic_card" or st.startswith("synthetic"):
        return True
    if st.startswith("generated_"):
        if manifest is not None:
            return is_trusted_generated_manifest(manifest)[0]
        return False
    blob = f"{license_str or ''} {url or ''} {channel or ''}".lower()
    if any(tok in blob for tok in _CLEARED_LICENSE_TOKENS):
        return True
    if any(dom in str(url or "").lower() for dom in _CLEARED_DOMAINS) or "uscsb" in str(channel or "").lower():
        return True
    return False


def audit_source_candidates(
    candidates_json: Path,
    out_json: Path | None = None,
    strict_license: bool = False,
) -> dict[str, Any]:
    data = json.loads(candidates_json.read_text(encoding="utf-8"))
    candidates = data.get("candidates") or data.get("viral_video_candidates") or []

    dna = load_channel_dna()
    target_mkt = str(dna.get("target_market") or "vi").strip().lower()
    conn = get_conn()
    status = get_status_payload(conn)
    used_ids = set(status["used_source_ids"])

    audited: list[dict[str, Any]] = []
    for c in candidates:
        reasons: list[str] = []
        warnings: list[str] = []
        score = 85

        url = c.get("url") or ""
        sid = c.get("source_id") or extract_canonical_source_id(url)
        title = (c.get("title") or "").strip()
        channel = (c.get("channel") or "").strip()
        tags_str = " ".join(str(t) for t in (c.get("tags") or []))
        blob = f"{title} {channel} {c.get('description_snippet', '')} {tags_str}".lower()
        cats = {str(x).lower() for x in (c.get("categories") or [])}
        dur = float(c.get("duration_sec") or 0)
        age_limit = int(c.get("age_limit") or 0)
        lic = (c.get("license") or "").lower()
        src_type = (c.get("source_type") or "").lower()
        track = (c.get("track") or "").strip()
        artist = (c.get("artist") or "").strip()
        cleared_lic = _is_cleared_license(lic, url=url, channel=channel, source_type=src_type)
        if restricted_cc(lic):
            reasons.append("CC NC/ND — cần xác minh quyền thương mại và chỉnh sửa riêng.")

        if sid in used_ids:
            reasons.append(f"Video nguồn ({sid}) đã từng được sử dụng trên kênh.")
        if age_limit > 0:
            reasons.append(f"Video giới hạn độ tuổi (age_limit={age_limit}) — nguy cơ bóp tương tác/vi phạm nguyên tắc cộng đồng.")
        if cats & BLOCKED_CATEGORIES:
            reasons.append(f"Danh mục bản quyền gắt ({', '.join(cats & BLOCKED_CATEGORIES)}) — nguy cơ dính Content ID / Gậy bản quyền.")
        matched_strikes = [ent for ent in HIGH_STRIKE_ENTITIES if ent in blob]
        if matched_strikes:
            reasons.append(f"Chứa dấu hiệu chủ sở hữu bản quyền truyền hình/điện ảnh/âm nhạc gắt: {matched_strikes[0]}.")
        matched_wm = [wm for wm in STOCK_WATERMARK_MARKERS if wm in blob]
        if matched_wm:
            reasons.append(f"Video stock/chèn watermark bản quyền ('{matched_wm[0]}') — CẤM lấy làm B-roll!")
        elif PHONE_CONTACT_RE.search(blob) and any(h in blob for h in STOCK_CONTEXT_HINTS):
            ph = PHONE_CONTACT_RE.search(blob).group(0)
            reasons.append(f"Phát hiện số điện thoại bán footage/chèn watermark ('{ph}') trong metadata nguồn — CẤM lấy!")
        if not cleared_lic and 0 < dur < 12:
            reasons.append(f"Video gốc quá ngắn ({dur:.1f}s < 12s) — trích xuất sẽ vượt ngưỡng Fair Use.")
        elif cleared_lic and 0 < dur < 2.5:
            reasons.append(f"Clip tư liệu mở quá ngắn ({dur:.1f}s < 2.5s) — không đủ độ dài dựng B-roll.")

        if track or artist:
            score -= 10
            warnings.append(
                f"Phát hiện nhạc Content ID đính kèm ('{track}' - '{artist}'): Bắt buộc tắt 100% âm thanh gốc (-an)."
            )
        if "creative commons" in lic or "public domain" in lic:
            score += 12
            warnings.append("Giấy phép Creative Commons / Public Domain (an toàn cao).")
        if any(dom in url.lower() for dom in ("dvidshub.net", "nasa.gov", "csb.gov", "wikimedia.org")) or "uscsb" in channel.lower():
            score += 14
            warnings.append("Nguồn thuộc kho Public Domain / Tư liệu mở chính thống (cần kiểm tra metadata credit & gắn dòng miễn trừ bảo trợ).")
        if any(k in cats for k in ("science & technology", "education", "howto & style")):
            score += 8
        if not cleared_lic:
            if strict_license:
                reasons.append(
                    "Nguồn YouTube Standard License / chưa xác nhận Creative Commons hoặc Public Domain "
                    "(--strict-license: rủi ro Copyright Strike thủ công và thiếu Fair Use tại Nhật/YouTube YPP)."
                )
            elif target_mkt == "ja":
                score -= 10
                warnings.append(
                    "Nguồn chưa có Creative Commons / Public Domain — chỉ nên dùng nháp; khi dựng đăng kiếm tiền Nhật hãy ưu tiên Wikimedia PD / CC-BY / Pexels / Pixabay."
                )

        verdict = "APPROVED" if not reasons else "REJECTED"
        final_score = max(0, min(100, score if not reasons else 15))
        audited.append(
            {
                **c,
                "source_id": sid,
                "compliance_verdict": verdict,
                "copyright_safety_score": final_score,
                "reject_reasons": reasons,
                "safety_notes": warnings,
            }
        )

    approved = [a for a in audited if a["compliance_verdict"] == "APPROVED"]
    approved.sort(
        key=lambda x: (
            float(x.get("relevance_score", 50.0)),
            x["copyright_safety_score"],
            x.get("views_per_day", 0),
        ),
        reverse=True,
    )

    t = Table(title="Kết Quả Kiểm Duyệt Pháp Lý & Bản Quyền Nguồn Video (Pre-Ingest Gate)")
    t.add_column("Source ID", style="cyan")
    t.add_column("Title", max_width=38)
    t.add_column("Channel", max_width=18)
    t.add_column("Rel", justify="right", style="yellow")
    t.add_column("Verdict", style="bold")
    t.add_column("Safety", justify="right")
    for a in audited:
        v_str = "[green]APPROVED[/green]" if a["compliance_verdict"] == "APPROVED" else "[red]REJECTED[/red]"
        rel_str = f"{float(a['relevance_score']):.0f}" if "relevance_score" in a else "-"
        t.add_row(a["source_id"], a.get("title", ""), a.get("channel", ""), rel_str, v_str, f"{a['copyright_safety_score']}/100")
    console.print(t)

    result = {
        "total_checked": len(audited),
        "approved_count": len(approved),
        "approved_candidates": approved,
        "all_audited": audited,
    }
    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def validate_script_review_report(run_dir: Path, episode_root: Path | None = None) -> dict[str, Any]:
    """Validate Independent Script Review Gate artifact (`script_review_report.md`)."""
    candidates: list[Path] = [run_dir / "script_review_report.md"]
    if episode_root is not None and episode_root.resolve() != run_dir.resolve():
        candidates.append(episode_root / "script_review_report.md")

    report_path = next((p for p in candidates if p.exists() and p.is_file()), None)
    if report_path is None:
        return {
            "passed": False,
            "path": None,
            "reason": (
                "Thiếu biên bản review kịch bản độc lập (`script_review_report.md`). "
                "Hãy kích hoạt `.agents/skills/script-review-director/SKILL.md` (giao Subagent `research` độc lập "
                "review kịch bản theo 5 trục), lưu `script_review_report.md` đạt `Status: PASSED` trước khi tiếp tục."
            ),
        }

    text = report_path.read_text(encoding="utf-8", errors="ignore").strip()
    if len(text) < 180:
        return {
            "passed": False,
            "path": str(report_path),
            "reason": (
                f"`{report_path.name}` quá ngắn ({len(text)} ký tự < 180 ký tự tối thiểu), "
                "không đạt chuẩn biên bản review kịch bản độc lập 5 trục."
            ),
        }

    # Check explicit verdict/status line (must be PASSED, and must not remain REVISE_REQUIRED / FAILED / BLOCKED)
    status_matches = re.findall(
        r"(?im)^\s*(?:[-*]\s*)?(?:\*\*)?(?:status|verdict|trạng thái|kết luận)(?:\*\*)?\s*:\s*(?:\*\*)?\s*([A-Z_]+)",
        text,
    )
    if not status_matches:
        return {
            "passed": False,
            "path": str(report_path),
            "reason": (
                f"`{report_path.name}` thiếu dòng trạng thái chuẩn (`Status: PASSED` hoặc `Status: REVISE_REQUIRED`)."
            ),
        }

    final_status = status_matches[-1].strip().upper()
    if final_status != "PASSED":
        return {
            "passed": False,
            "path": str(report_path),
            "reason": (
                f"`{report_path.name}` đang ở trạng thái `{final_status}` (chưa đạt `PASSED`). "
                "Hãy sửa dứt điểm lỗi Critical/High trong kịch bản và cập nhật biên bản sang `Status: PASSED`."
            ),
        }

    return {
        "passed": True,
        "path": str(report_path),
        "status": final_status,
        "reason": "OK",
    }


_MULTI_MARKET_WEAK_OPENERS_RE = re.compile(
    r"^\s*(?:"
    r"trong\s+thế\s+giới\s+ngày\s+nay|"
    r"chào\s+mừng\s+các\s+bạn\s+đến\s+với\s+kênh|"
    r"hôm\s+nay\s+chúng\s+ta\s+sẽ\s+cùng\s+tìm\s+hiểu|"
    r"みなさんこんにちは|"
    r"こんにちは[、,\s]*今回は|"
    r"cześć\s+wszystkim|"
    r"witajcie\s+na\s+kanale|"
    r"w\s+dzisiejszym\s+odcinku\s+dowiesz\s+się|"
    r"hallo\s+zusammen|"
    r"herzlich\s+willkommen\s+auf|"
    r"in\s+diesem\s+video\s+schauen\s+wir|"
    r"in\s+today['’]s\s+fast[- ]paced\s+world|"
    r"welcome\s+back\s+to\s+our\s+channel"
    r")",
    flags=re.IGNORECASE | re.UNICODE,
)

_OUTRO_BEGGING_CLICHES_RE = re.compile(
    r"(?:"
    r"nhấn\s+chuông\s+thông\s+báo|"
    r"bấm\s+like\s+share\s+(?:và\s+)?ấn\s+chuông|"
    r"高評価と通知ベル|"
    r"좋아요와\s*알림\s*설정|"
    r"zostawić\s+łapki\s+w\s+górę\s+i\s+dzwoneczek|"
    r"glocke\s+aktivieren\s+und\s+daumen\s+hoch|"
    r"smash\s+that\s+like\s+button"
    r")",
    flags=re.IGNORECASE | re.UNICODE,
)

_OUTRO_THANK_CTA_RE = re.compile(
    r"(?:"
    r"cảm\s+ơn|bình\s+luận|đăng\s+ký|bấm\s+thích|nút\s+thích|"
    r"ありがとう|コメント|チャンネル登録|高評価|"
    r"감사|댓글|구독|좋아요|"
    r"dziękuj|komentarz|subskryb|łapk\w*\s+w\s+górę|"
    r"danke|komment|abonnier|daumen\s+hoch|"
    r"thank\s+you|comment|subscribe"
    r")",
    flags=re.IGNORECASE | re.UNICODE,
)

_OUTRO_VALUE_LIKE_RE = re.compile(
    r"(?:"
    r"\b(?:bấm|nhấn)\s+(?:nút\s+)?(?:thích|like)\b|để\s+lại\s+1?\s*like|"
    r"高評価|いいね|"
    r"좋아요|"
    r"łapk\w*\s+w\s+górę|kciuk\w*\s+w\s+górę|"
    r"daumen\s+hoch|"
    r"leave\s+a\s+like|hit\s+like"
    r")",
    flags=re.IGNORECASE | re.UNICODE,
)

_SLEEP_SAFE_CHANNEL_IDS = frozenset({"kosmos_nauka_pl", "kosmos_wissen_de"})


def audit_hook_and_outro_slop(
    plan: dict[str, Any],
    *,
    target_market: str,
    video_format: str,
    archetype: str,
    channel_id: str = "",
    disallow_hedging: bool = False,
    already_flagged_vi_hedging: bool = False,
) -> dict[str, Any]:
    """Audit First-30s weak greeting/boilerplate openers and Long 16:9 outro CTA hygiene."""
    scenes = plan.get("scenes") or []
    first_text = ""
    last_text = ""
    if scenes and isinstance(scenes[0], dict):
        first_text = str(scenes[0].get("narration") or "").strip()
        if isinstance(scenes[-1], dict):
            last_text = str(scenes[-1].get("narration") or "").strip()
    else:
        full_narr = str(plan.get("narration_text") or "").strip()
        first_text = full_narr[:280].strip()
        last_text = full_narr[-360:].strip()

    hard_errors: list[str] = []
    warnings: list[str] = []

    opener_match = _MULTI_MARKET_WEAK_OPENERS_RE.search(first_text) if first_text else None
    if opener_match and not already_flagged_vi_hedging:
        msg = (
            f"First-30s Hook Hygiene ({target_market or 'multi'}): Mở bài chứa lời chào/câu dẫn sáo rỗng "
            f"('{opener_match.group(0)}') — giây 0–5 phải khớp ngay Tiêu đề + Thumbnail bằng dữ kiện hoặc nghịch lý cụ thể."
        )
        if disallow_hedging:
            hard_errors.append(msg)
        else:
            warnings.append(msg)

    outro_exempt = (
        video_format != "long_16x9"
        or archetype == "audio_first_ambient"
        or channel_id in _SLEEP_SAFE_CHANNEL_IDS
    )
    outro_match = None if outro_exempt or not last_text else _OUTRO_BEGGING_CLICHES_RE.search(last_text)
    if outro_match:
        warnings.append(
            f"End-Screen Outro Hygiene ({target_market or 'multi'}): Đoạn kết chứa văn mẫu cầu xin/ép bấm chuông "
            f"('{outro_match.group(0)}') — hãy giữ giọng lịch sự: Câu hỏi chốt → Mời bình luận + đăng ký kênh + Cảm ơn gọn."
        )

    outro_has_cta = True
    outro_has_value_like_cta = True
    suggestions: list[str] = []
    if not outro_exempt and last_text:
        if not _OUTRO_THANK_CTA_RE.search(last_text):
            outro_has_cta = False
            warnings.append(
                f"End-Screen Outro CTA ({target_market or 'multi'}): Cảnh kết chưa có lời cảm ơn, mời bình luận hoặc kêu gọi đăng ký kênh "
                f"— thêm Nhịp 2 (5–8s cuối) theo mẫu thị trường trong docs/agent_playbooks/youtube_publish_and_companion_spec.md."
            )
        if not _OUTRO_VALUE_LIKE_RE.search(last_text):
            outro_has_value_like_cta = False
            suggestions.append(
                f"Outro Value-Like Reminder ({target_market or 'multi'}): Nên gắn thêm 1 cụm nhắc bấm Like/高評価/łapka w górę đi kèm giá trị lưu trữ "
                f"(VD: 'bấm thích để lưu lại bảng tính khi cần đối chiếu') nhằm cải thiện tỷ lệ Like trên video dài."
            )

    return {
        "passed": len(hard_errors) == 0 and len(warnings) == 0,
        "opener_clean": opener_match is None,
        "outro_clean": outro_match is None,
        "outro_has_cta": outro_has_cta,
        "outro_has_value_like_cta": outro_has_value_like_cta,
        "hard_errors": hard_errors,
        "warnings": warnings,
        "suggestions": suggestions,
    }


def audit_script_plan(plan_path: Path, out_json: Path | None = None) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    run_dir = plan_path.parent.resolve()
    plan_cid = (plan.get("channel_id") or "").strip()
    dna = load_channel_dna(plan_cid)
    vis_rules = dna.get("visual_and_editing_rules", {})
    style_rules = dna.get("voice_and_style", {})
    comp_policy = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    dna_market = str(dna.get("target_market") or dna.get("language") or "vi").strip().lower().split("-")[0]
    dna_map_standard = str(dna.get("map_standard") or "").strip().lower()
    raw_plan_market = str(plan.get("target_market") or plan.get("language") or "").strip().lower().split("-")[0]
    raw_plan_map_std = str(plan.get("map_standard") or "").strip().lower()
    allow_market_override = bool(comp_policy.get("allow_plan_market_override", False))

    hard_violations: list[str] = []
    warnings: list[str] = []
    checks: list[dict[str, Any]] = []
    score = 100.0

    # Lock target_market & map_standard to Channel DNA so agents cannot inject `"map_standard": "international"`
    # or `"target_market": "ja"` into a Vietnam-market channel plan to bypass map sovereignty.
    market_override_attempted = False
    if dna_market in ("", "vi") and not allow_market_override:
        if (raw_plan_market and raw_plan_market != "vi") or raw_plan_map_std in (
            "international", "target_market", "global", "foreign"
        ):
            market_override_attempted = True
            hard_violations.append(
                f"VI PHẠM KHÓA THỊ TRƯỜNG KÊNH: `script_plan.json` cố ghi đè `target_market='{raw_plan_market or dna_market}'` / "
                f"`map_standard='{raw_plan_map_std}'` trên kênh thị trường Việt Nam '{plan_cid or 'default'}' "
                f"(bị cấm để bảo vệ cổng chủ quyền bản đồ Việt Nam)."
            )
            score -= 35

    if market_override_attempted or (not allow_market_override and dna_market in ("", "vi")):
        plan_target_market = dna_market or "vi"
        plan_map_standard = dna_map_standard
    else:
        plan_target_market = raw_plan_market or dna_market or "vi"
        plan_map_standard = raw_plan_map_std or dna_map_standard

    is_foreign_market = (
        plan_target_market not in ("", "vi")
        or plan_map_standard in ("international", "target_market", "global", "foreign")
    )

    conn = get_conn(plan_cid)
    try:
        status = get_status_payload(conn, plan_cid)
    finally:
        conn.close()

    scenes = plan.get("scenes") or []
    if scenes:
        clips = [sh for sc in scenes for sh in (sc.get("shots") or [])]
        if not (plan.get("narration_text") or "").strip():
            plan["narration_text"] = "\n\n".join((sc.get("narration") or "").strip() for sc in scenes if sc.get("narration"))
    else:
        clips = plan.get("clips") or []
    default_src = (plan.get("source_video_path") or "").strip()

    video_format = (plan.get("video_format") or "short_9x16").strip().lower()
    stream_cfg = (dna.get("dual_video_streams") or {}).get(video_format) or {}
    max_allowed_cut = float(stream_cfg.get("max_single_cut_sec", vis_rules.get("max_single_cut_sec", 4.8)))
    min_cuts = int(stream_cfg.get("min_cuts_per_video", vis_rules.get("min_cuts_per_video", 5)))

    # 0a. Hard Project Source Isolation Firewall (Zero Cross-Project B-Roll Leakage)
    iso_rep = audit_project_source_isolation(
        plan,
        plan_path,
        check_used_db=True,
        check_sibling_manifests=True,
    )
    if not iso_rep["passed"]:
        for v in iso_rep["violations"]:
            hard_violations.append(v)
        score -= 40
    checks.append(
        {
            "rule": "Project Source Isolation (Zero Cross-Project Leakage)",
            "passed": iso_rep["passed"],
            "detail": (
                f"episode={iso_rep['episode_slug']} | refs={iso_rep['total_media_refs']} | "
                f"foreign={iso_rep['foreign_sources_count']} | "
                f"copied={iso_rep['copied_sources_count']} | "
                f"reused_id={iso_rep['reused_sources_count']}"
            ),
        }
    )

    # 0b. Semantic Visual-Commentary Alignment Gate (Scene-Locked Relevance)
    require_scenes = bool(vis_rules.get("require_scene_locked_sync", False))
    sem_rep = audit_scenes_semantic_alignment(
        plan,
        require_scenes=require_scenes,
        max_single_cut_sec=max_allowed_cut,
        video_format=video_format,
        require_spoken_anchor_match=bool(comp_policy.get("require_spoken_anchor_match", True)),
        strict_overlay_numeric_match=bool(comp_policy.get("strict_overlay_numeric_match", True)),
    )
    if not sem_rep["passed"]:
        for v in sem_rep["violations"]:
            hard_violations.append(v)
        score -= 25
    for w in sem_rep.get("warnings") or []:
        warnings.append(w)
    if scenes or require_scenes:
        checks.append(
            {
                "rule": "Semantic Visual-Commentary Alignment",
                "passed": sem_rep["passed"],
                "detail": (
                    f"{len(scenes)} scenes | talking_head={sem_rep['talking_head_ratio']*100:.0f}% | "
                    f"uninspected={sem_rep.get('uninspected_shots_count', 0)} | "
                    f"entity_conflicts={len(sem_rep.get('entity_mismatches', []))} | "
                    f"overrun_risks={len(sem_rep.get('overrun_risk_scenes', []))}"
                ),
            }
        )

    # 1. Cut density & single-shot Fair Use length cap (Content-First Duration: only enforce floor >= 3 cuts; reference min_cuts is advisory)
    sanity_min_cuts = 3
    if len(clips) < sanity_min_cuts:
        hard_violations.append(
            f"Số nhát cắt quá ít ({len(clips)} < {sanity_min_cuts} nhát cắt tối thiểu). Dễ bị YouTube đánh lỗi Reused Content."
        )
        score -= 25
    elif len(clips) < min_cuts:
        warnings.append(
            f"Số nhát cắt ({len(clips)}) ít hơn mốc tham khảo kênh ({min_cuts}) — chấp nhận theo quy tắc Content-First Duration (không ép kéo dài)."
        )

    per_source_used_sec: dict[str, float] = {}
    seen_clip_windows: dict[tuple[str, float, float], int] = {}
    generic_stock_source_first_use: dict[str, int] = {}
    _GENERIC_STOCK_RE = re.compile(
        r"(?:flycam|drone|skyline|saigon_traffic|hanoi_traffic|vn_traffic|city_traffic|street_traffic|stock_clip|pexels_|pixabay_)",
        flags=re.IGNORECASE,
    )
    mirror_violations: list[int] = []
    plan_mirror_default = bool(plan.get("mirror", False))
    if plan_mirror_default and not bool(plan.get("allow_mirror_no_text", False)):
        hard_violations.append(
            "Visual Hygiene: `plan.mirror=true` bị cấm mặc định vì dễ lật ngược chữ trên biển hiệu/áo/logo (chỉ cho phép ở từng shot không có chữ kèm `allow_mirror_no_text: true`)."
        )
        score -= 15
    longest_cut = 0.0
    virtual_prefixes = ("remotion:", "doc_layer:", "synthetic:", "image:", "virtual_clip:")
    for idx, cl in enumerate(clips, 1):
        raw_src = str(cl.get("source_video_path") or default_src or "").strip()
        if raw_src:
            src_p = str(Path(raw_src).resolve())
        elif isinstance(cl.get("remotion"), dict):
            comp_name = str(cl["remotion"].get("composition") or "KineticHeadline").strip()
            src_p = f"remotion:{comp_name}"
        elif isinstance(cl.get("visual_layer"), dict):
            src_p = f"doc_layer:{cl['visual_layer'].get('type', 'chart')}"
        elif isinstance(cl.get("kinetic_overlay"), dict):
            src_p = f"synthetic:{cl['kinetic_overlay'].get('mode', 'card')}"
        elif cl.get("source_image_path"):
            src_p = f"image:{Path(str(cl['source_image_path'])).name}"
        else:
            src_p = f"virtual_clip:{idx}"
        st = float(cl.get("start", 0.0))
        en = float(cl.get("end", 0.0))
        spd = max(0.5, float(cl.get("speed", 1.04)))
        out_len = max(0.0, (en - st) / spd)
        longest_cut = max(longest_cut, out_len)
        per_source_used_sec[src_p] = per_source_used_sec.get(src_p, 0.0) + (en - st)

        if bool(cl.get("mirror", False)) and not bool(cl.get("allow_mirror_no_text", False)):
            mirror_violations.append(idx)

        if not src_p.startswith(virtual_prefixes) and en > st:
            win_key = (src_p, round(st, 1), round(en, 1))
            if win_key in seen_clip_windows:
                prev_idx = seen_clip_windows[win_key]
                hard_violations.append(
                    f"Visual Hygiene: Clip #{idx} lặp lại y nguyên đoạn [{st:.1f}s–{en:.1f}s] của `{Path(src_p).name}` đã dùng ở Clip #{prev_idx}. "
                    f"Mỗi đoạn stock/flycam chỉ được xuất hiện tối đa 1 lần trong cả video!"
                )
                score -= 10
            else:
                seen_clip_windows[win_key] = idx
            src_slot_label = f"{Path(src_p).parent.name}/{Path(src_p).name}"
            if _GENERIC_STOCK_RE.search(src_slot_label):
                if src_p in generic_stock_source_first_use:
                    prev_g = generic_stock_source_first_use[src_p]
                    src_dur_g = probe_duration_safe(Path(src_p)) if Path(src_p).exists() else 0.0
                    if src_dur_g <= 45.0:
                        hard_violations.append(
                            f"Visual Hygiene: Nguồn stock/flycam ngắn ({src_dur_g:.0f}s) `{src_slot_label}` xuất hiện lặp lại ở Clip #{idx} "
                            f"(đã dùng ở Clip #{prev_g}). Luật Bàn Tay Sắt: mỗi stock clip/flycam ngắn chỉ được dùng tối đa 1 lần trong cả video!"
                        )
                        score -= 12
                    else:
                        warnings.append(
                            f"Visual Hygiene: Video flycam/đô thị dài `{src_slot_label}` ({src_dur_g:.0f}s) dùng lại ở Clip #{idx} (khác mốc giây với Clip #{prev_g}) — nên hạn chế lặp quá nhiều góc máy tương tự."
                        )
                else:
                    generic_stock_source_first_use[src_p] = idx

        if out_len > max_allowed_cut + 0.4:
            hard_violations.append(
                f"Clip #{idx} dài {out_len:.2f}s vượt trần Fair Use ({max_allowed_cut:.1f}s/cảnh liên tục). Hãy chia nhỏ cảnh!"
            )
            score -= 15

    if mirror_violations:
        hard_violations.append(
            f"Visual Hygiene: Cấm bật `mirror: true` (hflip) tại các clip {mirror_violations[:8]} vì nguy cơ lật ngược chữ trên biển hiệu/logo/áo. "
            f"Hãy đặt `mirror: false` (hoặc xác nhận không có chữ bằng `allow_mirror_no_text: true`)."
        )
        score -= 15

    # 1b. Geo-Grounding Guard (target_market='vi'): block foreign-location B-roll in Vietnam-context scenes
    if plan_target_market == "vi" and isinstance(plan.get("scenes"), list):
        _VN_SCENE_RE = re.compile(
            r"(?:việt\s+nam|hà\s+nội|hồ\s+chí\s+minh|sài\s+gòn|trong\s+nước|cả\s+nước|"
            r"sacombank|vietcombank|lpbank|vib\b|itviec|joboko|cục\s+thống\s+kê|quốc\s+hội|"
            r"bắc\s+ninh|hải\s+phòng|bình\s+dương|đồng\s+nai|hưng\s+yên|quận\s+1|hoàn\s+kiếm|cầu\s+giấy)",
            flags=re.IGNORECASE,
        )
        _FOREIGN_SRC_MAP: tuple[tuple[str, str], ...] = (
            (r"(?:tokyo|osaka|kyoto|shibuya|japan)", r"(?:nhật\s+bản|tokyo|nhật\b)"),
            (r"(?:seoul|busan|korea|chaebol)", r"(?:hàn\s+quốc|seoul|chaebol)"),
            (r"(?:boston|walmart|nyse|new_york|manhattan|california|silicon_valley|(?:^|_)usa(?:_|$)|(?:^|_)us_)", r"(?:nước\s+mỹ|tại\s+mỹ|hoa\s+kỳ|wall\s+street|walmart|california|boston|stanford|mit\b|new\s+york)"),
            (r"(?:shanghai|shenzhen|beijing|china|guangzhou)", r"(?:trung\s+quốc|thượng\s+hải|thâm\s+quyến|bắc\s+kinh)"),
            (r"(?:london|paris|berlin|europe|(?:^|_)uk_|(?:^|_)eu_)", r"(?:châu\s+âu|anh\b|pháp\b|đức\b|london|paris)"),
        )
        geo_mismatches: list[str] = []
        for sc_g in plan.get("scenes") or []:
            if not isinstance(sc_g, dict):
                continue
            sc_narr_g = str(sc_g.get("narration") or "")
            if not _VN_SCENE_RE.search(sc_narr_g):
                continue
            sc_id_g = str(sc_g.get("scene_id") or "")
            for sh_idx_g, sh_g in enumerate(sc_g.get("shots") or sc_g.get("clips") or [], 1):
                if not isinstance(sh_g, dict):
                    continue
                raw_sp = str(sh_g.get("source_video_path") or "").strip()
                if not raw_sp:
                    continue
                src_folder = Path(raw_sp).parent.name
                for f_pat, allow_narr_pat in _FOREIGN_SRC_MAP:
                    if re.search(f_pat, src_folder, flags=re.IGNORECASE):
                        if not re.search(allow_narr_pat, sc_narr_g, flags=re.IGNORECASE):
                            geo_mismatches.append(f"{sc_id_g}#sh{sh_idx_g} (`{src_folder}`)")
                        break
        if geo_mismatches:
            hard_violations.append(
                f"Geo-Grounding (Sai bối cảnh địa lý): Cảnh đang nói về Việt Nam nhưng lại dùng B-roll nước ngoài tại "
                f"{', '.join(geo_mismatches[:8])}{'...' if len(geo_mismatches) > 8 else ''} (tổng {len(geo_mismatches)} shot). "
                f"Bắt buộc đổi sang nguồn B-roll quay tại Việt Nam hoặc đồ họa dữ liệu `#0D1117`!"
            )
            score -= 20

    checks.append(
        {
            "rule": "Fair Use Cut Fragmentation",
            "passed": longest_cut <= max_allowed_cut + 0.4 and len(clips) >= sanity_min_cuts,
            "detail": f"{len(clips)} cuts | longest={longest_cut:.2f}s (limit {max_allowed_cut:.1f}s)",
        }
    )

    # 2. Multi-source diversity & source extraction ratio cap
    distinct_sources = len(per_source_used_sec)
    max_ratio_cfg = float(vis_rules.get("max_single_source_usage_ratio", 0.55))
    ratio_ok = True
    ratio_details: list[str] = []

    for src_p, raw_used in per_source_used_sec.items():
        if src_p.startswith(virtual_prefixes):
            ratio_details.append(f"{src_p} [Self-GFX]: {raw_used:.1f}s")
            continue
        p_obj = Path(src_p)
        if not p_obj.exists():
            hard_violations.append(f"Không tìm thấy file video nguồn: {src_p}")
            ratio_ok = False
            score -= 30
            continue
        src_dur = max(1.0, probe_duration_safe(p_obj))
        share = raw_used / src_dur
        mf_path = p_obj.parent / "manifest.json"
        is_self_generated = False
        if mf_path.exists():
            try:
                mf_data = json.loads(mf_path.read_text(encoding="utf-8"))
                src_type_m = str(mf_data.get("source_type") or "")
                is_self_generated = (
                    (src_type_m.startswith("generated_") and is_trusted_generated_manifest(mf_data)[0])
                    or src_type_m in ("generated_tactical_hud", "generated_ballistic_sim", "generated_editorial_graphics")
                    and is_trusted_generated_manifest(mf_data)[0]
                )
            except Exception:
                pass
        tag_suffix = " [Self-HUD]" if is_self_generated else ""
        ratio_details.append(f"{p_obj.parent.name}/{p_obj.name}{tag_suffix}: {share*100:.0f}% ({raw_used:.1f}s/{src_dur:.1f}s)")
        # Allow slightly higher share only if >=2 sources are mixed; exempt 100% self-authored HUD graphics
        effective_cap = max_ratio_cfg if distinct_sources == 1 else min(0.70, max_ratio_cfg + 0.12)
        if not is_self_generated and share > effective_cap:
            hard_violations.append(
                f"Trích xuất quá nhiều từ 1 video gốc ({share*100:.0f}% > {effective_cap*100:.0f}% cho phép tại {p_obj.name}). "
                f"Hãy giảm thời lượng lấy hoặc ghép thêm nguồn B-roll thứ 2!"
            )
            ratio_ok = False
            score -= 20

    min_pref_sources = int(stream_cfg.get("min_distinct_sources", vis_rules.get("min_distinct_sources", 2)))
    if distinct_sources >= 2:
        score = min(100.0, score + 6.0)
    elif min_pref_sources >= 2:
        warnings.append(
            "Đang dùng 1 nguồn video duy nhất. Khuyến nghị ghép >=2 nguồn B-roll khác nhau để tăng mức bảo vệ Fair Use lên tối đa."
        )
        score -= 6.0

    # 2b. Source Resolution, Anti-Blur, Anti-Shake, Black-Bar & Frame-Stutter Gate
    res_ok = True
    res_details: list[str] = []
    src_dims_map: dict[str, tuple[int, int]] = {}
    src_fps_map: dict[str, float] = {}
    src_shot_index_map: dict[str, list[dict[str, Any]]] = {}
    src_is_generated_map: dict[str, bool] = {}
    for src_p in per_source_used_sec:
        if src_p.startswith(virtual_prefixes):
            continue
        p_obj = Path(src_p)
        if not p_obj.exists():
            continue
        w_px, h_px, fps_val = probe_video_stream_safe(p_obj)
        src_dims_map[src_p] = (w_px, h_px)
        src_fps_map[src_p] = fps_val
        res_details.append(f"{p_obj.parent.name}:{w_px}x{h_px}")
        short_side = min(w_px, h_px)
        if 0 < short_side < 720:
            hard_violations.append(
                f"Nguồn video '{p_obj.parent.name}' có độ phân giải thấp ({w_px}x{h_px} < 720p) — "
                f"khi dựng dọc 9:16 sẽ bị phóng đại gây nhòe mờ nghiêm trọng! Bắt buộc tải nguồn >=1080p."
            )
            res_ok = False
            score -= 25

        mf_path = p_obj.parent / "manifest.json"
        is_gen_src = p_obj.parent.name.startswith("source_gfx_")
        if mf_path.is_file():
            try:
                mf_data = json.loads(mf_path.read_text(encoding="utf-8"))
                st_low = str(mf_data.get("source_type") or "").strip().lower()
                if st_low.startswith(("generated_", "synthetic")) or is_trusted_generated_manifest(mf_data)[0]:
                    is_gen_src = True
            except (OSError, ValueError, TypeError):
                is_gen_src = p_obj.parent.name.startswith("source_gfx_")
        src_is_generated_map[src_p] = is_gen_src

        idx_path = p_obj.parent / "shot_index.json"
        if not is_gen_src and idx_path.is_file():
            try:
                idx_data = json.loads(idx_path.read_text(encoding="utf-8"))
                if isinstance(idx_data.get("shots"), list):
                    src_shot_index_map[src_p] = idx_data["shots"]
            except (OSError, ValueError, TypeError):
                src_shot_index_map[src_p] = []

    stutter_reported = 0
    hygiene_reported = 0
    for idx, cl in enumerate(clips, 1):
        raw_src = str(cl.get("source_video_path") or default_src or "").strip()
        if not raw_src or raw_src.startswith(virtual_prefixes):
            continue
        src_p = str(Path(raw_src).resolve())
        if src_is_generated_map.get(src_p, False):
            continue
        slot_label = Path(src_p).parent.name
        spd_val = float(cl.get("speed") or 1.0)
        fps_val = src_fps_map.get(src_p, 0.0)

        # Block aggressive slow-motion (<0.75x) on <48fps real B-roll without motion interpolation (prevents 12-15fps judder)
        if 0.0 < fps_val < 48.0 and 0.0 < spd_val < 0.75 and not bool(cl.get("motion_interpolate")):
            eff_fps = fps_val * spd_val
            if stutter_reported < 8:
                hard_violations.append(
                    f"LÀM CHẬM GÂY GIẬT KHUNG HÌNH (Frame-Stutter Gate) tại Clip #{idx} ('{slot_label}'): "
                    f"speed={spd_val:.2f} trên nguồn {fps_val:.1f}fps làm tốc độ khung hình tụt còn {eff_fps:.1f}fps (< 18fps gây giật/rung nặng)! "
                    f"Hãy giữ speed >= 0.75 và bổ sung thêm shot B-roll thay vì kéo giãn clip."
                )
            stutter_reported += 1
            res_ok = False
            score -= 8

        # Cross-check indexed shot hygiene (`is_blurry`, `is_shaky`, `has_black_bars`) from `shot_index.json`
        idx_shots = src_shot_index_map.get(src_p)
        if idx_shots:
            c_st = float(cl.get("start") or 0.0)
            c_en = float(cl.get("end") or (c_st + float(cl.get("duration_sec") or 3.0)))
            c_mid = 0.5 * (c_st + c_en)
            matched_sh = None
            for cand_sh in idx_shots:
                if float(cand_sh.get("start") or 0.0) <= c_mid <= float(cand_sh.get("end") or 0.0):
                    matched_sh = cand_sh
                    break
            if matched_sh is not None:
                if bool(matched_sh.get("is_blurry")):
                    if hygiene_reported < 10:
                        hard_violations.append(
                            f"SHOT B-ROLL BỊ MỜ / OUT-OF-FOCUS tại Clip #{idx} ('{slot_label}' {c_st:.1f}-{c_en:.1f}s, "
                            f"sharpness={float(matched_sh.get('sharpness_score') or 0.0):.1f} < 45.0) — bắt buộc thay bằng đoạn B-roll sắc nét!"
                        )
                    hygiene_reported += 1
                    res_ok = False
                    score -= 10
                if bool(matched_sh.get("has_black_bars")):
                    if hygiene_reported < 10:
                        hard_violations.append(
                            f"SHOT DÍNH VIỀN ĐEN PILLARBOX/LETTERBOX (4:3) tại Clip #{idx} ('{slot_label}' {c_st:.1f}-{c_en:.1f}s) — "
                            f"bắt buộc crop full khung 16:9 hoặc thay nguồn chuẩn 16:9!"
                        )
                    hygiene_reported += 1
                    res_ok = False
                    score -= 10
                has_new_jitter = "jitter_accel_score" in matched_sh
                shake_val = float(matched_sh.get("camera_shake_score") or 0.0)
                is_true_shake = (
                    bool(matched_sh.get("is_shaky"))
                    if has_new_jitter
                    else (shake_val >= 16.0)
                )
                if is_true_shake:
                    if hygiene_reported < 10:
                        hard_violations.append(
                            f"SHOT B-ROLL BỊ RUNG LẮC CẦM TAY (Anti-Shake Gate) tại Clip #{idx} ('{slot_label}' {c_st:.1f}-{c_en:.1f}s, "
                            f"camera_shake={shake_val:.1f}, jitter_accel={float(matched_sh.get('jitter_accel_score') or 0.0):.1f}) — "
                            f"cấm đưa cảnh quay cầm tay rung giật vào video xuất bản; hãy đổi sang đoạn máy quay cố định/gimbal!"
                        )
                    hygiene_reported += 1
                    res_ok = False
                    score -= 10
    if stutter_reported > 8:
        hard_violations.append(f"... và {stutter_reported - 8} clip khác cũng vi phạm Frame-Stutter Gate (speed < 0.75 trên nguồn < 48fps).")
    if hygiene_reported > 10:
        hard_violations.append(f"... và {hygiene_reported - 10} lỗi chất lượng B-roll khác (rung / mờ / viền đen) từ shot_index.json.")

    clean_kin = bool(plan.get("clean_kinetic_style", False))
    if video_format != "long_16x9":
        for idx, cl in enumerate(clips, 1):
            raw_src = str(cl.get("source_video_path") or default_src or "").strip()
            if not raw_src:
                continue
            src_p = str(Path(raw_src).resolve())
            w_px, h_px = src_dims_map.get(src_p, (0, 0))
            frm = (cl.get("framing") or ("full_vertical" if clean_kin else "auto")).strip().lower()
            if w_px > h_px and 0 < h_px < 1080 and frm == "full_vertical":
                hard_violations.append(
                    f"Clip #{idx} ('{Path(src_p).parent.name}', {w_px}x{h_px}) dùng 'full_vertical' trên nguồn ngang <1080p "
                    f"(bề ngang hữu dụng chỉ {int(h_px*9/16)}px -> phóng đại {1080/max(1,int(h_px*9/16)):.1f}x gây mờ). "
                    f"Hãy nâng cấp nguồn lên >=1080p/4K hoặc đổi framing sang 'action_fill'!"
                )
                res_ok = False
                score -= 15

    checks.append(
        {
            "rule": "HD/4K Visual Sharpness & Anti-Blur Gate",
            "passed": res_ok,
            "detail": ", ".join(res_details),
        }
    )

    # 2c. Broadcast Motion & Visual Mix Guard (AI-Slop + Strict Chart Grammar + Real B-Roll Ratio)
    from graphics_guard import audit_graphics_and_visual_mix

    gfx_min_cuts = 3 if len(clips) >= 3 else min_cuts
    gfx_rep = audit_graphics_and_visual_mix(
        plan,
        dna,
        clips,
        max_allowed_cut=max_allowed_cut,
        min_cuts=gfx_min_cuts,
    )
    if not gfx_rep["passed"]:
        for v in gfx_rep["violations"]:
            hard_violations.append(v)
        score -= 22
    for w in gfx_rep.get("warnings") or []:
        warnings.append(w)
    checks.append(
        {
            "rule": "Broadcast Motion & Visual Mix Guard",
            "passed": gfx_rep["passed"],
            "detail": (
                f"real_broll={gfx_rep['real_broll_ratio'] * 100:.0f}% | "
                f"synthetic_slide={gfx_rep['synthetic_ratio'] * 100:.0f}% | "
                f"violations={len(gfx_rep['violations'])}"
            ),
        }
    )

    ai_disc_rep = resolve_effective_ai_disclosure(plan, plan_path)
    if ai_disc_rep["contradicted_by_explicit_false"]:
        hard_violations.append(
            "CHE GIẤU NHÃN AI TẠO SINH (YouTube Altered/Synthetic Policy): Timeline có nguồn AI photorealistic ("
            + ", ".join(ai_disc_rep["detected_sources"][:4])
            + ") nhưng script_plan.json lại đặt has_realistic_synthetic_media/contains_synthetic_media = false. Bắt buộc đổi sang true!"
        )
        score -= 20
    elif ai_disc_rep["missing_explicit_declaration"]:
        warnings.append(
            "TỰ ĐỘNG BẬT NHÃN AI ('Altered or synthetic content'): Phát hiện nguồn AI tạo sinh ("
            + ", ".join(ai_disc_rep["detected_sources"][:4])
            + ") chưa khai báo trong ai_disclosure — hệ thống sẽ tự động tích CÓ trong post_package.md & Publish Hub."
        )
    checks.append(
        {
            "rule": "YouTube Altered/Synthetic Disclosure Sync",
            "passed": not ai_disc_rep["contradicted_by_explicit_false"],
            "detail": (
                f"effective={ai_disc_rep['has_realistic_synthetic_media']} | "
                f"auto_detected={ai_disc_rep['auto_detected']} | "
                f"sources={len(ai_disc_rep['detected_sources'])}"
            ),
        }
    )

    # 3. Transformative Commentary Depth, Anti-AI-Slop Firewall & Human Burstiness
    narration_raw = (plan.get("narration_text") or "").strip()
    if not narration_raw and plan.get("scenes"):
        narration_raw = "\n\n".join(
            (sc.get("narration") or "").strip()
            for sc in (plan.get("scenes") or [])
            if (sc.get("narration") or "").strip()
        )
    if plan_target_market == "vi":
        overlay_callouts: list[dict[str, str]] = list(plan.get("callouts") or [])
        thumb_obj = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
        for tk in ("kicker", "highlight_metric", "headline", "subline"):
            tv = str(thumb_obj.get(tk) or "").strip()
            if tv:
                overlay_callouts.append({"text": tv})
        for sc in plan.get("scenes") or []:
            for sh in sc.get("shots") or []:
                ko = sh.get("kinetic_overlay")
                if isinstance(ko, dict):
                    for ok in ("label", "sublabel", "title", "subtitle", "kicker", "display_text", "left_tag", "right_tag", "left_sub", "right_sub"):
                        ov_txt = str(ko.get(ok) or "").strip()
                        if ov_txt:
                            overlay_callouts.append({"text": ov_txt})
        editorial_issues = audit_vietnamese_editorial_quality(
            narration_raw,
            plan.get("title_options") or ([plan["title"]] if plan.get("title") else []),
            overlay_callouts,
        )
    elif plan_target_market == "ja":
        ja_audit = audit_japanese_editorial_quality(
            plan,
            channel_id=plan_cid,
        )
        editorial_issues = list(ja_audit.get("errors") or [])
        warnings.extend(ja_audit.get("warnings") or [])
    else:
        editorial_issues = []
    narration_clean, _, _ = sanitize_narration_and_extract_highlights(narration_raw)
    narration = narration_clean
    words = narration_clean.split()
    low_narr = narration_clean.lower()
    if plan_target_market == "vi":
        w_count = len(words)
        unit_lbl = "từ"
        marker_hits = [m for m in ANALYTICAL_MARKERS_VI if m in low_narr]
    elif plan_target_market in ("ja", "zh"):
        w_count = len(re.sub(r"\s+", "", narration_clean))
        unit_lbl = "ký tự"
        marker_hits = [m for m in ANALYTICAL_MARKERS_JA if m in narration_clean]
    else:
        w_count = len(words)
        unit_lbl = "từ"
        marker_hits = [
            m
            for m in (
                "why",
                "because",
                "however",
                "data",
                "percent",
                "mengapa",
                "karena",
                "por qué",
                "dlaczego",
                "ponieważ",
                "jednak",
                "dane",
                "procent",
                "miliard",
                "milion",
                "zatem",
                "wskazuje",
                "warum",
                "weil",
                "jedoch",
                "daten",
                "prozent",
                "milliarden",
                "millionen",
                "ursache",
                "mechanismus",
                "insolvenz",
                "kosten",
                "왜",
                "이유",
                "그러나",
                "하지만",
                "데이터",
                "퍼센트",
                "원인",
                "심리",
                "실험",
                "결과",
            )
            if m in low_narr
        ]
    numeric_evidence = (
        re.findall(r"\d+(?:[.,]\d+)*%?", narration_clean)
        if plan_target_market in ("ja", "zh")
        else re.findall(r"\b\d+(?:[.,]\d+)*%?\b", narration_clean)
    )
    burst_stats = compute_script_burstiness(narration_clean)
    forensic_stats = compute_forensic_grounding(narration_clean)
    pinned_comment = (plan.get("pinned_comment") or "").strip()
    plan_archetype = (plan.get("narrative_archetype") or "").strip()
    episode_slug = resolve_episode_root(run_dir).name
    last_archetype = next(
        (
            r.get("narrative_archetype", "")
            for r in status.get("recent_productions", [])
            if r.get("narrative_archetype")
            and not is_same_episode_slug(str(r.get("run_slug") or ""), episode_slug)
            and r.get("run_slug") != run_dir.name
        ),
        "",
    )

    dna_mkt = str(dna.get("target_market") or dna.get("language") or "vi").strip().lower().split("-")[0]
    if isinstance(plan.get("target_word_count"), dict):
        wc_cfg = plan["target_word_count"]
    elif plan_target_market in ("ja", "zh") and dna_mkt == "vi":
        wc_cfg = {"min": 4200, "max": 6800} if video_format == "long_16x9" else {"min": 250, "max": 520}
    else:
        wc_cfg = stream_cfg.get("target_word_count") or style_rules.get("target_word_count", {})
    min_words = int(wc_cfg.get("min", 190))
    max_words = int(wc_cfg.get("max", 340))

    sanity_min_words = 40
    script_ok = True
    if editorial_issues:
        for iss in editorial_issues:
            hard_violations.append(iss)
        script_ok = False
        score -= 25
    if w_count < sanity_min_words:
        hard_violations.append(
            f"Kịch bản quá ngắn hoặc rỗng ({w_count} {unit_lbl} < {sanity_min_words} {unit_lbl} tối thiểu chống lỗi file)."
        )
        script_ok = False
        score -= 25
    elif w_count < min_words or w_count > max_words:
        scope_lbl = "chuẩn phóng sự ngắn 65–100s" if plan_target_market == "vi" and max_words <= 600 else "mốc tham khảo kênh"
        warnings.append(
            f"Độ dài kịch bản ({w_count} {unit_lbl}) nằm ngoài {scope_lbl} ({min_words}–{max_words} {unit_lbl}) — bỏ qua chặn cứng theo quy tắc Content-First Duration."
        )
    if len(numeric_evidence) < 2 and len(marker_hits) < 2:
        hard_violations.append(
            "Kịch bản thiếu dữ kiện định lượng / phân tích cơ chế cụ thể (cần >= 2 con số/thông số thực tế để đảm bảo giá trị biên tập gốc cho YouTube YPP)."
        )
        script_ok = False
        score -= 20
    if plan_archetype and plan_archetype not in NARRATIVE_ARCHETYPES:
        hard_violations.append(
            f"Kiểu mạch kể '{plan_archetype}' không hợp lệ. Chọn 1 trong: {list(NARRATIVE_ARCHETYPES.keys())}."
        )
        script_ok = False
        score -= 10
    elif plan_archetype and last_archetype and plan_archetype == last_archetype:
        hard_violations.append(
            f"Lặp lại kiểu mạch kể '{plan_archetype}' của ngay tập liền trước! Hãy xoay vòng sang kiểu khác (gợi ý: '{status['narrative_rotation']['recommended_next_archetype']}') để tránh lối mòn kênh."
        )
        script_ok = False
        score -= 15
    if not pinned_comment:
        warnings.append(
            "Chưa khai báo 'pinned_comment' trong script_plan.json — nên thêm 1 câu bình luận ghim đặt tình huống chọn phe để kéo mật độ Comment/1k gấp 2–4 lần mà không cần gượng ép câu hỏi ở cuối lời đọc."
        )

    checks.append(
        {
            "rule": "Human Storytelling Cadence & Anti-AI-Slop Gate",
            "passed": script_ok,
            "detail": (
                f"{w_count} words | CV={burst_stats['burstiness_cv']:.2f} | "
                f"forensic_units={forensic_stats['countable_unit_count']} | "
                f"spoken_bridges={forensic_stats['spoken_bridge_count']} | "
                f"arch={plan_archetype or 'unspecified'}"
            ),
        }
    )

    # 4. Anti-"Inauthentic / Repetitious Content" Check against DB & AI Clichés + 15s Hook / 35s Greeting Gate
    comp_policy_hook = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    vi_hedging_flagged = False
    if bool(comp_policy_hook.get("disallow_hedging_openers", False)):
        first_scene_narr = ""
        if scenes and isinstance(scenes[0], dict):
            first_scene_narr = str(scenes[0].get("narration") or "").strip()
        else:
            first_scene_narr = narration_clean[:320].strip()
        hedging_re = re.compile(
            r"^\s*(?:có\s+một\s+nghịch\s+lý\s+rất\s+lạ|có\s+một\s+chuyện\s+khá\s+thú\s+vị|"
            r"có\s+một\s+thực\s+tế\s+khá\s+lạ|mỗi\s+khi\s+người\s+việt\s+ngồi\s+bàn|"
            r"hôm\s+nay\s+chúng\s+ta\s+sẽ\s+cùng|xin\s+chào\s+các\s+bạn|chào\s+các\s+bạn\s*,?\s*đây\s+là)",
            flags=re.IGNORECASE | re.UNICODE,
        )
        if first_scene_narr and hedging_re.search(first_scene_narr):
            vi_hedging_flagged = True
            hard_violations.append(
                f"Lỗi Hook 0–15s: Mở bài đang rào đón chung chung hoặc chào kênh ngay câu đầu ('{first_scene_narr[:65]}...'). "
                f"Giây 0–10 bắt buộc ném thẳng chi tiết thời sự sắc bén nhất hoặc bài toán tiền thật!"
            )
            score -= 20
        min_greet_words = int(comp_policy_hook.get("min_greeting_delay_words", 0) or 0)
        if min_greet_words > 0 and video_format == "long_16x9":
            early_window = " ".join(narration_clean.split()[:min_greet_words]).lower()
            if re.search(r"(?:chào\s+các\s+bạn|đây\s+là\s+góc\s+nhìn\s+của\s+vũ|chào\s+mừng\s+bạn\s+đến\s+với)", early_window):
                hard_violations.append(
                    f"Lỗi Hook 0–35s: Câu chào kênh xuất hiện quá sớm trong {min_greet_words} từ đầu (~35 giây đầu). "
                    f"Hãy đẩy câu chào xuống sau giây thứ 35 hoặc bỏ hẳn!"
                )
                score -= 15

    hook_outro_rep = audit_hook_and_outro_slop(
        plan,
        target_market=plan_target_market,
        video_format=video_format,
        archetype=str(comp_policy_hook.get("production_archetype") or ""),
        channel_id=plan_cid,
        disallow_hedging=bool(comp_policy_hook.get("disallow_hedging_openers", False)),
        already_flagged_vi_hedging=vi_hedging_flagged,
    )
    for err in hook_outro_rep["hard_errors"]:
        hard_violations.append(err)
        score -= 15
    for wrn in hook_outro_rep["warnings"]:
        warnings.append(wrn)
    checks.append(
        {
            "rule": "First-30s & Outro Retention Hygiene",
            "passed": len(hook_outro_rep["hard_errors"]) == 0 and hook_outro_rep["opener_clean"] and hook_outro_rep["outro_clean"],
            "detail": f"opener_clean={hook_outro_rep['opener_clean']} | outro_clean={hook_outro_rep['outro_clean']}",
        }
    )

    cliches = [c for c in style_rules.get("forbidden_ai_cliches", []) if c.lower() in low_narr]
    inauth_ok = True
    if cliches:
        hard_violations.append(
            f"Phát hiện câu văn mẫu AI sáo rỗng bị cấm trong DNA kênh: {cliches}."
        )
        inauth_ok = False
        score -= 15

    curr_tri = _content_shingles(narration, plan_target_market)
    max_sim = 0.0
    most_sim_slug = ""
    for prev in status["recent_productions"]:
        prev_slug = str(prev.get("run_slug") or "")
        if prev_slug == run_dir.name or is_same_episode_slug(prev_slug, episode_slug):
            continue
        if prev_slug.startswith("_"):
            # scratch/test renders (`_test_*`) are never published -> not a repetition risk
            continue
        prev_tri = _content_shingles(prev.get("narration_text") or "", plan_target_market)
        if curr_tri and prev_tri:
            sim = len(curr_tri & prev_tri) / max(1, len(curr_tri | prev_tri))
            if sim > max_sim:
                max_sim = sim
                most_sim_slug = prev["run_slug"]

    if max_sim > 0.32:
        hard_violations.append(
            f"Cấu trúc lời bình lặp lại quá giống video trước '{most_sim_slug}' (trigram overlap={max_sim*100:.1f}% > 32%) — nguy cơ dính lỗi Inauthentic Content!"
        )
        inauth_ok = False
        score -= 25

    checks.append(
        {
            "rule": "Anti-Inauthentic & Non-Repetitive Fingerprint",
            "passed": inauth_ok,
            "detail": f"max_overlap_vs_history={max_sim*100:.1f}% | cliches={len(cliches)}",
        }
    )

    # 4a. Topic Duplication Guard (blocks creating/rendering videos too similar to existing episodes/drafts)
    topic_dup_ok = True
    topic_dup_detail = "clean"
    try:
        from channel_manager import audit_plan_topic_duplication

        td_rep = audit_plan_topic_duplication(plan_cid, plan, run_slug=episode_slug)
        if td_rep.get("status") == "BLOCKED_DUPLICATE":
            topic_dup_ok = False
            score -= 30
            for td_reason in td_rep.get("reasons") or []:
                hard_violations.append(f"[Topic Duplication Guard] {td_reason}")
            topic_dup_detail = f"BLOCKED_DUPLICATE ({len(td_rep.get('duplicate_matches') or [])} matches)"
        else:
            for td_warn in td_rep.get("warnings") or []:
                if "Trụ cột" not in td_warn:
                    warnings.append(f"[Topic Duplication Guard] {td_warn}")
            topic_dup_detail = f"status={td_rep.get('status', 'OK')} | warnings={len(td_rep.get('warnings') or [])}"
    except Exception as exc:
        topic_dup_ok = False
        score -= 30
        hard_violations.append(f"[Topic Duplication Guard] Fail-closed — không kiểm tra được kho chủ đề: {exc}")
        topic_dup_detail = f"ERROR_FAIL_CLOSED ({exc})"

    checks.append(
        {
            "rule": "Topic Duplication Guard (Chống trùng chủ đề kịch bản & video)",
            "passed": topic_dup_ok,
            "detail": topic_dup_detail,
        }
    )

    # 4b. YPP Multi-Source Editorial Synthesis Check (anti-1:1 translation / Original Commentary)
    editorial_sources: list[str] = []
    seen_ed_sources: set[str] = set()
    for src_field in ("research_sources", "source_credits", "reference_sources"):
        raw_val = plan.get(src_field)
        if not raw_val:
            continue
        items = raw_val.splitlines() if isinstance(raw_val, str) else (raw_val if isinstance(raw_val, list) else [])
        for it in items:
            if isinstance(it, dict):
                txt = str(it.get("title") or it.get("name") or it.get("url") or it.get("source") or "").strip()
            else:
                txt = str(it).strip()
            if not txt:
                continue
            key = txt.lower()
            if key not in seen_ed_sources:
                seen_ed_sources.add(key)
                editorial_sources.append(txt)

    from fiction_guard import audit_original_fiction

    fiction_res = audit_original_fiction(plan, dna)
    for fe in fiction_res["errors"]:
        hard_violations.append(fe)
        score -= 10
    warnings.extend(fiction_res["warnings"])
    if fiction_res["applies"] or fiction_res["errors"]:
        checks.append(
            {
                "rule": "Original Fiction Guard (declaration + no-text images + disclaimer + AI disclosure)",
                "passed": fiction_res["passed"],
                "detail": f"applies={fiction_res['applies']} | errors={len(fiction_res['errors'])} | {fiction_res['stats']}",
            }
        )
    if fiction_res["applies"]:
        from fiction_guard import audit_illustration_reuse

        reuse_res = audit_illustration_reuse(plan, dna, resolve_episode_root(run_dir))
        for fe in reuse_res["errors"]:
            hard_violations.append(fe)
            score -= 10
        warnings.extend(reuse_res["warnings"])
        checks.append(
            {
                "rule": "Illustration Reuse Guard (ảnh riêng mỗi tập, không trùng tập khác)",
                "passed": reuse_res["passed"],
                "detail": f"{reuse_res['stats']}",
            }
        )

    synthesis_ok = True
    if fiction_res["applies"]:
        pass  # original fiction has no research sources; originality is proven by fiction_guard instead
    elif len(editorial_sources) == 1:
        warnings.append(
            f"Chỉ khai báo 1 nguồn tư liệu/tham khảo ('{editorial_sources[0][:80]}') — nguy cơ bị coi là dịch 1:1 / Reused Content. "
            "Khuyến nghị tổng hợp từ tối thiểu 2–3 nguồn độc lập và bổ sung dữ liệu thực tế của thị trường mục tiêu."
        )
        synthesis_ok = False
        score -= 5.0
    elif len(editorial_sources) == 0 and video_format == "long_16x9":
        warnings.append(
            "Chưa khai báo nguồn tư liệu ('research_sources' / 'source_credits') cho video dài 16:9. "
            "Khuyến nghị tổng hợp và ghi nhận tối thiểu 2–3 nguồn độc lập để củng cố giá trị phân tích gốc (Original Commentary) khi duyệt YPP."
        )

    checks.append(
        {
            "rule": "YPP Multi-Source Editorial Synthesis (>=2 Sources)",
            "passed": synthesis_ok,
            "detail": (
                "waived: original_fiction"
                if fiction_res["applies"]
                else f"declared_sources={len(editorial_sources)} (recommended>=2-3)"
            ),
        }
    )

    # 5. Community Guidelines, Commerce & Rival Watermark Lexicon
    hook_banner = (plan.get("hook_banner") or "").strip()
    titles_list = [
        str(t).strip()
        for t in (plan.get("title_options") or ([plan["title"]] if plan.get("title") else []))
        if str(t).strip()
    ]
    titles_blob = " ".join(titles_list)
    caption = (plan.get("caption") or "").strip()
    video_description = (plan.get("video_description") or "").strip()
    thumb_cfg = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
    thumb_text_blob = " ".join(
        str(thumb_cfg.get(k) or "").strip()
        for k in ("kicker", "sub_badge", "highlight_metric", "headline", "subline")
    ).strip()
    all_text_low = f"{hook_banner} {narration} {titles_blob} {caption} {video_description} {thumb_text_blob}".lower()

    banned_found = [
        p for p in POLICY_BANNED_PHRASES
        if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", all_text_low, flags=re.UNICODE)
    ]
    visible_overlay_low = f"{hook_banner} {titles_blob} {thumb_text_blob}".lower()
    rival_found = [w for w in RIVAL_PLATFORM_WATERMARK_WORDS if re.search(rf"\b{w}\b", visible_overlay_low)]

    policy_ok = True
    if banned_found:
        hard_violations.append(f"Vi phạm từ khóa nhạy cảm/chính sách nền tảng: {banned_found}")
        policy_ok = False
        score -= 35
    if rival_found:
        hard_violations.append(
            f"Tiêu đề, Thumbnail hoặc Hook Banner nhắc tên nền tảng đối thủ ({rival_found}) — dễ bị thuật toán Shorts/Reels bóp đề xuất."
        )
        policy_ok = False
        score -= 15

    checks.append(
        {
            "rule": "Platform Community & Cross-Posting Policy",
            "passed": policy_ok,
            "detail": "Clean" if policy_ok else f"banned={banned_found}, rival={rival_found}",
        }
    )

    # 5b. Mandatory Publish Package & YouTube Algorithm Metadata Gate (Titles + Description + Tags + Thumbnail)
    from youtube_metadata import audit_youtube_metadata

    pub_ok = True
    effective_desc = video_description or caption
    if len(titles_list) < 2:
        hard_violations.append(
            f"Thiếu bộ tiêu đề video (`title_options` cần tối thiểu 2–3 phương án A/B Testing, hiện có {len(titles_list)})."
        )
        pub_ok = False
        score -= 12
    if len(effective_desc) < 50:
        hard_violations.append(
            f"Thiếu mô tả video (`video_description` hoặc `caption` phải >= 50 ký tự, hiện có {len(effective_desc)} ký tự)."
        )
        pub_ok = False
        score -= 12

    yt_meta_res = audit_youtube_metadata(plan)
    for err in yt_meta_res["hard_errors"]:
        hard_violations.append(err)
        pub_ok = False
        score -= 10
    for warn in yt_meta_res["warnings"]:
        warnings.append(warn)

    thumb_hl = str(thumb_cfg.get("headline") or "").strip()
    if not thumb_hl:
        warnings.append(
            "Chưa khai báo khối `thumbnail` (`headline`, `highlight_metric`, `kicker`) trong script_plan.json — "
            "video_builder.py sẽ tự sinh thumbnail fallback từ tiêu đề, nhưng nên viết chữ riêng 3–6 từ cho CTR cao hơn."
        )
    elif len(thumb_hl.split()) > 9:
        warnings.append(
            f"Chữ chính trên thumbnail (`thumbnail.headline`) hơi dài ({len(thumb_hl.split())} từ > 8 từ) — nên rút gọn 3–6 từ để đọc rõ trên điện thoại."
        )

    yt_stats = yt_meta_res["stats"]
    checks.append(
        {
            "rule": "Publish Package & YouTube Metadata SEO (Title + Desc + Tags + Thumbnail + Studio Elements)",
            "passed": pub_ok,
            "detail": (
                f"titles={len(titles_list)} (max={yt_stats['max_title_len']}ch) | desc={len(effective_desc)}ch | "
                f"tags={yt_stats['youtube_tags_count']} ({yt_stats['youtube_tags_budget']}/500ch) | "
                f"hashtags={yt_stats['hashtags_count']} | cards={yt_stats.get('info_cards_count', 0)} | "
                f"quizzes={yt_stats.get('video_quizzes_count', 0)} | thumb_spec={'custom' if thumb_hl else 'auto_fallback'}"
            ),
        }
    )

    # 5b-2. Packaging CTR & Title<->Thumbnail Complementarity Audit (Soft CTR Quality Gate)
    from packaging_guard import audit_packaging

    pkg_res = audit_packaging(plan, plan_path=plan_path)
    for pw in pkg_res["warnings"]:
        warnings.append(pw)
    pkg_stats = pkg_res["stats"]
    checks.append(
        {
            "rule": "Packaging CTR & Title<->Thumbnail Synergy",
            "passed": pkg_res["score"] >= 70,
            "detail": (
                f"score={pkg_res['score']}/100 ({pkg_res['grade']}) | "
                f"thumb_load={pkg_stats['thumb_total_load']}{pkg_stats['thumb_load_unit']} ({pkg_stats['thumb_active_slots']} slots) | "
                f"max_overlap={int(pkg_stats['max_title_thumb_overlap'] * 100)}% | "
                f"max_ab_sim={int(pkg_stats['max_ab_title_similarity'] * 100)}%"
            ),
        }
    )

    # 5c. Vietnam Map Sovereignty Guard (Hoàng Sa & Trường Sa — Nghị định 14/2022/NĐ-CP)
    # Enforced for Vietnam-market channels; waived for foreign/international target markets.
    if is_foreign_market:
        checks.append(
            {
                "rule": "Vietnam Map Sovereignty Guard (Hoàng Sa & Trường Sa)",
                "passed": True,
                "detail": (
                    f"waived_for_foreign_market={plan_target_market or plan_map_standard} "
                    "(international/target-market map standard)"
                ),
            }
        )
    else:
        map_visual_re = re.compile(
            r"(?:\bbản đồ\b|\blược đồ\b|\bmap\b|\batlas\b|\bcartograph|\bgeopolit[^\n]{0,20}map|\bworld map\b|\basia map\b|\bvietnam map\b)",
            flags=re.IGNORECASE | re.UNICODE,
        )
        vn_region_re = re.compile(
            r"(?:\bviệt nam\b|\bvietnam\b|\bvnm\b|\bbiển đông\b|\bsouth china sea\b|\beast sea\b|\bđông nam á\b|\bsoutheast asia\b|\basean\b|\bchâu á\b|\basia\b|\bđông dương\b|\bindochina\b|\bthế giới\b|\bworld\b|\btoàn cầu\b|\bglobal\b)",
            flags=re.IGNORECASE | re.UNICODE,
        )
        map_sov_ok = True
        external_map_blocked = 0
        external_map_warned = 0
        manifest_cache: dict[str, dict[str, Any]] = {}

        for idx, cl in enumerate(clips, 1):
            ko = cl.get("kinetic_overlay") if isinstance(cl.get("kinetic_overlay"), dict) else {}
            vl = cl.get("visual_layer") if isinstance(cl.get("visual_layer"), dict) else {}
            hf = cl.get("hyperframes") if isinstance(cl.get("hyperframes"), dict) else {}
            ko_mode = str(ko.get("mode") or ko.get("type") or "").strip().lower()
            vl_type = str(vl.get("type") or "").strip().lower()
            if (ko_mode == "map_zoom" and ko.get("show_vn_islands") is False) or (
                vl_type == "map" and vl.get("show_vn_islands") is False
            ):
                hard_violations.append(
                    f"Shot #{idx} (`map_zoom`/`map`) đặt `show_vn_islands=false` — BỊ CẤM tuyệt đối theo quy tắc chủ quyền bản đồ Việt Nam (luôn phải hiển thị Quần đảo Hoàng Sa & Trường Sa)."
                )
                map_sov_ok = False
                score -= 35
            for obj_name, obj in (("kinetic_overlay", ko), ("visual_layer", vl), ("hyperframes", hf)):
                if not obj:
                    continue
                sh_map_std = str(obj.get("map_standard") or "").strip().lower()
                sh_mkt = str(obj.get("target_market") or "").strip().lower().split("-")[0]
                sh_lang = str(obj.get("lang") or obj.get("language") or "").strip().lower().split("-")[0]
                if sh_map_std or (sh_mkt and sh_mkt != "vi") or (
                    (ko_mode == "map_zoom" or vl_type == "map") and sh_lang and sh_lang != "vi"
                ):
                    hard_violations.append(
                        f"Shot #{idx} ({obj_name}) cố ghi đè chuẩn bản đồ/thị trường (`map_standard='{sh_map_std}'`, "
                        f"`target_market='{sh_mkt}'`, `lang='{sh_lang}'`) trên kênh Việt Nam — BỊ CẤM tuyệt đối để bảo vệ chủ quyền bản đồ."
                    )
                    map_sov_ok = False
                    score -= 35

            src_raw = str(cl.get("source_video_path") or default_src or "").strip()
            is_self_generated = ko_mode in {
                "map_zoom", "chapter_card", "parchment_diagram",
                "bar_chart", "line_chart", "sankey_flow", "donut_breakdown",
            }
            mf_data: dict[str, Any] = {}
            if src_raw:
                src_dir = str(Path(src_raw).resolve().parent)
                if src_dir not in manifest_cache:
                    mf_p = Path(src_dir) / "manifest.json"
                    if mf_p.exists():
                        try:
                            manifest_cache[src_dir] = json.loads(mf_p.read_text(encoding="utf-8"))
                        except Exception:
                            manifest_cache[src_dir] = {}
                    else:
                        manifest_cache[src_dir] = {}
                mf_data = manifest_cache[src_dir]
                src_type = str(mf_data.get("source_type") or "")
                if src_type.startswith("generated_") and is_trusted_generated_manifest(mf_data)[0]:
                    is_self_generated = True

            if not is_self_generated:
                rem_cfg = cl.get("remotion") if isinstance(cl.get("remotion"), dict) else {}
                rem_blob = json.dumps(rem_cfg, ensure_ascii=False) if rem_cfg else ""
                shot_blob = " ".join(
                    str(x or "")
                    for x in (
                        cl.get("visual_verified"),
                        cl.get("loc_tag"),
                        cl.get("visual_intent"),
                        mf_data.get("title"),
                        mf_data.get("description"),
                        rem_blob,
                    )
                ).strip()
                has_map = bool(map_visual_re.search(shot_blob))
                has_vn_region = bool(vn_region_re.search(shot_blob))
                raw_sov_flag = bool(cl.get("map_sovereignty_verified", False))
                has_visual_evidence = False
                if raw_sov_flag:
                    # Require real extracted frames/verify_sheet/image on disk to prove visual inspection
                    if src_raw:
                        cs_file = Path(src_raw).resolve().parent / "shot_grid" / "contact_sheet.jpg"
                        has_visual_evidence = cs_file.exists()
                    if not has_visual_evidence:
                        vs_file = run_dir / "verify_sheets" / "verify_sheet_01.jpg"
                        has_visual_evidence = vs_file.exists()
                    if not has_visual_evidence and cl.get("source_image_path"):
                        has_visual_evidence = Path(str(cl["source_image_path"])).exists()
                is_sov_verified = raw_sov_flag and has_visual_evidence
                if has_map and has_vn_region and not is_sov_verified:
                    extra_hint = (
                        " (Đã gắn `map_sovereignty_verified=true` nhưng CHƯA có `contact_sheet.jpg` hoặc `verify_sheet_01.jpg` làm bằng chứng đã soi!)"
                        if raw_sov_flag and not has_visual_evidence
                        else ""
                    )
                    hard_violations.append(
                        f"Shot #{idx} sử dụng B-roll bản đồ ngoài liên quan Việt Nam/Biển Đông/Châu Á/Thế giới nhưng chưa xác thực chủ quyền{extra_hint}! "
                        f"Bắt buộc thay bằng bản đồ vector nội bộ (`map_zoom` / `doc_renderer` tự động gắn Hoàng Sa & Trường Sa), "
                        f"hoặc soi khung hình thật đảm bảo có đủ Hoàng Sa & Trường Sa, không có đường lưỡi bò rồi mới gắn `\"map_sovereignty_verified\": true`."
                    )
                    map_sov_ok = False
                    external_map_blocked += 1
                    score -= 30
                elif has_map and not is_sov_verified:
                    warnings.append(
                        f"Shot #{idx} có yếu tố bản đồ ngoài — hãy kiểm tra trực quan khung hình đảm bảo không dính bản đồ Việt Nam thiếu Hoàng Sa/Trường Sa hoặc đường lưỡi bò (gắn `\"map_sovereignty_verified\": true` sau khi duyệt)."
                    )
                    external_map_warned += 1

        thumb_blob = " ".join(
            str(thumb_cfg.get(k) or "")
            for k in ("kicker", "sub_badge", "headline", "subline", "bg_image", "bg_video_path")
        ).strip()
        if map_visual_re.search(thumb_blob) and vn_region_re.search(thumb_blob) and not bool(thumb_cfg.get("map_sovereignty_verified", False)):
            hard_violations.append(
                "Thumbnail tham chiếu bản đồ ngoài khu vực Việt Nam/Biển Đông/Châu Á/Thế giới nhưng chưa gắn `thumbnail.map_sovereignty_verified=true` sau khi kiểm tra đủ Hoàng Sa & Trường Sa."
            )
            map_sov_ok = False
            score -= 25

        checks.append(
            {
                "rule": "Vietnam Map Sovereignty Guard (Hoàng Sa & Trường Sa)",
                "passed": map_sov_ok,
                "detail": (
                    f"blocked_external_maps={external_map_blocked} | "
                    f"warned_external_maps={external_map_warned}"
                ),
            }
        )

    # 6. Channel Voice Consistency
    expected_voice = style_rules.get("voice", "vi-VN-HoaiMyNeural")
    actual_voice = plan.get("voice") or expected_voice
    voice_ok = actual_voice == expected_voice
    if not voice_ok:
        warnings.append(
            f"Giọng đọc trong plan ({actual_voice}) khác giọng định vị kênh ({expected_voice}). Nên giữ 1 giọng xuyên suốt."
        )
        score -= 5

    checks.append(
        {
            "rule": "Channel DNA Voice Identity",
            "passed": voice_ok,
            "detail": f"voice={actual_voice} (expected {expected_voice})",
        }
    )

    # 7. Personal Commentary Persona & Dual-Output Gate (when enabled in Channel DNA, e.g. goc_nhin_vu)
    persona_cfg = dna.get("positioning", {}).get("author_persona") or {}
    if persona_cfg.get("require_first_person_stance"):
        fp_pronoun = (persona_cfg.get("first_person_pronoun") or "tôi").strip().lower()
        has_fp = bool(re.search(rf"(?<!\w){re.escape(fp_pronoun)}(?!\w)", low_narr, flags=re.UNICODE))
        if not has_fp:
            hard_violations.append(
                f"Kịch bản kênh cá nhân '{dna.get('channel_name')}' thiếu đại từ xưng hô định danh '{fp_pronoun}'! "
                f"Phải thể hiện rõ góc nhìn cá nhân của {persona_cfg.get('author_name', 'tác giả')} thay vì văn thuyết minh vô danh."
            )
            score -= 15
        checks.append(
            {
                "rule": "Personal Author Stance & Pronoun",
                "passed": has_fp,
                "detail": f"pronoun='{fp_pronoun}' present={has_fp}",
            }
        )
        if persona_cfg.get("preserve_user_seed_thesis"):
            ep_root = resolve_episode_root(plan_path)
            brief_file = ep_root / "vu_brief.json"
            if brief_file.exists():
                try:
                    brief_d = json.loads(brief_file.read_text(encoding="utf-8"))
                    seed_thesis = str(brief_d.get("vu_raw_thesis") or "").strip()
                    if seed_thesis:
                        _vi_sw = {"của", "và", "các", "những", "trong", "cho", "với", "này", "khi", "một", "là", "có", "không", "được", "tôi", "bạn", "nhưng", "vì", "nên", "thì", "mà", "để", "từ", "đến", "trên", "dưới", "về", "ra", "vào"}
                        t_toks = [t for t in re.findall(r"[0-9a-zA-ZÀ-ỹ]{3,}", seed_thesis.lower()) if t not in _vi_sw]
                        uniq_toks = list(dict.fromkeys(t_toks))
                        if len(uniq_toks) >= 5:
                            hit_cnt = sum(1 for t in uniq_toks if t in low_narr)
                            cov = hit_cnt / len(uniq_toks)
                            if cov < 0.15:
                                hard_violations.append(
                                    f"LỆCH LUẬN ĐIỂM GỐC TÁC GIẢ (`vu_raw_thesis`): tỷ lệ từ khóa cốt lõi từ ý của Vũ chỉ đạt {cov*100:.0f}% (<15%). "
                                    f"Không được tự ý bẻ lái sang chủ đề khác ngoài ý gốc!"
                                )
                                score -= 18
                except Exception:
                    pass

    dual_cfg = dna.get("dual_output_spec") or {}
    if dual_cfg.get("require_editorial_article"):
        art_name = dual_cfg.get("article_filename") or "editorial_article.md"
        art_path = (run_dir / art_name) if (run_dir / art_name).exists() else (run_dir.parent / art_name)
        art_wc_cfg = dual_cfg.get("article_word_count") or {}
        art_min = int(art_wc_cfg.get("min", 650))
        art_max = int(art_wc_cfg.get("max", 1250))
        art_ok = True
        art_detail = ""
        if not art_path.exists():
            hard_violations.append(
                f"Thiếu bài viết bình luận độc lập '{art_name}' trong thư mục run! "
                f"Kênh '{dna.get('channel_name')}' bắt buộc xuất bộ đôi Bài viết bình luận + Video 9:16."
            )
            art_ok = False
            art_detail = f"missing {art_name}"
            score -= 20
        else:
            art_text = art_path.read_text(encoding="utf-8").strip()
            art_words = len(re.findall(r"\w+", art_text))
            art_detail = f"{art_name}: {art_words} words"
            if art_words < 150:
                hard_violations.append(
                    f"Bài viết '{art_name}' quá ngắn/rỗng ({art_words} từ < 150 từ tối thiểu)."
                )
                art_ok = False
                score -= 15
            elif art_words < art_min or art_words > art_max:
                warnings.append(
                    f"Độ dài bài viết '{art_name}' ({art_words} từ) nằm ngoài mốc tham khảo kênh ({art_min}–{art_max} từ) — bỏ qua chặn cứng theo quy tắc Content-First Duration."
                )
        checks.append(
            {
                "rule": "Dual-Output Standalone Commentary Article",
                "passed": art_ok,
                "detail": art_detail,
            }
        )

    # 8. YouTube Copyright & YPP License Gate (for channels with `compliance_policy`)
    license_gate = str(plan.get("license_gate") or comp_policy.get("license_gate") or "off").strip().lower()
    if license_gate in ("warn", "strict"):
        unverified_sources: list[str] = []
        cleared_sources: list[str] = []
        seen_media_keys: set[str] = set()
        for cl in clips:
            for key in ("source_video_path", "source_image_path"):
                m_raw = str(cl.get(key) or "").strip()
                if not m_raw or m_raw in seen_media_keys:
                    continue
                seen_media_keys.add(m_raw)
                m_path = Path(m_raw)
                mf_file = m_path.parent / "manifest.json"
                mf_d: dict[str, Any] = {}
                if mf_file.exists():
                    try:
                        mf_d = json.loads(mf_file.read_text(encoding="utf-8"))
                    except Exception:
                        mf_d = {}
                lic_val = str(cl.get("license") or mf_d.get("license") or "").strip()
                url_val = str(cl.get("source_url") or mf_d.get("original_url") or mf_d.get("source_url") or "").strip()
                up_val = str(mf_d.get("uploader") or mf_d.get("author") or "").strip()
                st_val = str(mf_d.get("source_type") or cl.get("source_type") or "").strip()
                if _is_cleared_license(lic_val, url=url_val, channel=up_val, source_type=st_val, manifest=mf_d or None):
                    cleared_sources.append(m_path.parent.name or m_path.name)
                else:
                    unverified_sources.append(m_path.parent.name or m_path.name)

        lic_ok = True
        if unverified_sources:
            msg_lic = (
                f"Nguồn chưa xác minh giấy phép CC/Public Domain/Royalty-Free ({', '.join(unverified_sources)}): "
                f"dùng YouTube Standard License có thể bị chủ gốc đánh gậy bản quyền thủ công."
            )
            if license_gate == "strict":
                hard_violations.append(msg_lic)
                lic_ok = False
                score -= 20
            else:
                warnings.append(msg_lic)
                score -= 4
        if cleared_sources and not (plan.get("source_credits") or []):
            warnings.append(
                f"Đã dùng nguồn mở ({', '.join(cleared_sources)}) nhưng chưa khai báo `source_credits` trong script_plan.json để ghi credit vào mô tả YouTube."
            )
        if str(plan.get("tts_engine") or "").strip().lower() == "edge" and plan_target_market in ("ja", "pl", "de"):
            warnings.append(
                f"Đang dùng Edge TTS miễn phí (`{plan_target_market}`): hợp để test nhịp, nhưng để giảm rủi ro YouTube YPP *Inauthentic Content* khi đăng dài hạn nên cân nhắc nâng cấp giọng (VOICEVOX / ElevenLabs / Gemini TTS)."
            )
        checks.append(
            {
                "rule": "YouTube Copyright & YPP License Gate",
                "passed": lic_ok,
                "detail": f"gate={license_gate} | cleared={len(cleared_sources)} | unverified={len(unverified_sources)}",
            }
        )

    final_score = round(max(0.0, min(100.0, score)), 1)
    passed = len(hard_violations) == 0 and final_score >= 75.0

    report = {
        "passed": passed,
        "safety_score": final_score,
        "distinct_sources_count": distinct_sources,
        "clips_count": len(clips),
        "longest_cut_sec": round(longest_cut, 2),
        "word_count": w_count,
        "hard_violations": hard_violations,
        "warnings": warnings,
        "checks": checks,
    }

    target_out = out_json or (run_dir / "compliance_report.json")
    target_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    status_color = "green" if passed else "red"
    console.print(
        Panel(
            f"Trạng thái: [bold {status_color}]{'PASSED (ĐẠT CHUẨN XUẤT BẢN)' if passed else 'BLOCKED (CẦN SỬA TRƯỚC KHI RENDER)'}[/bold {status_color}] | "
            f"Điểm an toàn pháp lý: [bold]{final_score}/100[/bold]\n"
            + (
                "\n".join(f"[red]✖ {v}[/red]" for v in hard_violations)
                if hard_violations
                else "[green]✔ Vượt qua toàn bộ kiểm tra Fair Use, Reused Content, Inauthentic Content & Chính sách Cộng đồng.[/green]"
            )
            + ("\n" + "\n".join(f"[yellow]⚠ {w}[/yellow]" for w in warnings) if warnings else ""),
            title=f"Compliance Audit: {plan.get('project_name', run_dir.name)}",
        )
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube / TikTok / Reels Legal & Policy Compliance Guard")
    parser.add_argument("--channel", default="", help="Optional channel_id (e.g. tech_decode, conflict_osint, goc_nhin_vu)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_src = sub.add_parser("audit-sources", help="Audit hunted video candidates BEFORE downloading")
    p_src.add_argument("--candidates", required=True, help="JSON file from trend_forecaster.py hunt")
    p_src.add_argument("--out", required=True, help="Output JSON path for approved safe sources")
    p_src.add_argument(
        "--strict-license",
        action="store_true",
        help="Reject YouTube Standard License candidates without Creative Commons / Public Domain / Royalty-Free license",
    )

    p_plan = sub.add_parser("audit-plan", help="Audit script_plan.json BEFORE rendering MP4")
    p_plan.add_argument("--plan", required=True, help="Path to script_plan.json")
    p_plan.add_argument("--out", default="", help="Optional custom compliance_report.json path")
    p_plan.add_argument("--strict-exit", action="store_true", help="Exit with code 2 if compliance fails")

    args = parser.parse_args()
    if args.channel:
        os.environ["SVP_CHANNEL"] = args.channel.strip()
    if args.cmd == "audit-sources":
        audit_source_candidates(Path(args.candidates), Path(args.out), strict_license=bool(args.strict_license))
    elif args.cmd == "audit-plan":
        out_p = Path(args.out) if args.out else None
        rep = audit_script_plan(Path(args.plan), out_p)
        if args.strict_exit and not rep["passed"]:
            sys.exit(2)


if __name__ == "__main__":
    main()
