#!/usr/bin/env python3
"""
Multi-Language Viewer Comment Intelligence, Sentiment Analyzer & Safe Reply Hub (`comment_hub.py`)

Closes the audience feedback loop across all channels (`vi`, `ja`, `pl`, `en`, `id`) in `D:\\social-video-pipeline`:
1. Multi-Source Comment Ingestion:
   - Zero-API-key harvesting on any published YouTube video via `yt-dlp` (`sync_video_comments_ytdlp`).
   - Official YouTube Data API v3 `commentThreads.list` (`sync_video_comments_oauth`) when OAuth is connected.
   - Live ingestion from the Chrome Extension on `https://studio.youtube.com/channel/UC.../comments`.
2. Audience Psychology & Intent Classification (`classify_viewer_comment`):
   - Categorizes every comment into:
     * `topic_request`: What viewers want next (can be promoted in 1 click to `channel_manager` `ideas` DB!).
     * `question_debate`: Viewer questions / counter-arguments (highest priority to reply for algorithm boost).
     * `feedback_critique`: Audio/BGM/pacing/typo/fact corrections (critical to fix in next episodes).
     * `praise`: Positive appreciation & subscriber signals.
     * `spam_or_toxic`: Links/scams/bots (auto-deprioritized).
     * `general_thought`: Personal stories & experiences shared by viewers.
3. Operator-Friendly Vietnamese Translation (`translate_for_operator_vi`):
   - Automatically translates foreign (`ja`, `pl`, `en`) comments into Vietnamese (cached in SQLite)
     so a Vietnamese operator immediately understands what Japanese/Polish viewers think and want.
4. Persona-Matched Native Reply Templates & Hard Language Interlock (`post_comment_reply_oauth` / Studio Fill):
   - Generates natural, non-robotic reply drafts matching each channel's persona (`tôi` for `goc_nhin_vu`,
     polite `です・ます` for `hokai_keizai_jp`/`map_keizai_jp`, warm Polish for `rozsadny_portfel_pl`/`kosmos_nauka_pl`)
     paired with read-only Vietnamese meanings.
   - Blocks any reply containing Vietnamese leaks on foreign channels or angle brackets `< >` before posting!
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

import httpx

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from channel_manager import get_conn as get_channel_db_conn, load_channel_dna  # noqa: E402
from language_asset_guard import audit_text_language_purity  # noqa: E402

YT_COMMENT_THREADS_URL = "https://www.googleapis.com/youtube/v3/commentThreads"
YT_COMMENTS_URL = "https://www.googleapis.com/youtube/v3/comments"

ANGLE_RE = re.compile(r"[<>]")
SPAM_RE = re.compile(
    r"(?:https?://|www\.|telegram|whatsapp|crypto|usdt|forex|giveaway|sub4sub|18\+|casino)",
    flags=re.IGNORECASE,
)

# Multi-language intent signal patterns (VI / JA / PL / EN)
TOPIC_REQUEST_PATTERNS = re.compile(
    r"(?:"
    r"làm\s+về|phân\s+tích\s+thêm|tập\s+sau|mong\s+anh\s+làm|nói\s+về\s+chủ\s+đề|làm\s+thêm\s+về|"
    r"解説してほしい|取り上げて|動画にして|次は|についても知りたい|も見てみたい|お願いしたい|リクエスト|"
    r"zróbcie\s+odcinek|zrób\s+odcinek|poproszę\s+o|temat\s+na\s+kolejny|ciekawe\s+byłoby\s+o|czekam\s+na\s+odcinek\s+o|omówcie|"
    r"please\s+make\s+a\s+video|please\s+cover|next\s+episode\s+about|can\s+you\s+explain"
    r")",
    flags=re.IGNORECASE | re.UNICODE,
)

FEEDBACK_CRITIQUE_PATTERNS = re.compile(
    r"(?:"
    r"nhạc\s+nền|âm\s+thanh|hơi\s+to|hơi\s+nhỏ|nhanh\s+quá|chậm\s+quá|đọc\s+sai|chữ\s+nhỏ|sai\s+số\s+liệu|nhầm\s+chỗ|khó\s+nghe|"
    r"BGM|音量|声が|読み方|誤字|間違い|早口|字幕|テロップ|見づらい|聞き取りにくい|"
    r"muzyka\s+za\s+głośno|dźwięk|za\s+szybko|za\s+wolno|błąd\s+w|literówka|napisy|głos|źle\s+wymówione|"
    r"music\s+too\s+loud|audio\s+is|typo\s+at|wrong\s+number|too\s+fast"
    r")",
    flags=re.IGNORECASE | re.UNICODE,
)

PRAISE_PATTERNS = re.compile(
    r"(?:"
    r"hay\s+quá|rất\s+hay|dễ\s+hiểu|sâu\s+sắc|cảm\s+ơn|đăng\s+ký\s+kênh|đồ\s+họa\s+đẹp|phân\s+tích\s+chuẩn|tuyệt\s+vời|"
    r"わかりやすい|分かりやすい|勉強になり|素晴らしい|チャンネル登録|良質|神回|聞きやすい|さすが|ありがとう|"
    r"świetny\s+materiał|super\s+wyjaśnione|bardzo\s+ciekawe|dzięki\s+za|zasubskryb|uwielbiam|idealne\s+do\s+snu|konkretnie|brawo|"
    r"great\s+video|well\s+explained|subscribed|amazing\s+breakdown|thank\s+you"
    r")",
    flags=re.IGNORECASE | re.UNICODE,
)

QUESTION_WORDS_PATTERNS = re.compile(
    r"(?:[?？]|\b(?:tại\s+sao|vì\s+sao|như\s+thế\s+nào|liệu\s+có|dlaczego|jak\s+to|czy\s+to|skąd|why\s+did|how\s+does)\b|なぜ|どうして|でしょうか|ですか)",
    flags=re.IGNORECASE | re.UNICODE,
)


# ---------------------------------------------------------------------------
# SQLite Schema for Viewer Comments & Translation Cache
# ---------------------------------------------------------------------------


def ensure_comment_schema(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS viewer_comments (
            comment_id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            episode_key TEXT DEFAULT '',
            youtube_video_id TEXT NOT NULL,
            author TEXT DEFAULT '',
            text_original TEXT NOT NULL,
            text_vi_translated TEXT DEFAULT '',
            likes INTEGER NOT NULL DEFAULT 0,
            reply_count INTEGER NOT NULL DEFAULT 0,
            published_time_text TEXT DEFAULT '',
            intent_category TEXT NOT NULL DEFAULT 'general_thought',
            sentiment TEXT NOT NULL DEFAULT 'neutral',
            priority_score REAL NOT NULL DEFAULT 0.0,
            reply_status TEXT NOT NULL DEFAULT 'unread',
            our_reply_text TEXT DEFAULT '',
            replied_at TEXT DEFAULT '',
            promoted_idea_id INTEGER,
            source_mode TEXT DEFAULT 'ytdlp',
            updated_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS translation_cache (
            text_hash TEXT PRIMARY KEY,
            source_lang TEXT DEFAULT '',
            translated_vi TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    con.commit()


# ---------------------------------------------------------------------------
# Lightweight Cached Translation to Vietnamese (For Operator Comprehension Only)
# ---------------------------------------------------------------------------


def translate_text_Between_langs(
    text: str,
    *,
    source_lang: str = "auto",
    target_lang: str = "vi",
    con: sqlite3.Connection | None = None,
) -> str:
    """
    Translate foreign viewer comments (`ja`/`pl`/`en`) -> `vi` (or draft Vietnamese idea -> target lang)
    with SQLite caching so identical strings never hit the network twice.
    Gracefully returns `""` offline without raising.
    """
    clean = (text or "").strip()
    if not clean:
        return ""
    if source_lang == target_lang:
        return clean

    cache_key = hashlib.sha256(f"{source_lang}->{target_lang}:{clean}".encode("utf-8")).hexdigest()[:32]
    if con is not None:
        ensure_comment_schema(con)
        row = con.execute(
            "SELECT translated_vi FROM translation_cache WHERE text_hash = ?",
            (cache_key,),
        ).fetchone()
        if row and row["translated_vi"]:
            return str(row["translated_vi"])

    try:
        with httpx.Client(timeout=6.0) as http:
            resp = http.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": source_lang or "auto",
                    "tl": target_lang,
                    "dt": "t",
                    "q": clean[:1200],
                },
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and data and isinstance(data[0], list):
                    translated = "".join(str(seg[0]) for seg in data[0] if isinstance(seg, list) and seg and seg[0]).strip()
                    if translated and con is not None:
                        now_iso = dt.datetime.now().isoformat(timespec="seconds")
                        con.execute(
                            """
                            INSERT INTO translation_cache (text_hash, source_lang, translated_vi, updated_at)
                            VALUES (?, ?, ?, ?)
                            ON CONFLICT(text_hash) DO UPDATE SET
                                translated_vi = excluded.translated_vi,
                                updated_at = excluded.updated_at
                            """,
                            (cache_key, source_lang, translated, now_iso),
                        )
                        con.commit()
                    return translated
    except Exception:
        return ""
    return ""


# ---------------------------------------------------------------------------
# Intent, Sentiment & Priority Scoring Engine
# ---------------------------------------------------------------------------


def classify_viewer_comment(text: str, likes: int = 0, reply_count: int = 0, translated_vi: str = "") -> dict[str, Any]:
    """
    Classify a viewer comment using BOTH original text and its Vietnamese translation
    so foreign phrasing nuances are caught reliably.
    """
    combined = f"{text or ''} \n {translated_vi or ''}".strip()
    if not combined or SPAM_RE.search(text or ""):
        return {
            "intent_category": "spam_or_toxic",
            "sentiment": "negative",
            "priority_score": 0.0,
            "needs_reply": False,
        }

    is_req = bool(TOPIC_REQUEST_PATTERNS.search(combined))
    is_crit = bool(FEEDBACK_CRITIQUE_PATTERNS.search(combined))
    is_praise = bool(PRAISE_PATTERNS.search(combined))
    is_question = bool(QUESTION_WORDS_PATTERNS.search(combined))

    if is_req:
        intent = "topic_request"
    elif is_crit:
        intent = "feedback_critique"
    elif is_question:
        intent = "question_debate"
    elif is_praise:
        intent = "praise"
    else:
        intent = "general_thought"

    if is_crit and not is_praise:
        sentiment = "constructive_critique"
    elif is_praise:
        sentiment = "positive"
    else:
        sentiment = "neutral"

    # Priority score for replying: Questions & Topic Requests & Constructive Feedback get highest priority!
    base_weight = {
        "topic_request": 45.0,
        "question_debate": 40.0,
        "feedback_critique": 38.0,
        "praise": 20.0,
        "general_thought": 15.0,
        "spam_or_toxic": 0.0,
    }[intent]
    like_bonus = min(35.0, float(max(0, likes)) * 2.5)
    length_bonus = 10.0 if len(text or "") >= 45 else 0.0
    unanswered_bonus = 12.0 if reply_count == 0 else 0.0
    priority = round(base_weight + like_bonus + length_bonus + unanswered_bonus, 1)

    return {
        "intent_category": intent,
        "sentiment": sentiment,
        "priority_score": priority,
        "needs_reply": intent in ("topic_request", "question_debate", "feedback_critique") or likes >= 5,
    }


# ---------------------------------------------------------------------------
# Persona-Matched Safe Reply Suggestions (Native Script + Read-Only VI Meaning)
# ---------------------------------------------------------------------------


def build_reply_suggestions(
    *,
    channel_id: str,
    language: str,
    intent_category: str,
    author: str = "",
) -> list[dict[str, str]]:
    """
    Return 3 curated, native-fluent reply templates tailored to the channel's exact persona
    and the comment's `intent_category`, each paired with a Vietnamese explanation so an
    operator who doesn't speak Japanese/Polish knows 100% what they are replying!
    """
    lang = (language or "vi").strip().lower()
    is_sleep = channel_id in ("kosmos_nauka_pl", "kosmos_wissen_de")

    if lang == "ja":
        if intent_category == "topic_request":
            return [
                {
                    "label": "Nhận chủ đề gợi ý (Lịch sự chuẩn Nhật)",
                    "reply_text": "ご視聴と貴重なテーマのリクエストをありがとうございます！非常に興味深い構造ですので、今後の企画候補としてしっかりリサーチさせていただきます。",
                    "vi_meaning": "Cảm ơn bạn đã xem và gợi ý chủ đề quý giá! Đây là cấu trúc rất đáng chú ý, kênh sẽ đưa vào danh sách nghiên cứu cho các tập tới.",
                },
                {
                    "label": "Cảm ơn & hỏi thêm góc nhìn",
                    "reply_text": "素晴らしい着眼点ですね、コメントありがとうございます！特にどの部分に一番関心をお持ちでしょうか？今後の解説の参考にさせていただきます。",
                    "vi_meaning": "Góc nhìn rất sắc bén, cảm ơn bình luận của bạn! Bạn quan tâm nhất khía cạnh nào của vấn đề này để kênh tham khảo cho bài phân tích tới?",
                },
            ]
        if intent_category == "feedback_critique":
            return [
                {
                    "label": "Tiếp thu góp ý kỹ thuật/nội dung cầu thị",
                    "reply_text": "丁寧なご指摘ありがとうございます。いただいたご意見を真摯に受け止め、次回の動画制作・編集の改善に活かしてまいります。今後ともよろしくお願いいたします。",
                    "vi_meaning": "Cảm ơn bạn đã góp ý rất chi tiết. Kênh xin ghi nhận nghiêm túc để cải thiện chất lượng dựng ở ngay tập tiếp theo!",
                },
            ]
        if intent_category == "question_debate":
            return [
                {
                    "label": "Trân trọng phản biện & mở rộng thảo luận",
                    "reply_text": "鋭い視点のコメントをありがとうございます！まさにそこが議論の分かれる重要なポイントですね。他の視聴者の皆さんはどう思われますか？",
                    "vi_meaning": "Cảm ơn bình luận rất sắc sảo của bạn! Đúng là điểm mấu chốt gây nhiều tranh luận nhất — các khán giả khác nghĩ sao về ý này?",
                },
            ]
        return [
            {
                "label": "Cảm ơn xem video & hẹn tập sau",
                "reply_text": "ご視聴と温かいコメントをありがとうございます！大変励みになります。次回もデータから構造を深掘りしていきますので、ぜひ楽しみにしていてください。",
                "vi_meaning": "Cảm ơn bạn đã theo dõi và để lại bình luận ấm áp! Đây là động lực rất lớn, hẹn gặp bạn ở tập phân tích dữ liệu tiếp theo.",
            },
        ]

    if lang == "pl":
        if is_sleep:
            return [
                {
                    "label": "Cảm ơn dịu nhẹ (Chuẩn kênh Nghe ngủ Vũ trụ)",
                    "reply_text": "Dziękujemy za obecność i spokojnego wieczoru wśród gwiazd. Jeśli masz ulubiony zakątek Wszechświata na kolejny odcinek, daj znać w komentarzu.",
                    "vi_meaning": "Cảm ơn bạn đã đồng hành và chúc bạn một buổi tối bình yên giữa những vì sao. Nếu muốn khám phá vùng vũ trụ nào ở tập tới, hãy nhắn kênh nhé.",
                },
                {
                    "label": "Ghi nhận chủ đề thiên văn mới",
                    "reply_text": "Dziękujemy za świetną propozycję tematu! Zapisujemy ją na listę kolejnych nocnych podróży po kosmosie.",
                    "vi_meaning": "Cảm ơn bạn vì gợi ý chủ đề tuyệt vời! Kênh đã lưu vào danh sách cho các chuyến du hành đêm tiếp theo.",
                },
            ]
        if intent_category == "topic_request":
            return [
                {
                    "label": "Nhận chủ đề mới (Ba Lan tự nhiên)",
                    "reply_text": "Dziękujemy za świetną propozycję tematu! Zapisujemy na listę kolejnych odcinków i dokładnie przeanalizujemy dane.",
                    "vi_meaning": "Cảm ơn bạn đã đề xuất chủ đề rất hay! Kênh xin lưu vào danh sách tập tới để phân tích kỹ số liệu.",
                },
            ]
        if intent_category == "feedback_critique":
            return [
                {
                    "label": "Cảm ơn góp ý cầu thị",
                    "reply_text": "Dziękujemy za uważne obejrzenie i cenną uwagę! Zdecydowanie weźmiemy to pod uwagę przy przygotowywaniu kolejnych materiałów.",
                    "vi_meaning": "Cảm ơn bạn đã xem kỹ và góp ý quý báu! Kênh chắc chắn sẽ khắc phục/lưu ý điểm này ở các video tiếp theo.",
                },
            ]
        if intent_category == "question_debate":
            return [
                {
                    "label": "Khuyến khích thảo luận thêm",
                    "reply_text": "Bardzo trafne pytanie i ciekawa perspektywa — dziękujemy za komentarz! Jak wygląda to z doświadczenia pozostałych widzów?",
                    "vi_meaning": "Câu hỏi rất trúng đích và góc nhìn thú vị — cảm ơn bạn! Trải nghiệm của các khán giả khác về chuyện này thế nào?",
                },
            ]
        return [
            {
                "label": "Cảm ơn khán giả & tương tác",
                "reply_text": "Wielkie dzięki za obejrzenie i komentarz! Takie głosy bardzo motywują do dalszej pracy nad kolejnymi analizami.",
                "vi_meaning": "Cảm ơn bạn rất nhiều vì đã xem và bình luận! Những chia sẻ thế này tiếp thêm rất nhiều động lực để kênh làm tiếp các bài phân tích tới.",
            },
        ]

    if lang == "de":
        if is_sleep:
            return [
                {
                    "label": "Cảm ơn dịu nhẹ (Chuẩn kênh Nghe ngủ Vũ trụ Đức)",
                    "reply_text": "Vielen Dank fürs Zuschauen und einen ruhigen Abend unter den Sternen. Welche Ecke des Universums sollen wir als Nächstes erkunden?",
                    "vi_meaning": "Cảm ơn bạn đã đồng hành và chúc bạn một buổi tối bình yên dưới bầu trời sao. Bạn muốn khám phá góc vũ trụ nào ở tập tiếp theo?",
                },
                {
                    "label": "Ghi nhận chủ đề thiên văn mới",
                    "reply_text": "Vielen Dank für diesen spannenden Themenvorschlag! Wir nehmen ihn direkt auf unsere Liste für die nächsten nächtlichen Reisen ins All.",
                    "vi_meaning": "Cảm ơn bạn đã gợi ý chủ đề rất thú vị! Kênh xin lưu ngay vào danh sách các chuyến du hành đêm tiếp theo.",
                },
            ]
        if intent_category == "topic_request":
            return [
                {
                    "label": "Nhận chủ đề mới (Tiếng Đức tự nhiên)",
                    "reply_text": "Vielen Dank für diesen starken Themenvorschlag! Wir setzen ihn auf unsere Rechercheliste für eine der nächsten Folgen.",
                    "vi_meaning": "Cảm ơn bạn đã đề xuất chủ đề rất hay! Kênh sẽ đưa vào danh sách nghiên cứu cho các tập sắp tới.",
                },
            ]
        if intent_category == "feedback_critique":
            return [
                {
                    "label": "Cảm ơn góp ý cầu thị",
                    "reply_text": "Vielen Dank für das genaue Hinsehen und den wertvollen Hinweis! Wir nehmen das Feedback direkt für die nächsten Folgen mit.",
                    "vi_meaning": "Cảm ơn bạn đã xem kỹ và góp ý quý báu! Kênh xin tiếp thu để cải thiện ngay ở các tập tới.",
                },
            ]
        if intent_category == "question_debate":
            return [
                {
                    "label": "Khuyến khích thảo luận thêm",
                    "reply_text": "Eine sehr spannende Frage — danke für den Kommentar! Wie schätzen die anderen Zuschauer diesen Punkt ein?",
                    "vi_meaning": "Một câu hỏi rất thú vị — cảm ơn bình luận của bạn! Các khán giả khác đánh giá điểm này như thế nào?",
                },
            ]
        return [
            {
                "label": "Cảm ơn khán giả & tương tác",
                "reply_text": "Herzlichen Dank fürs Zuschauen und deinen Kommentar! Das motiviert uns sehr für die nächsten Analysen.",
                "vi_meaning": "Cảm ơn bạn rất nhiều vì đã xem và bình luận! Điều đó tiếp thêm động lực rất lớn cho các tập phân tích tiếp theo.",
            },
        ]

    # Default Vietnamese (`vi` — e.g. `goc_nhin_vu` xưng "tôi")
    if intent_category == "topic_request":
        return [
            {
                "label": "Ghi nhận chủ đề tập mới (Giọng Vũ)",
                "reply_text": "Cảm ơn bạn đã gợi ý chủ đề rất sát thực tế. Tôi đã ghi lại bài toán này để thu thập đủ số liệu đối chứng cho một tập sắp tới!",
                "vi_meaning": "Trực tiếp xác nhận lưu vào danh sách đề tài.",
            }
        ]
    if intent_category == "feedback_critique":
        return [
            {
                "label": "Cầu thị tiếp thu góp ý",
                "reply_text": "Cảm ơn bạn đã xem kỹ và góp ý thẳng thắn. Tôi xin ghi nhận điểm này để chỉnh lại ngay ở các tập tiếp theo cho chỉn chu hơn.",
                "vi_meaning": "Phản hồi điềm tĩnh, cầu thị.",
            }
        ]
    if intent_category == "question_debate":
        return [
            {
                "label": "Mở rộng góc nhìn tranh luận",
                "reply_text": "Góc nhìn bạn nêu rất đáng suy ngẫm. Theo bạn, trong 1–2 năm tới yếu tố nào sẽ là biến số quyết định nhất ở bài toán này?",
                "vi_meaning": "Đặt câu hỏi ngược lại để kéo dài chuỗi bình luận (tăng mạnh điểm tương tác thuật toán).",
            }
        ]
    return [
        {
            "label": "Cảm ơn điềm tĩnh",
            "reply_text": "Cảm ơn bạn đã dành thời gian nghe hết bài phân tích và chia sẻ góc nhìn cùng kênh!",
            "vi_meaning": "Lời cảm ơn ngắn gọn, lịch sự.",
        }
    ]


# ---------------------------------------------------------------------------
# Ingestion: `yt-dlp` (Zero API Key), Official API v3, & Chrome Extension Push
# ---------------------------------------------------------------------------


def upsert_viewer_comments(
    con: sqlite3.Connection,
    *,
    channel_id: str,
    channel_lang: str,
    youtube_video_id: str,
    episode_key: str = "",
    raw_items: list[dict[str, Any]],
    source_mode: str = "ytdlp",
    auto_translate_vi: bool = True,
) -> int:
    ensure_comment_schema(con)
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    saved_count = 0

    for item in raw_items:
        txt = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
        if not txt:
            continue
        cid_raw = str(item.get("comment_id") or item.get("id") or "").strip()
        if not cid_raw:
            cid_raw = "c_" + hashlib.sha256(f"{youtube_video_id}:{item.get('author','')}:{txt}".encode("utf-8")).hexdigest()[:18]

        author = str(item.get("author") or "").strip()
        likes = int(item.get("likes") or item.get("like_count") or 0)
        reply_cnt = int(item.get("reply_count") or 0)
        pub_text = str(item.get("published_time_text") or item.get("time_text") or "").strip()

        existing = con.execute(
            "SELECT text_vi_translated, reply_status, our_reply_text, replied_at, promoted_idea_id FROM viewer_comments WHERE comment_id = ?",
            (cid_raw,),
        ).fetchone()

        vi_trans = str(existing["text_vi_translated"]) if existing and existing["text_vi_translated"] else ""
        if not vi_trans and channel_lang != "vi" and auto_translate_vi and len(txt) >= 3:
            vi_trans = translate_text_Between_langs(txt, source_lang=channel_lang, target_lang="vi", con=con)

        cls = classify_viewer_comment(txt, likes=likes, reply_count=reply_cnt, translated_vi=vi_trans)

        prev_reply_status = str(existing["reply_status"]) if existing else ""
        if prev_reply_status in ("replied", "ignored"):
            reply_status = prev_reply_status
        elif item.get("has_creator_reply"):
            reply_status = "replied"
        elif cls["intent_category"] == "spam_or_toxic":
            reply_status = "ignored"
        elif cls["needs_reply"]:
            reply_status = "needs_reply"
        else:
            reply_status = "unread"

        con.execute(
            """
            INSERT INTO viewer_comments (
                comment_id, channel_id, episode_key, youtube_video_id,
                author, text_original, text_vi_translated, likes, reply_count,
                published_time_text, intent_category, sentiment, priority_score,
                reply_status, our_reply_text, replied_at, promoted_idea_id,
                source_mode, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(comment_id) DO UPDATE SET
                likes = excluded.likes,
                reply_count = MAX(viewer_comments.reply_count, excluded.reply_count),
                text_vi_translated = CASE WHEN excluded.text_vi_translated != '' THEN excluded.text_vi_translated ELSE viewer_comments.text_vi_translated END,
                intent_category = excluded.intent_category,
                sentiment = excluded.sentiment,
                priority_score = excluded.priority_score,
                reply_status = CASE WHEN viewer_comments.reply_status IN ('replied', 'ignored') THEN viewer_comments.reply_status ELSE excluded.reply_status END,
                updated_at = excluded.updated_at
            """,
            (
                cid_raw,
                channel_id,
                episode_key,
                youtube_video_id,
                author,
                txt[:1500],
                vi_trans[:1500],
                likes,
                reply_cnt,
                pub_text,
                cls["intent_category"],
                cls["sentiment"],
                cls["priority_score"],
                reply_status,
                str(existing["our_reply_text"]) if existing else "",
                str(existing["replied_at"]) if existing else "",
                existing["promoted_idea_id"] if existing else None,
                source_mode,
                now_iso,
            ),
        )
        saved_count += 1

    con.commit()
    return saved_count


def sync_video_comments_ytdlp(
    con: sqlite3.Connection,
    *,
    channel_id: str,
    channel_lang: str,
    youtube_video_id: str,
    episode_key: str = "",
    max_comments: int = 40,
) -> dict[str, Any]:
    """Pull viewer comments on a public/unlisted YouTube video with ZERO OAuth/API key via yt-dlp."""
    import yt_dlp

    video_url = f"https://www.youtube.com/watch?v={youtube_video_id}"
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "getcomments": True,
        "extractor_args": {
            "youtube": {
                "max_comments": [str(max_comments * 2), str(max_comments), str(max_comments * 2), "20"],
                "comment_sort": ["new"],
            }
        },
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(video_url, download=False) or {}
        raw_comments = info.get("comments") or []

    replied_roots: set[str] = set()
    for rc in raw_comments:
        parent_id = str(rc.get("parent") or "")
        if parent_id and parent_id != "root" and rc.get("author_is_uploader"):
            replied_roots.add(parent_id)

    normalized: list[dict[str, Any]] = []
    for rc in raw_comments:
        if rc.get("parent") and rc.get("parent") != "root":
            continue
        if rc.get("author_is_uploader"):
            continue
        cid_str = str(rc.get("id") or "")
        normalized.append(
            {
                "comment_id": cid_str,
                "author": str(rc.get("author") or ""),
                "text": str(rc.get("text") or ""),
                "likes": int(rc.get("like_count") or 0),
                "published_time_text": str(rc.get("_time_text") or rc.get("time_text") or ""),
                "has_creator_reply": cid_str in replied_roots,
            }
        )
        if len(normalized) >= max_comments:
            break

    saved = upsert_viewer_comments(
        con,
        channel_id=channel_id,
        channel_lang=channel_lang,
        youtube_video_id=youtube_video_id,
        episode_key=episode_key,
        raw_items=normalized,
        source_mode="ytdlp",
    )
    return {"ok": True, "fetched": len(normalized), "saved": saved, "video_id": youtube_video_id}


def sync_video_comments_oauth(
    con: sqlite3.Connection,
    *,
    access_token: str,
    channel_id: str,
    channel_lang: str,
    youtube_video_id: str,
    yt_channel_uc_id: str = "",
    episode_key: str = "",
    max_comments: int = 50,
) -> dict[str, Any]:
    """Pull comment threads via Official YouTube Data API v3 (`commentThreads.list`)."""
    with httpx.Client(timeout=25.0) as http:
        resp = http.get(
            YT_COMMENT_THREADS_URL,
            params={
                "part": "snippet,replies",
                "videoId": youtube_video_id,
                "maxResults": min(100, max_comments),
                "order": "time",
                "textFormat": "plainText",
            },
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Lỗi gọi commentThreads.list (HTTP {resp.status_code}): {resp.text[:350]}")
        items = resp.json().get("items") or []

    normalized: list[dict[str, Any]] = []
    for it in items:
        top = ((it.get("snippet") or {}).get("topLevelComment") or {})
        snip = top.get("snippet") or {}
        top_author_ch = (((snip.get("authorChannelId") or {}).get("value")) or "")
        if yt_channel_uc_id and top_author_ch == yt_channel_uc_id:
            continue
        replies_list = ((it.get("replies") or {}).get("comments") or [])
        creator_replied = False
        if yt_channel_uc_id:
            for rep in replies_list:
                rep_author_ch = (((rep.get("snippet") or {}).get("authorChannelId") or {}).get("value") or "")
                if rep_author_ch == yt_channel_uc_id:
                    creator_replied = True
                    break

        normalized.append(
            {
                "comment_id": str(top.get("id") or it.get("id") or ""),
                "author": str(snip.get("authorDisplayName") or ""),
                "text": str(snip.get("textDisplay") or ""),
                "likes": int(snip.get("likeCount") or 0),
                "reply_count": int((it.get("snippet") or {}).get("totalReplyCount") or 0),
                "published_time_text": str(snip.get("publishedAt") or "")[:10],
                "has_creator_reply": creator_replied,
            }
        )

    saved = upsert_viewer_comments(
        con,
        channel_id=channel_id,
        channel_lang=channel_lang,
        youtube_video_id=youtube_video_id,
        episode_key=episode_key,
        raw_items=normalized,
        source_mode="oauth_api",
    )
    return {"ok": True, "fetched": len(normalized), "saved": saved, "video_id": youtube_video_id}


# ---------------------------------------------------------------------------
# Safe Reply Execution (Hard-Guarded Against Wrong Language / Vietnamese Leaks!)
# ---------------------------------------------------------------------------


def validate_outgoing_reply_safety(reply_text: str, channel_lang: str) -> list[str]:
    clean = (reply_text or "").strip()
    errs: list[str] = []
    if not clean:
        errs.append("Nội dung câu trả lời đang để trống.")
        return errs
    if ANGLE_RE.search(clean):
        errs.append("⛔ Câu trả lời chứa ký tự `<` hoặc `>` bị YouTube cấm!")
    if len(clean) > 1500:
        errs.append(f"Câu trả lời quá dài ({len(clean)} ký tự).")
    errs.extend(audit_text_language_purity("reply_text", clean, channel_lang, require_primary_script=True))
    return errs


def post_comment_reply_oauth(
    con: sqlite3.Connection,
    *,
    access_token: str,
    comment_id: str,
    reply_text: str,
    channel_lang: str,
) -> dict[str, Any]:
    """Post an official reply via `POST /youtube/v3/comments?part=snippet` after language safety checks."""
    ensure_comment_schema(con)
    row = con.execute("SELECT * FROM viewer_comments WHERE comment_id = ?", (comment_id,)).fetchone()
    if not row:
        raise ValueError(f"Không tìm thấy comment_id `{comment_id}` trong cơ sở dữ liệu.")
    if row["reply_status"] == "replied" and row["our_reply_text"]:
        raise RuntimeError(f"⛔ CHẶN TRẢ LỜI TRÙNG: Bình luận `{comment_id}` đã được trả lời trước đó!")

    safety_errs = validate_outgoing_reply_safety(reply_text, channel_lang)
    if safety_errs:
        raise ValueError("⛔ CHẶN GỬI TRẢ LỜI SAI NGÔN NGỮ:\n  - " + "\n  - ".join(safety_errs))

    with httpx.Client(timeout=25.0) as http:
        resp = http.post(
            YT_COMMENTS_URL,
            params={"part": "snippet"},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            content=json.dumps(
                {"snippet": {"parentId": comment_id, "textOriginal": reply_text.strip()}},
                ensure_ascii=False,
            ).encode("utf-8"),
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"Gửi phản hồi qua YouTube API thất bại (HTTP {resp.status_code}): {resp.text[:350]}")

    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    con.execute(
        """
        UPDATE viewer_comments
        SET reply_status = 'replied',
            our_reply_text = ?,
            replied_at = ?,
            updated_at = ?
        WHERE comment_id = ?
        """,
        (reply_text.strip(), now_iso, now_iso, comment_id),
    )
    con.commit()
    return {"ok": True, "comment_id": comment_id, "reply_text": reply_text.strip(), "replied_at": now_iso}


# ---------------------------------------------------------------------------
# Audience Insights Aggregator & 1-Click Promote Comment -> Channel Idea DB
# ---------------------------------------------------------------------------


def query_viewer_comments(
    con: sqlite3.Connection,
    *,
    channel_id: str = "",
    youtube_video_id: str = "",
    intent_filter: str = "",
    reply_status_filter: str = "",
    channel_langs: dict[str, str] | None = None,
    limit: int = 120,
) -> list[dict[str, Any]]:
    ensure_comment_schema(con)
    clauses: list[str] = []
    params: list[Any] = []
    if channel_id:
        clauses.append("channel_id = ?")
        params.append(channel_id)
    if youtube_video_id:
        clauses.append("youtube_video_id = ?")
        params.append(youtube_video_id)
    if intent_filter:
        clauses.append("intent_category = ?")
        params.append(intent_filter)
    if reply_status_filter:
        clauses.append("reply_status = ?")
        params.append(reply_status_filter)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = con.execute(
        f"SELECT * FROM viewer_comments {where_sql} ORDER BY priority_score DESC, likes DESC LIMIT ?",
        [*params, limit],
    ).fetchall()

    langs = channel_langs or {}
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        cid = d["channel_id"]
        lang = langs.get(cid, "vi")
        d["channel_language"] = lang
        d["reply_suggestions"] = build_reply_suggestions(
            channel_id=cid,
            language=lang,
            intent_category=d["intent_category"],
            author=d["author"],
        )
        out.append(d)
    return out


def summarize_audience_insights(con: sqlite3.Connection, channel_id: str = "") -> dict[str, Any]:
    """
    Distill viewer comments into actionable executive answers:
      1. What do viewers think about the videos? (Sentiment & top praise)
      2. What technical/editorial issues did viewers spot? (`feedback_critique`)
      3. What topics are viewers asking us to make next? (`topic_request`)
      4. How many high-priority comments still need a reply?
    """
    ensure_comment_schema(con)
    if channel_id:
        rows = con.execute("SELECT * FROM viewer_comments WHERE channel_id = ? ORDER BY likes DESC", (channel_id,)).fetchall()
    else:
        rows = con.execute("SELECT * FROM viewer_comments ORDER BY likes DESC").fetchall()

    items = [dict(r) for r in rows if r["intent_category"] != "spam_or_toxic"]
    total = len(items)
    by_intent: dict[str, int] = {
        "topic_request": 0,
        "question_debate": 0,
        "feedback_critique": 0,
        "praise": 0,
        "general_thought": 0,
    }
    needs_reply_cnt = 0
    replied_cnt = 0
    top_requests: list[dict[str, Any]] = []
    top_critiques: list[dict[str, Any]] = []
    top_questions: list[dict[str, Any]] = []

    for it in items:
        cat = it["intent_category"]
        by_intent[cat] = by_intent.get(cat, 0) + 1
        if it["reply_status"] == "needs_reply":
            needs_reply_cnt += 1
        elif it["reply_status"] == "replied":
            replied_cnt += 1

        summary_entry = {
            "comment_id": it["comment_id"],
            "channel_id": it["channel_id"],
            "youtube_video_id": it["youtube_video_id"],
            "author": it["author"],
            "likes": it["likes"],
            "text_original": it["text_original"],
            "text_vi": it["text_vi_translated"] or it["text_original"],
            "promoted_idea_id": it["promoted_idea_id"],
        }
        if cat == "topic_request" and len(top_requests) < 8:
            top_requests.append(summary_entry)
        elif cat == "feedback_critique" and len(top_critiques) < 8:
            top_critiques.append(summary_entry)
        elif cat == "question_debate" and len(top_questions) < 8:
            top_questions.append(summary_entry)

    return {
        "total_genuine_comments": total,
        "needs_reply_count": needs_reply_cnt,
        "replied_count": replied_cnt,
        "intent_breakdown": by_intent,
        "what_viewers_want_next": top_requests,
        "viewer_critiques_to_fix": top_critiques,
        "hot_questions_and_debates": top_questions,
    }


def promote_comment_to_channel_idea(
    pub_con: sqlite3.Connection,
    *,
    comment_id: str,
    custom_headline: str = "",
    pillar: str = "",
) -> dict[str, Any]:
    """Turn a viewer's `topic_request` / `question_debate` comment directly into an approved Idea in `data/<channel_id>.db`."""
    ensure_comment_schema(pub_con)
    row = pub_con.execute("SELECT * FROM viewer_comments WHERE comment_id = ?", (comment_id,)).fetchone()
    if not row:
        raise ValueError(f"Không tìm thấy bình luận `{comment_id}`.")

    cid = str(row["channel_id"])
    dna = load_channel_dna(cid)
    pillars = list((dna.get("content_pillars") or {}).keys())
    chosen_pillar = (pillar or "").strip() or (pillars[0] if pillars else "audience_request")

    vi_or_orig = str(row["text_vi_translated"] or row["text_original"]).strip()
    headline = (custom_headline or "").strip() or f"[Yêu cầu khán giả] {vi_or_orig[:95]}"
    thesis = f"Đề tài từ bình luận khán giả ({row['author']}, {row['likes']} likes trên video {row['youtube_video_id']}): {row['text_original']}"
    now_iso = dt.datetime.now().isoformat(timespec="seconds")

    ch_con = get_channel_db_conn(cid)
    try:
        cur = ch_con.execute(
            """
            INSERT INTO ideas (created_at, pillar, headline, thesis, hook_angle, search_queries_json, forecast_score, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'approved')
            """,
            (
                now_iso,
                chosen_pillar,
                headline,
                thesis,
                "Trả lời trực diện câu hỏi/yêu cầu có thật từ bình luận khán giả trên kênh",
                json.dumps([], ensure_ascii=False),
                round(85.0 + min(14.0, float(row["likes"])), 1),
            ),
        )
        idea_id = int(cur.lastrowid or 0)
        ch_con.commit()
    finally:
        ch_con.close()

    pub_con.execute(
        "UPDATE viewer_comments SET promoted_idea_id = ?, updated_at = ? WHERE comment_id = ?",
        (idea_id, now_iso, comment_id),
    )
    pub_con.commit()
    return {"ok": True, "channel_id": cid, "idea_id": idea_id, "pillar": chosen_pillar, "headline": headline}
