#!/usr/bin/env python3
"""
Companion Kit Manager (`src/companion_kit.py`) — Shared Core (`D:\\social-video-pipeline`).

Manages optional/ready-to-post Companion Assets alongside Long-form episodes (`episode_root`):
  1. `social_posts.md`: Ready-to-copy short posts tailored by channel market (`vi`, `ja`, `pl`):
       - YouTube Community Post (Text Teaser + Image/Thumbnail attachment note)
       - YouTube Community Poll (Question + 3-4 options strictly <= 65 chars + follow-up note)
       - Market-native short social posts:
           * `vi`: Facebook Short Status + Threads Post (<= 500 chars)
           * `ja`: X (Twitter) Post (<= 280 weighted chars; CJK counts as 2)
           * `pl`: Facebook Short Post + X (Twitter) Post (<= 280 weighted chars)
  2. Companion Teaser Short (`<episode_root>/short/final_short.mp4` + `short/post_package.md`):
       - Tiered by `pipeline_profile.companion_kit.companion_short_policy`:
           * `required`: Economics / Commentary / Finance / Geo-Map channels
             (`goc_nhin_vu`, `rozsadny_portfel_pl`, `hokai_keizai_jp`, `map_keizai_jp`, `mapa_ekonomii_pl`)
           * `optional_sleep_safe`: Deep Ambient / Sleep Space channels (`kosmos_nauka_pl`) —
             short posts always generated; 9:16 Shorts disabled by default to protect Long AVD/CTR.
           * `on_demand`: Standby or special channels — generated when requested.
       - Shares `<episode_root>/sources/` cleanly under `project_isolation.py` (`<slug>__short`).
       - Embeds YouTube Studio `Related Video` funnel instructions linking 9:16 Short -> 16:9 Long.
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

from channel_manager import load_channel_dna  # noqa: E402
from project_isolation import infer_channel_id_for_path, resolve_episode_root  # noqa: E402
from youtube_metadata import ANGLE_BRACKET_RE, RIVAL_PLATFORM_WORDS  # noqa: E402

VALID_SHORT_POSTS_POLICIES = frozenset({"always", "on_demand"})
VALID_COMPANION_SHORT_POLICIES = frozenset({"required", "optional_sleep_safe", "on_demand"})
VALID_SHORT_PLATFORMS = frozenset(
    {
        "youtube_community_text",
        "youtube_community_poll",
        "facebook_short",
        "threads",
        "x_post",
    }
)

YOUTUBE_POLL_OPTION_HARD_MAX = 65
YOUTUBE_POLL_MIN_OPTIONS = 2
YOUTUBE_POLL_MAX_OPTIONS = 4
THREADS_CHAR_HARD_MAX = 500
X_WEIGHTED_HARD_MAX = 280
URL_RE = re.compile(r"https?://\S+", flags=re.IGNORECASE)


def compute_x_weighted_length(text: str) -> int:
    """
    Compute X (Twitter) weighted character count:
      - Any http(s) URL counts as 23 weighted chars.
      - Codepoints in CJK / Fullwidth / Hangul / Emoji wide ranges (>= U+1100, excluding
        common General Punctuation U+2000..U+203F like em-dash/smart quotes) count as 2.
      - Standard ASCII, Latin, Polish, Vietnamese codepoints count as 1.
    """
    if not text:
        return 0
    urls = URL_RE.findall(text)
    stripped = URL_RE.sub("", text)
    weight = 23 * len(urls)
    for ch in stripped:
        cp = ord(ch)
        if 0x2000 <= cp <= 0x203F or cp in (0x2192, 0x2264, 0x2265):
            # Standard punctuation / arrows (—, ”, →, ≤, ≥) count as 1 on X
            weight += 1
        elif cp >= 0x1100:
            weight += 2
        else:
            weight += 1
    return weight


def get_companion_policy(dna: dict[str, Any] | None) -> dict[str, Any]:
    pp = (dna or {}).get("pipeline_profile") if isinstance((dna or {}).get("pipeline_profile"), dict) else {}
    ck = pp.get("companion_kit") if isinstance(pp.get("companion_kit"), dict) else {}
    market = str((dna or {}).get("target_market") or "vi").strip().lower()
    default_platforms = (
        ["youtube_community_text", "youtube_community_poll", "x_post"]
        if market == "ja"
        else (
            ["youtube_community_text", "youtube_community_poll", "facebook_short", "x_post"]
            if market in ("pl", "de")
            else ["youtube_community_text", "youtube_community_poll", "facebook_short", "threads"]
        )
    )
    return {
        "short_posts_policy": str(ck.get("short_posts_policy") or "always").strip(),
        "companion_short_policy": str(ck.get("companion_short_policy") or "on_demand").strip(),
        "short_platforms": list(ck.get("short_platforms") or default_platforms),
        "related_video_funnel": bool(ck.get("related_video_funnel", True)),
    }


def locate_episode_streams(episode_root: Path) -> dict[str, Any]:
    """Locate Long & Short plans, MP4s, thumbnails, article, and social_posts.md inside `episode_root`."""
    ep = episode_root.resolve()
    long_mp4 = (
        (ep / "long" / "final_long_16x9.mp4")
        if (ep / "long" / "final_long_16x9.mp4").is_file()
        else ((ep / "final_long_16x9.mp4") if (ep / "final_long_16x9.mp4").is_file() else None)
    )
    long_plan = (
        (ep / "long" / "script_plan.json")
        if (ep / "long" / "script_plan.json").is_file()
        else (
            (ep / "script_plan.json")
            if (ep / "script_plan.json").is_file() and not (ep / "final_short.mp4").is_file()
            else None
        )
    )
    long_thumb = (
        (ep / "long" / "thumbnail_16x9.jpg")
        if (ep / "long" / "thumbnail_16x9.jpg").is_file()
        else ((ep / "thumbnail_16x9.jpg") if (ep / "thumbnail_16x9.jpg").is_file() else None)
    )

    short_mp4 = (
        (ep / "short" / "final_short.mp4")
        if (ep / "short" / "final_short.mp4").is_file()
        else ((ep / "final_short.mp4") if (ep / "final_short.mp4").is_file() else None)
    )
    short_plan = (
        (ep / "short" / "script_plan.json")
        if (ep / "short" / "script_plan.json").is_file()
        else (
            (ep / "script_plan.json")
            if (ep / "script_plan.json").is_file() and (ep / "final_short.mp4").is_file()
            else None
        )
    )
    short_thumb = (
        (ep / "short" / "thumbnail_9x16.jpg")
        if (ep / "short" / "thumbnail_9x16.jpg").is_file()
        else ((ep / "thumbnail_9x16.jpg") if (ep / "thumbnail_9x16.jpg").is_file() else None)
    )
    short_post_pkg = (
        (ep / "short" / "post_package.md")
        if (ep / "short" / "post_package.md").is_file()
        else None
    )
    social_md = (ep / "social_posts.md") if (ep / "social_posts.md").is_file() else None
    article_md = (ep / "editorial_article.md") if (ep / "editorial_article.md").is_file() else None

    long_title = ""
    if long_plan and long_plan.is_file():
        try:
            lp_data = json.loads(long_plan.read_text(encoding="utf-8"))
            t_opts = [str(t).strip() for t in (lp_data.get("title_options") or []) if str(t).strip()]
            long_title = t_opts[0] if t_opts else str(lp_data.get("title") or "")
        except Exception:
            pass

    short_title = ""
    if short_plan and short_plan.is_file():
        try:
            sp_data = json.loads(short_plan.read_text(encoding="utf-8"))
            s_opts = [str(t).strip() for t in (sp_data.get("title_options") or []) if str(t).strip()]
            short_title = s_opts[0] if s_opts else str(sp_data.get("title") or "")
        except Exception:
            pass

    return {
        "episode_root": ep,
        "long_mp4": long_mp4,
        "long_plan": long_plan,
        "long_thumb": long_thumb,
        "long_title": long_title,
        "short_mp4": short_mp4,
        "short_plan": short_plan,
        "short_thumb": short_thumb,
        "short_post_pkg": short_post_pkg,
        "short_title": short_title,
        "social_md": social_md,
        "article_md": article_md,
    }


def audit_companion_posts(
    companion_posts: dict[str, Any],
    *,
    required_platforms: list[str] | None = None,
) -> dict[str, Any]:
    """
    Validate a `companion_posts` dictionary against YouTube Studio, Poll, X, and Threads hard limits.
    """
    errors: list[str] = []
    warnings: list[str] = []
    stats: dict[str, Any] = {}

    if not isinstance(companion_posts, dict) or not companion_posts:
        return {
            "passed": False,
            "errors": ["Thiếu khối `companion_posts` hoặc dữ liệu rỗng."],
            "warnings": [],
            "stats": {},
        }

    req = set(required_platforms or [])

    # 1. YouTube Community Text Post
    yt_text_raw = companion_posts.get("youtube_community_text")
    yt_text = (
        str(yt_text_raw.get("body") or "").strip()
        if isinstance(yt_text_raw, dict)
        else str(yt_text_raw or "").strip()
    )
    if "youtube_community_text" in req and not yt_text:
        errors.append("Thiếu `youtube_community_text` (Bài chữ Tab Cộng đồng YouTube).")
    if yt_text:
        stats["youtube_community_text_chars"] = len(yt_text)
        if ANGLE_BRACKET_RE.search(yt_text):
            errors.append("`youtube_community_text` chứa dấu ngoặc nhọn `<` hoặc `>` (bị YouTube chặn).")
        low_yt = yt_text.casefold()
        for rival in RIVAL_PLATFORM_WORDS:
            if re.search(rf"\b{re.escape(rival)}\b", low_yt):
                errors.append(f"`youtube_community_text` nhắc tên nền tảng đối thủ '{rival}'.")
        if len(yt_text) > 1200:
            warnings.append(f"`youtube_community_text` hơi dài ({len(yt_text)} ký tự; khuyến nghị 150–650 ký tự để đọc nhanh trên mobile).")

    # 2. YouTube Community Poll
    poll = companion_posts.get("youtube_community_poll")
    if "youtube_community_poll" in req and not isinstance(poll, dict):
        errors.append("Thiếu `youtube_community_poll` (Khảo sát bình chọn Tab Cộng đồng YouTube).")
    if isinstance(poll, dict):
        q = str(poll.get("question") or "").strip()
        opts = [str(o).strip() for o in (poll.get("options") or []) if str(o).strip()]
        note = str(poll.get("follow_up_comment") or poll.get("explanation") or "").strip()
        stats["poll_question_chars"] = len(q)
        stats["poll_options_count"] = len(opts)
        stats["poll_option_lengths"] = [len(o) for o in opts]
        if not q:
            errors.append("`youtube_community_poll.question` đang để trống.")
        elif ANGLE_BRACKET_RE.search(q):
            errors.append("`youtube_community_poll.question` chứa `<` hoặc `>` (bị YouTube chặn).")
        if not (YOUTUBE_POLL_MIN_OPTIONS <= len(opts) <= YOUTUBE_POLL_MAX_OPTIONS):
            errors.append(
                f"`youtube_community_poll.options` có {len(opts)} lựa chọn (chuẩn YouTube Text Poll cần {YOUTUBE_POLL_MIN_OPTIONS}–{YOUTUBE_POLL_MAX_OPTIONS} lựa chọn)."
            )
        for idx, opt in enumerate(opts, 1):
            if len(opt) > YOUTUBE_POLL_OPTION_HARD_MAX:
                errors.append(
                    f"`youtube_community_poll.options[{idx}]` dài {len(opt)}/{YOUTUBE_POLL_OPTION_HARD_MAX} ký tự ('{opt[:40]}...') — YouTube Studio chặn cứng lựa chọn Poll > 65 ký tự!"
                )
            if ANGLE_BRACKET_RE.search(opt):
                errors.append(f"`youtube_community_poll.options[{idx}]` chứa `<` hoặc `>`.")
        if note and ANGLE_BRACKET_RE.search(note):
            errors.append("`youtube_community_poll.follow_up_comment` chứa `<` hoặc `>`.")

    # 3. Facebook Short Post
    fb_raw = companion_posts.get("facebook_short")
    fb_text = str(fb_raw.get("body") or "").strip() if isinstance(fb_raw, dict) else str(fb_raw or "").strip()
    if "facebook_short" in req and not fb_text:
        errors.append("Thiếu `facebook_short` (Bài đăng ngắn Facebook).")
    if fb_text:
        stats["facebook_short_chars"] = len(fb_text)
        if ANGLE_BRACKET_RE.search(fb_text):
            warnings.append("`facebook_short` có ký tự `<` / `>` — nên đổi sang `→`, `≥`, `≤` cho đồng bộ.")
        if len(fb_text) > 1100:
            warnings.append(f"`facebook_short` dài {len(fb_text)} ký tự (bài đăng ngắn nên gọn 180–750 ký tự; bài luận dài đã có `editorial_article.md`).")

    # 4. Threads Post
    th_raw = companion_posts.get("threads")
    th_text = str(th_raw.get("body") or "").strip() if isinstance(th_raw, dict) else str(th_raw or "").strip()
    if "threads" in req and not th_text:
        errors.append("Thiếu `threads` (Bài đăng ngắn Threads <= 500 ký tự).")
    if th_text:
        stats["threads_chars"] = len(th_text)
        if len(th_text) > THREADS_CHAR_HARD_MAX:
            errors.append(
                f"`threads` vượt trần cứng {len(th_text)}/{THREADS_CHAR_HARD_MAX} ký tự của nền tảng Threads!"
            )

    # 5. X (Twitter) Post
    x_raw = companion_posts.get("x_post")
    x_text = str(x_raw.get("body") or "").strip() if isinstance(x_raw, dict) else str(x_raw or "").strip()
    if "x_post" in req and not x_text:
        errors.append("Thiếu `x_post` (Bài đăng ngắn X / Twitter).")
    if x_text:
        w_len = compute_x_weighted_length(x_text)
        stats["x_post_chars"] = len(x_text)
        stats["x_post_weighted_chars"] = w_len
        if w_len > X_WEIGHTED_HARD_MAX:
            errors.append(
                f"`x_post` vượt trần X/Twitter: {w_len}/{X_WEIGHTED_HARD_MAX} weighted chars (lưu ý chữ Nhật CJK tính hệ số 2 ký tự/chữ)."
            )

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def synthesize_default_companion_posts(
    plan: dict[str, Any],
    dna: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Fallback synthesizer when `plan['companion_posts']` is not explicitly authored yet:
    derives safe, non-angle-bracket short posts from `title_options`, `caption`, `pinned_comment`,
    and `hashtags` in the target language (`vi`, `ja`, `pl`).
    """
    lang = str(plan.get("language") or (dna or {}).get("language") or "vi").strip().lower()
    titles = [str(t).strip() for t in (plan.get("title_options") or []) if str(t).strip()]
    main_title = titles[0] if titles else str(plan.get("title") or "").strip()
    alt_title = titles[1] if len(titles) >= 2 else main_title
    caption = str(plan.get("caption") or "").strip()
    pinned = str(plan.get("pinned_comment") or "").strip()
    raw_tags = [str(h).strip() for h in (plan.get("hashtags") or []) if str(h).strip()]
    tags_str = " ".join(h if h.startswith("#") else f"#{h}" for h in raw_tags[:3])

    def _clean(s: str) -> str:
        return s.replace("<=", "≤").replace(">=", "≥").replace("->", "→").replace("<", "").replace(">", "").strip()

    main_title = _clean(main_title)
    alt_title = _clean(alt_title)
    caption = _clean(caption)
    pinned = _clean(pinned)

    if lang == "ja":
        yt_text = f"【新作公開】{main_title}\n\n{caption}\n\n{pinned or '皆さんはどう思いますか？ぜひコメント欄で教えてください。'}"
        poll = {
            "question": f"{main_title[:55]} — 一番の要因は何だと思いますか？",
            "options": [
                "経営・組織の構造的な判断ミス",
                "市場環境・技術変化のスピード",
                "資金繰り・コスト構造の歪み",
                "動画を見てから判断したい",
            ],
            "follow_up_comment": f"詳しいデータ検証は本編動画で解説しています → 「{main_title}」",
        }
        # Keep X post strictly <= 280 weighted (~135 JP chars)
        x_core = f"【{main_title[:36]}】\n{caption[:62]}"
        if compute_x_weighted_length(f"{x_core}\n{tags_str}") <= 270:
            x_body = f"{x_core}\n{tags_str}".strip()
        else:
            x_body = x_core[:125]
        return {
            "youtube_community_text": {"body": yt_text.strip()},
            "youtube_community_poll": poll,
            "x_post": {"body": x_body},
        }

    if lang == "pl":
        yt_text = f"Nowy odcinek na kanale: {main_title}\n\n{caption}\n\n{pinned or 'Dajcie znać w komentarzu, jak wygląda to u Was!'}"
        poll = {
            "question": f"{alt_title[:75]} — co Waszym zdaniem ma dziś największe znaczenie?",
            "options": [
                "Codzienne nawyki i ustawienia",
                "Ukryte opłaty i warunki umów",
                "Rosnące ceny i czynniki rynkowe",
                "Sprawdzę wyliczenia w odcinku",
            ],
            "follow_up_comment": f"Pełne wyliczenia krok po kroku znajdziecie w najnowszym filmie: „{main_title}”.",
        }
        fb_body = f"{main_title}\n\n{caption}\n\n{pinned}\n\n{tags_str}".strip()
        x_cand = f"{main_title}\n\n{caption}"
        if len(x_cand) + len(tags_str) + 2 > 265:
            budget = max(60, 260 - len(main_title) - len(tags_str) - 6)
            x_cand = f"{main_title}\n\n{caption[:budget].rstrip()}..."
        x_body = f"{x_cand}\n{tags_str}".strip()
        return {
            "youtube_community_text": {"body": yt_text.strip()},
            "youtube_community_poll": poll,
            "facebook_short": {"body": fb_body[:900]},
            "x_post": {"body": x_body},
        }

    if lang == "de":
        yt_text = f"Neue Folge auf dem Kanal: {main_title}\n\n{caption}\n\n{pinned or 'Welches Thema wünscht ihr euch als nächste ruhige Reise durch den Kosmos?'}"
        poll = {
            "question": f"{alt_title[:70]} — welches Weltraum-Thema interessiert euch am meisten?",
            "options": [
                "Schwarze Löcher & Ereignishorizont",
                "Neue Entdeckungen des Webb-Teleskops",
                "Ruhige Reise ans Ende des Kosmos",
                "Gedankenexperimente der Physik",
            ],
            "follow_up_comment": f"Die ausführliche Doku mit geprüften NASA- und ESA-Daten findet ihr im Video: „{main_title}“.",
        }
        fb_body = f"{main_title}\n\n{caption}\n\n{pinned}\n\n{tags_str}".strip()
        x_cand = f"{main_title}\n\n{caption}"
        if len(x_cand) + len(tags_str) + 2 > 265:
            budget = max(60, 260 - len(main_title) - len(tags_str) - 6)
            x_cand = f"{main_title}\n\n{caption[:budget].rstrip()}..."
        x_body = f"{x_cand}\n{tags_str}".strip()
        return {
            "youtube_community_text": {"body": yt_text.strip()},
            "youtube_community_poll": poll,
            "facebook_short": {"body": fb_body[:900]},
            "x_post": {"body": x_body},
        }

    # Default: Vietnamese (`vi`)
    yt_text = f"{main_title}\n\n{caption}\n\n{pinned or 'Góc nhìn của bạn về câu chuyện này thế nào? Cùng bàn luận bên dưới nhé.'}"
    poll = {
        "question": f"Theo bạn, nút thắt lớn nhất trong câu chuyện “{main_title[:50]}” nằm ở đâu?",
        "options": [
            "Cấu trúc chi phí và dòng tiền thực tế",
            "Khoảng cách giữa kỳ vọng và năng lực thật",
            "Áp lực cạnh tranh và thay đổi công nghệ",
            "Mình xem hết phân tích rồi mới chốt",
        ],
        "follow_up_comment": f"Mình đã mổ xẻ chi tiết từng con số trong video mới nhất: “{main_title}” — mời bạn ghé xem trên kênh.",
    }
    fb_body = f"{main_title}\n\n{caption}\n\n{pinned}\n\n{tags_str}".strip()
    th_cand = f"{main_title}\n\n{caption}"
    if len(th_cand) + len(tags_str) + 2 <= 485:
        th_body = f"{th_cand}\n\n{tags_str}".strip()
    else:
        th_body = f"{th_cand[:440].rstrip()}...\n{tags_str}".strip()[:495]
    return {
        "youtube_community_text": {"body": yt_text.strip()},
        "youtube_community_poll": poll,
        "facebook_short": {"body": fb_body[:950]},
        "threads": {"body": th_body},
    }


def render_related_video_funnel_guide(
    streams: dict[str, Any],
    dna: dict[str, Any] | None = None,
) -> str:
    """Build copy-ready instructions for linking Companion Short -> Long Video in YouTube Studio."""
    policy = get_companion_policy(dna)
    ep: Path = streams["episode_root"]
    long_mp4: Path | None = streams.get("long_mp4")
    short_mp4: Path | None = streams.get("short_mp4")
    long_title = streams.get("long_title") or ep.name
    short_title = streams.get("short_title") or f"{ep.name} (Short 9:16)"

    if policy["companion_short_policy"] == "optional_sleep_safe" and not short_mp4:
        return (
            "## Phễu Video Short Đi Kèm (`companion_short_policy = optional_sleep_safe`)\n"
            "- **Chính sách bảo vệ thuật toán kênh Nghe ngủ / Vũ trụ sâu:** Mặc định **không dựng/đăng Shorts cắt nhanh** trên cùng kênh để giữ nguyên tệp khán giả xem dài 15–30 phút (tránh kéo tụt CTR trang chủ).\n"
            "- Sử dụng **Bài đăng Tab Cộng đồng (Text + Poll)** bên trên để nuôi tương tác tự nhiên giữa các tập.\n"
        )

    short_status = f"`{short_mp4}` *(ĐÃ SẴN SÀNG)*" if short_mp4 else f"`{ep / 'short' / 'final_short.mp4'}` *(Chưa render)*"
    long_status = f"`{long_mp4}`" if long_mp4 else f"`{ep / 'final_long_16x9.mp4'}`"
    short_pkg = streams.get("short_post_pkg")
    pkg_line = f"\n- **Gói đăng riêng của bản Short (`post_package.md`):** `{short_pkg}`" if short_pkg else ""

    return f"""## Phễu Video Short `9:16` Đi Kèm & Cách Gắn `Related Video` Kéo View Sang Tập Dài
- **Video Dài gốc (`16:9`):** {long_status} — *{long_title}*
- **Video Short đi kèm (`9:16`):** {short_status} — *{short_title}*{pkg_line}
- **Thời điểm đăng khuyến nghị (khi cần đẩy phễu):** Đăng sau tập dài **6–24 giờ** (hoặc khi tập dài chững nhịp hiển thị đầu tiên) để bơm luồng khám phá mới mà không tranh thông báo với tập `16:9`.
- **3 bước gắn `Related Video` trong YouTube Studio (bắt buộc trên máy tính/trình duyệt):**
  1. Tải `final_short.mp4` lên ở chế độ **Không công khai (Unlisted)** hoặc **Lên lịch (Scheduled)**.
  2. Trong trang **Chi tiết video (Video details)** của Short → nhìn cột bên phải mục **`Video liên quan` (`Related video`)** → bấm chọn đúng tập dài **`{long_title}`** *(lưu ý: YouTube đã tắt link bấm được trong bình luận Shorts, chỉ nút `Related video` ngay trên thanh tiêu đề trình phát Shorts mới bấm chuyển thẳng sang tập `16:9` được)*.
  3. Bật phụ đề `.srt` rời nếu kênh Clean Frame (`vi`/`pl`), kiểm tra khung chọn ảnh bìa trên thanh trượt Shorts (hoặc `thumbnail_9x16.jpg`), rồi chuyển sang **Công khai (Public)** khi cần.
"""


def write_social_posts_package(
    plan: dict[str, Any],
    episode_root: Path,
    *,
    dna: dict[str, Any] | None = None,
    out_md: Path | None = None,
) -> dict[str, Any]:
    """
    Validate and write `<episode_root>/social_posts.md` containing ready-to-post short posts
    and companion Short funnel instructions.
    """
    ep = episode_root.resolve()
    cid = str(plan.get("channel_id") or (dna or {}).get("channel_id") or infer_channel_id_for_path(ep, plan) or "").strip()
    if dna is None and cid:
        dna = load_channel_dna(cid)
    policy = get_companion_policy(dna)
    raw_cp = plan.get("companion_posts")
    used_synthesized = False
    if isinstance(raw_cp, dict) and raw_cp:
        cp = raw_cp
    else:
        cp = synthesize_default_companion_posts(plan, dna=dna)
        used_synthesized = True

    audit = audit_companion_posts(cp, required_platforms=policy["short_platforms"])
    if not audit["passed"]:
        err_joined = "\n  - ".join(audit["errors"])
        raise ValueError(f"[companion_kit] Bộ bài đăng ngắn vi phạm quy chuẩn:\n  - {err_joined}")

    streams = locate_episode_streams(ep)
    target_md = (out_md or (ep / "social_posts.md")).resolve()
    ch_name = str((dna or {}).get("channel_name") or cid or "Studio").strip()
    lang = str(plan.get("language") or (dna or {}).get("language") or "vi").strip().lower()

    def _extract_body_and_vi(item: Any) -> tuple[str, str, str]:
        if isinstance(item, dict):
            body = str(item.get("body") or "").strip()
            vi_note = str(item.get("vi_translation") or item.get("vi_summary") or "").strip()
            img_note = str(item.get("attachment_hint") or "").strip()
            return body, vi_note, img_note
        return str(item or "").strip(), "", ""

    sections: list[str] = []

    # 1. YouTube Community Text
    if cp.get("youtube_community_text"):
        body, vi_note, img_hint = _extract_body_and_vi(cp["youtube_community_text"])
        thumb_ref = streams.get("long_thumb") or ""
        attach_line = (
            f"- **Ảnh đính kèm gợi ý (tăng gấp đôi diện tích hiển thị trên Mobile Feed):** `{img_hint or thumb_ref}`\n"
            if (img_hint or thumb_ref)
            else ""
        )
        vi_block = f"\n> **Nghĩa tiếng Việt (để kiểm soát nhanh):** {vi_note}\n" if (vi_note and lang != "vi") else ""
        sections.append(
            f"## 1. Bài Đăng Chữ Tab Cộng Đồng YouTube (`YouTube Community Post — Text + Image`)\n"
            f"- **Độ dài:** `{len(body)}` ký tự *(Gợi ý đăng trước hoặc sau tập dài 12–48h kèm ảnh vuông/16:9 và link tập dài khi đã có URL)*\n"
            f"{attach_line}"
            f"```text\n{body}\n```{vi_block}"
        )

    # 2. YouTube Community Poll
    poll = cp.get("youtube_community_poll")
    if isinstance(poll, dict):
        q = str(poll.get("question") or "").strip()
        opts = [str(o).strip() for o in (poll.get("options") or []) if str(o).strip()]
        follow = str(poll.get("follow_up_comment") or poll.get("explanation") or "").strip()
        vi_q = str(poll.get("vi_translation") or "").strip()
        opts_md = "\n".join(f"{idx}. `{opt}` *({len(opt)}/65 ký tự)*" for idx, opt in enumerate(opts, 1))
        follow_md = (
            f"\n- **Bình luận ghim dưới bài Poll (dán kèm link tập dài khi đã lên sóng):**\n```text\n{follow}\n```\n"
            if follow
            else ""
        )
        vi_poll_md = f"\n> **Nghĩa tiếng Việt câu hỏi & đáp án:** {vi_q}\n" if (vi_q and lang != "vi") else ""
        sections.append(
            f"## 2. Bài Khảo Sát Bình Chọn Tab Cộng Đồng (`YouTube Community Poll` — Đẩy Tương Tác Thuật Toán)\n"
            f"- **Câu hỏi khảo sát (Copy dán vào ô Question):**\n```text\n{q}\n```\n"
            f"- **Các lựa chọn bình chọn (Copy từng dòng — đã khóa chuẩn `≤ 65` ký tự của YouTube Studio):**\n{opts_md}\n"
            f"{follow_md}{vi_poll_md}"
        )

    # 3. Facebook Short Post
    if cp.get("facebook_short"):
        fb_body, fb_vi, _ = _extract_body_and_vi(cp["facebook_short"])
        fb_vi_md = f"\n> **Nghĩa tiếng Việt:** {fb_vi}\n" if (fb_vi and lang != "vi") else ""
        sections.append(
            f"## 3. Bài Đăng Ngắn Facebook (`Facebook Feed / Fanpage Short Post` — `{len(fb_body)}` ký tự)\n"
            f"- *(Mẹo thuật toán Facebook: Đăng chữ kèm ảnh `thumbnail_16x9.jpg`, còn link YouTube đặt ở **Bình luận đầu tiên** để không bị bóp reach bài chính)*\n"
            f"```text\n{fb_body}\n```{fb_vi_md}"
        )

    # 4. Threads Post
    if cp.get("threads"):
        th_body, th_vi, _ = _extract_body_and_vi(cp["threads"])
        th_vi_md = f"\n> **Nghĩa tiếng Việt:** {th_vi}\n" if (th_vi and lang != "vi") else ""
        sections.append(
            f"## 4. Bài Đăng Ngắn Threads (`≤ 500` ký tự — `{len(th_body)}/{THREADS_CHAR_HARD_MAX}` ký tự)\n"
            f"```text\n{th_body}\n```{th_vi_md}"
        )

    # 5. X (Twitter) Post
    if cp.get("x_post"):
        x_body, x_vi, _ = _extract_body_and_vi(cp["x_post"])
        w_len = compute_x_weighted_length(x_body)
        x_vi_md = f"\n> **Nghĩa tiếng Việt:** {x_vi}\n" if (x_vi and lang != "vi") else ""
        sections.append(
            f"## 5. Bài Đăng Ngắn X / Twitter (`{w_len}/{X_WEIGHTED_HARD_MAX}` weighted chars)\n"
            f"```text\n{x_body}\n```{x_vi_md}"
        )

    funnel_md = render_related_video_funnel_guide(streams, dna=dna)
    article_line = f"\n- **Bài luận dài độc lập (`editorial_article.md`):** `{streams['article_md']}`" if streams.get("article_md") else ""
    src_mode = "Tự động trích xuất an toàn từ kịch bản" if used_synthesized else "Biên tập chuyên biệt (`companion_posts`)"

    header = (
        f"# Gói Bài Đăng Ngắn & Phễu Short Đi Kèm (Đăng Khi Cần): {ep.name}\n\n"
        f"- **Kênh:** `{ch_name}` (`{cid}` | ngôn ngữ: `{lang}`)\n"
        f"- **Chế độ nội dung:** {src_mode}\n"
        f"- **Chính sách kênh:** Bài đăng ngắn = `{policy['short_posts_policy']}` | Video Short `9:16` đi kèm = `{policy['companion_short_policy']}`{article_line}\n\n"
        f"---\n\n"
    )
    full_md = header + "\n---\n\n".join(sections) + "\n\n---\n\n" + funnel_md
    target_md.write_text(full_md, encoding="utf-8")

    return {
        "passed": True,
        "social_posts_path": str(target_md),
        "used_synthesized": used_synthesized,
        "audit": audit,
        "policy": policy,
    }


def build_post_package_companion_links(
    plan: dict[str, Any],
    out_md: Path,
    dna: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """
    Returns `(header_bullet_lines, extra_markdown_section)` to inject into `post_package.md`
    so Long and Short packages cross-reference each other and `social_posts.md`.
    """
    ep_root = resolve_episode_root(out_md)
    streams = locate_episode_streams(ep_root)
    policy = get_companion_policy(dna)
    v_fmt = str(plan.get("video_format") or "short_9x16").strip().lower()

    bullets: list[str] = []
    social_p = ep_root / "social_posts.md"
    if social_p.is_file():
        bullets.append(f"\n- **Bộ bài đăng ngắn đi kèm (Community Post / Poll / MXH — đăng khi cần):** `{social_p.resolve()}`")

    extra_sec = ""
    if v_fmt == "long_16x9":
        if streams.get("short_mp4"):
            bullets.append(f"\n- **Video Short `9:16` đi kèm (đăng khi cần + gắn Related Video):** `{streams['short_mp4'].resolve()}`")
            if streams.get("short_post_pkg"):
                bullets.append(f"\n- **Gói đăng bản Short (`short/post_package.md`):** `{streams['short_post_pkg'].resolve()}`")
        elif policy["companion_short_policy"] == "optional_sleep_safe":
            bullets.append("\n- **Chính sách Short đi kèm:** `optional_sleep_safe` *(chỉ dùng Bài đăng ngắn Community/MXH để bảo vệ AVD kênh nghe ngủ)*")
    else:
        # Inside `short/post_package.md` -> point back to Long video & Related Video setup!
        if streams.get("long_mp4"):
            long_t = streams.get("long_title") or ep_root.name
            bullets.append(f"\n- **Tập Video Dài `16:9` gốc (chọn trong ô `Related video` của YouTube Studio):** `{streams['long_mp4'].resolve()}` (*{long_t}*)")
            if policy["related_video_funnel"]:
                extra_sec = (
                    "\n## 4c. Gắn `Related Video` (Video Liên Quan) Kéo Khán Giả Sang Tập Dài `16:9`\n"
                    f"- Mở **YouTube Studio trên trình duyệt máy tính** → vào chi tiết video Short này → mục **`Related video` (`Video liên quan`)** ở cột phải → chọn tập dài **`{long_t}`**.\n"
                    "- Không dán link URL trần vào phần bình luận Shorts (YouTube đã vô hiệu hóa click link trên bình luận Shorts).\n"
                )

    return "".join(bullets), extra_sec


def scaffold_companion_short_draft(
    long_plan_path: Path,
    *,
    out_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """
    Create `<episode_root>/short/script_draft.json` pre-populated with channel DNA, voice settings,
    shared `../sources/` inventory, and anti-spoiler `Related Video` teaser constraints.
    """
    lp = long_plan_path.resolve()
    long_plan = json.loads(lp.read_text(encoding="utf-8"))
    ep_root = resolve_episode_root(lp)
    cid = str(long_plan.get("channel_id") or infer_channel_id_for_path(lp, long_plan) or "").strip()
    dna = load_channel_dna(cid) if cid else {}

    short_dir = (out_dir or (ep_root / "short")).resolve()
    short_dir.mkdir(parents=True, exist_ok=True)
    draft_path = short_dir / "script_draft.json"
    if draft_path.exists() and not force:
        raise FileExistsError(f"Đã tồn tại {draft_path} (truyền --force nếu muốn ghi đè mẫu khởi tạo).")

    vo = dna.get("voice_and_style") or {}
    short_spec = ((dna.get("dual_video_streams") or {}).get("short_9x16")) or {}
    long_titles = [str(t).strip() for t in (long_plan.get("title_options") or []) if str(t).strip()]
    parent_title = long_titles[0] if long_titles else ep_root.name

    # Discover available shared sources under `<episode_root>/sources`
    src_root = ep_root / "sources"
    available_sources: list[str] = []
    if src_root.is_dir():
        for p in sorted(src_root.rglob("*")):
            if p.is_file() and p.suffix.lower() in {".mp4", ".png", ".jpg", ".jpeg", ".webp"} and "shot_grid" not in p.parts:
                try:
                    rel = Path("..") / p.relative_to(ep_root)
                    available_sources.append(rel.as_posix())
                except ValueError:
                    pass

    draft: dict[str, Any] = {
        "project_name": f"{long_plan.get('project_name') or ep_root.name}_short",
        "channel_id": cid,
        "pillar": long_plan.get("pillar", ""),
        "target_market": dna.get("target_market") or long_plan.get("target_market", "vi"),
        "language": dna.get("language") or long_plan.get("language", "vi"),
        "video_format": "short_9x16",
        "companion_of_episode": ep_root.name,
        "related_long_title": parent_title,
        "voice": vo.get("voice") or long_plan.get("voice", ""),
        "tts_speed": vo.get("speed", 1.0),
        "target_word_count_hint": short_spec.get("target_word_count", {"min": 110, "max": 220}),
        "available_episode_sources_hint": available_sources[:40],
        "teaser_design_rules": [
            "Chỉ bóc ĐÚNG 1 nghịch lý / 1 cái bẫy đắt giá nhất từ tập dài (35–58s), tuyệt đối KHÔNG tóm tắt lộ sạch toàn bộ 6–7 luận điểm của tập 16:9.",
            "Nén đủ 3 nhịp Hook trong 0–10s đầu: Click Confirmation (0–3s) -> Stakes/Con số (3–7s) -> Open Loop (7–10s).",
            "Kết thúc bằng vòng lặp mượt hoặc câu bỏ lửng dẫn sang các nút thắt còn lại trong tập đầy đủ (gắn qua nút Related Video trên YouTube Shorts).",
        ],
        "title_options": [],
        "thumbnail": {
            "kicker": "",
            "highlight_metric": "",
            "headline": "",
        },
        "caption": "",
        "video_description": "",
        "hashtags": (long_plan.get("hashtags") or [])[:5],
        "youtube_tags": (long_plan.get("youtube_tags") or [])[:8],
        "pinned_comment": "",
        "research_sources": long_plan.get("research_sources") or [],
        "source_credits": long_plan.get("source_credits") or [],
        "ai_disclosure": long_plan.get("ai_disclosure") or {"has_realistic_synthetic_media": False, "reason": ""},
        "scenes": [],
    }
    draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "draft_path": str(draft_path),
        "episode_root": str(ep_root),
        "available_sources_count": len(available_sources),
    }


def audit_episode_companion_kit(
    episode_root: Path,
    *,
    channel_id: str = "",
) -> dict[str, Any]:
    """Audit whether an episode has its expected Companion Kit (`social_posts.md` + optional/required Short)."""
    ep = resolve_episode_root(episode_root)
    cid = (channel_id or infer_channel_id_for_path(ep) or "").strip()
    dna = load_channel_dna(cid) if cid else {}
    policy = get_companion_policy(dna)
    streams = locate_episode_streams(ep)

    missing_required: list[str] = []
    recommendations: list[str] = []

    has_social = streams["social_md"] is not None
    has_short = streams["short_mp4"] is not None
    has_long = streams["long_mp4"] is not None

    if policy["short_posts_policy"] == "always" and has_long and not has_social:
        missing_required.append("Thiếu `social_posts.md` (bộ bài đăng ngắn Tab Cộng đồng / Poll / MXH đi kèm).")

    short_pol = policy["companion_short_policy"]
    if short_pol == "required" and has_long and not has_short:
        missing_required.append(
            f"Kênh `{cid}` đặt `companion_short_policy=required` nhưng tập `{ep.name}` chưa có `short/final_short.mp4` đi kèm."
        )
    elif short_pol == "optional_sleep_safe" and has_short:
        recommendations.append(
            f"Lưu ý: `{cid}` là kênh nghe ngủ/tĩnh lặng (`optional_sleep_safe`) — cân nhắc kỹ trước khi đăng Short lên cùng kênh chính."
        )

    return {
        "passed": len(missing_required) == 0,
        "channel_id": cid,
        "episode_slug": ep.name,
        "episode_root": str(ep),
        "policy": policy,
        "has_long_mp4": has_long,
        "has_short_mp4": has_short,
        "has_social_posts_md": has_social,
        "has_editorial_article_md": streams["article_md"] is not None,
        "missing_required": missing_required,
        "recommendations": recommendations,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Manage Companion Short Posts & Teaser Shorts for episodes.")
    sub = p.add_subparsers(dest="command", required=True)

    p_aud = sub.add_parser("audit", help="Audit an episode's Companion Kit against channel policy")
    p_aud.add_argument("--channel", default="")
    p_aud.add_argument("--episode-dir", required=True)
    p_aud.add_argument("--strict-exit", action="store_true")
    p_aud.add_argument("--json", action="store_true")

    p_wp = sub.add_parser("write-posts", help="Validate & write social_posts.md for an episode")
    p_wp.add_argument("--plan", required=True, help="Path to script_plan.json or script_draft.json")
    p_wp.add_argument("--out", default="", help="Optional custom output path (defaults to <episode_root>/social_posts.md)")

    p_sc = sub.add_parser("scaffold-short", help="Scaffold <episode_root>/short/script_draft.json sharing episode sources")
    p_sc.add_argument("--plan", required=True, help="Path to Long script_plan.json")
    p_sc.add_argument("--out-dir", default="")
    p_sc.add_argument("--force", action="store_true")

    return p


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "audit":
        rep = audit_episode_companion_kit(Path(args.episode_dir), channel_id=args.channel)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 1 if (args.strict_exit and not rep["passed"]) else 0

    if args.command == "write-posts":
        plan_p = Path(args.plan).resolve()
        plan = json.loads(plan_p.read_text(encoding="utf-8"))
        ep_root = resolve_episode_root(plan_p)
        out_p = Path(args.out).resolve() if args.out else None
        res = write_social_posts_package(plan, ep_root, out_md=out_p)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "scaffold-short":
        out_d = Path(args.out_dir).resolve() if args.out_dir else None
        res = scaffold_companion_short_draft(Path(args.plan), out_dir=out_d, force=args.force)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
