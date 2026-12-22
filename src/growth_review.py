"""Public release checkpoints and editorial feedback. Never publishes or edits videos."""
import csv
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from statistics import median
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "growth"
API = "https://www.googleapis.com/youtube/v3/"
WINDOWS = (48, 168)


def profiles():
    result = {}
    for path in (ROOT / "config/channels").glob("*.json"):
        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
        if cfg.get("growth_review") and cfg["pipeline_profile"]["status"] == "active":
            result[path.stem] = cfg["growth_review"]
    return dict(sorted(result.items(), key=lambda x: x[1]["priority"]))


def local_index(cid):
    from youtube_view_tracker import extract_video_key
    path = DATA / f"{cid}.db"
    if not path.exists():
        return {}
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        rows = db.execute("SELECT youtube_url,run_slug,pillar FROM productions WHERE youtube_url != ''")
        return {extract_video_key(url).removeprefix("yt:"):
                ("short" if "__short" in slug or "/shorts/" in url else "long", pillar)
                for url, slug, pillar in rows}
    finally:
        db.close()


def fetch(http, endpoint, **params):
    response = http.get(API + endpoint, params=params)
    response.raise_for_status()
    return response.json()["items"]


def public_rows(items, expected, index, now):
    for item in items:
        sn = item["snippet"]
        if sn["channelId"] != expected or item["status"]["privacyStatus"] != "public":
            continue
        published = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
        age = (now - published).total_seconds() / 3600
        if age < 0 or "viewCount" not in item["statistics"]:
            continue
        vid = item["id"]
        fmt, pillar = index.get(vid, ("unknown", ""))
        duration = item["contentDetails"]["duration"]
        match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration)
        seconds = sum(int(v or 0)*k for v, k in zip(match.groups(), (3600, 60, 1))) if match else 0
        if seconds > 180:
            fmt = "long"
        if "#shorts" in (sn["title"] + " " + sn.get("description", "")).lower() and fmt == "unknown":
            fmt = "short"
        stats = item["statistics"]
        yield dict(id=vid, title=sn["title"], published=published.isoformat(), age_h=round(age, 4),
                   format=fmt, pillar=pillar, seconds=seconds, views=int(stats["viewCount"]),
                   likes=stats.get("likeCount"), comments=stats.get("commentCount"))


def collect(cid, cfg, now):
    from youtube_publisher import get_valid_upload_token
    from youtube_analytics_ro import list_authorized_channels, get_valid_access_token
    owner = cid in list_authorized_channels()
    token = get_valid_access_token(cid) if owner else get_valid_upload_token(cid)[0]
    with httpx.Client(timeout=15, headers={"Authorization": "Bearer " + token}) as http:
        channels = fetch(http, "channels", part="contentDetails", mine="true")
        if [x["id"] for x in channels] != [cfg["youtube_id"]]:
            raise ValueError("channel_mismatch")
        playlist = channels[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        entries = fetch(http, "playlistItems", part="contentDetails", playlistId=playlist, maxResults=50)
        ids = [x["contentDetails"]["videoId"] for x in entries]
        items = fetch(http, "videos", part="snippet,status,statistics,contentDetails",
                      id=",".join(ids)) if ids else []
        rows = list(public_rows(items, cfg["youtube_id"], local_index(cid), now))
        for r in rows:
            for pillar, pattern in cfg.get("topic_patterns", {}).items():
                if re.search(pattern, r["title"], re.IGNORECASE):
                    r["pillar"] = pillar
                    break
        status = "needs_analytics_oauth"
        if owner and rows:
            try:
                enrich(http, rows, now)
                status = "analytics_to_latest_available_day"
                retention(http, rows, now, cid)
            except httpx.HTTPError as exc:
                status = error_code(exc)
        return rows, status


def enrich(http, rows, now):
    from youtube_analytics_ro import YT_ANALYTICS_REPORTS_URL
    response = http.get(YT_ANALYTICS_REPORTS_URL, params={
        "ids": "channel==MINE",
        "startDate": (min(datetime.fromisoformat(r["published"]) for r in rows).date() - timedelta(days=1)).isoformat(),
        "endDate": now.date().isoformat(), "dimensions": "video",
        "filters": "video==" + ",".join(r["id"] for r in rows),
        "metrics": "views,averageViewPercentage,subscribersGained,subscribersLost",
    })
    response.raise_for_status()
    by_id = {r["id"]: r for r in rows}
    for vid, views, pct, gained, lost in response.json().get("rows") or []:
        if vid in by_id:
            by_id[vid].update(owner_views=views, avg=round(pct, 2), net=gained-lost, source="analytics")


def retention(http, rows, now, cid):
    """Read the nearest available point on the audience curve, once per UTC day."""
    from youtube_analytics_ro import YT_ANALYTICS_REPORTS_URL
    try:
        previous = json.loads((OUT / f"{cid}.json").read_text(encoding="utf-8"))
        cache = {v["id"]: v for v in previous["videos"]}
    except (OSError, ValueError, KeyError):
        cache = {}
    today = now.date().isoformat()
    for row in rows:
        if not (48 <= row["age_h"] <= 28*24 and row["seconds"] and row.get("owner_views", 0)):
            continue
        old = cache.get(row["id"], {})
        if old.get("curve_date") == today and old.get("published") == row["published"]:
            row.update(curve=old.get("curve", {}), curve_date=today)
            continue
        try:
            resp = http.get(YT_ANALYTICS_REPORTS_URL, params={
                "ids": "channel==MINE", "startDate": (datetime.fromisoformat(row["published"]).date()
                    - timedelta(days=1)).isoformat(), "endDate": today,
                "dimensions": "elapsedVideoTimeRatio", "metrics": "audienceWatchRatio",
                "filters": "video==" + row["id"]})
            resp.raise_for_status()
            points = resp.json().get("rows") or []
            row.update(curve={}, curve_date=today)
            if not points:
                continue
            for sec in ((3, 10) if row["format"] == "short" else (30, 300)):
                if sec < row["seconds"]:
                    pos, ratio = min(points, key=lambda p: abs(p[0]*row["seconds"] - sec))
                    row["curve"][str(sec)] = dict(at_s=round(pos*row["seconds"], 1), pct=round(ratio*100, 1))
        except httpx.HTTPError as exc:
            row["curve_error"] = error_code(exc)
            break


def error_code(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code == 403 and "disabled" in exc.response.text.lower():
            return "api_disabled"
        return f"HTTP_{exc.response.status_code}"
    return str(exc) if str(exc) == "channel_mismatch" else type(exc).__name__


def studio_csv(path, rows, now):
    """Optional latest per-video Studio export. Separate reporting period from API counts."""
    from youtube_analytics_ro import _parse_float, _resolve_col
    if not path.exists():
        return "absent"
    stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    if (now - stamp).days > 7:
        return "stale"
    by_id = {r["id"]: r for r in rows}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        headers = reader.fieldnames or []
        key = _resolve_col(headers, "video_id")
        if not key:
            return "invalid_columns"
        aliases = {
            "stay": ["stayed to watch (%)", "ở lại xem (%)", "ở lại xem", "stayed to watch"],
            "ctr": ["tỷ lệ nhấp vào hình thu nhỏ (%)", "impressions click-through rate (%)"],
            "impressions": ["số lượt hiển thị hình thu nhỏ", "impressions"],
            "avg": ["tỷ lệ phần trăm đã xem trung bình (%)", "average percentage viewed (%)"],
            "net": ["số người đăng ký", "subscribers"],
            "owner_views": ["số lượt xem", "views", "lượt xem"],
        }
        for record in reader:
            row = by_id.get(record[key].strip())
            if not row or datetime.fromisoformat(row["published"]) > stamp:
                continue
            values = {}
            for field, names in aliases.items():
                col = next((h for h in headers if h.strip().lower() in names), None)
                if col:
                    val = _parse_float(record[col])
                    if val is not None:
                        values[field] = val
            if not {"net", "owner_views"} <= values.keys():
                values.pop("net", None)
                values.pop("owner_views", None)
            if values:
                row["studio"] = values
                row["studio_file_at"] = stamp.isoformat()
                row["studio_period_end"] = record.get("period_end") or "unspecified"
    return stamp.isoformat()


def diagnose(row, targets):
    fmt = row["format"]
    if fmt == "unknown":
        return ["verify_format"]
    m = {**row.get("studio", {}), **row}
    flags = []
    if m.get("owner_views", 0) >= 100 and "net" in m:
        row["subs_per_1k"] = round(1000*m["net"]/m["owner_views"], 2)
        if fmt == "short" and row["subs_per_1k"] < targets.get("subs_per_1k", 0):
            flags.append("series")
    if fmt == "short" and m.get("owner_views", 0) >= 100:
        if "stay" in m and row.get("studio", m).get("owner_views", 0) >= 100 and m["stay"] < targets.get("stay", 60):
            flags.append("opening")
        if "avg" in m and m["avg"] < 65:
            flags.append("pacing")
    if fmt == "long":
        if m.get("impressions", 0) >= 300 and "ctr" in m and m["ctr"] < targets.get("ctr", 4):
            flags.append("thumbnail")
        if m.get("owner_views", 0) >= 50 and "avg" in m and m["avg"] < targets.get("avg_long", 40):
            flags.append("retention")
    return flags


def checkpoints(db, cid, rows, now):
    db.execute("""CREATE TABLE IF NOT EXISTS checkpoints (
        channel TEXT, video TEXT, published TEXT, hours INTEGER, observed TEXT, payload TEXT,
        PRIMARY KEY(channel,video,published,hours))""")
    history = []
    with db:
        for row in rows:
            for hours in WINDOWS:
                if hours <= row["age_h"] < hours + 8:
                    observed = {k: row[k] for k in ("id", "published", "age_h", "title", "format",
                                "pillar", "views", "likes", "comments") if k in row}
                    db.execute("INSERT OR IGNORE INTO checkpoints VALUES (?,?,?,?,?,?)",
                               (cid, row["id"], row["published"], hours, now.isoformat(), json.dumps(observed)))
            for hours, observed, payload in db.execute(
                "SELECT hours,observed,payload FROM checkpoints WHERE channel=? AND video=? AND published=?",
                (cid, row["id"], row["published"])):
                history.append(dict(json.loads(payload), hours=hours, observed=observed))
    return history


def recommend(cfg, rows, history):
    mix = cfg["mix"]
    recent = sorted((r for r in rows if r["format"] == "long" and r["pillar"] in mix),
                    key=lambda r: r["published"], reverse=True)[:sum(mix.values())-1]
    counts = Counter(r["pillar"] for r in recent)
    scores = {p: w*(len(recent)+1)/sum(mix.values()) - counts[p] for p, w in mix.items()}
    comparisons = []
    for hours in reversed(WINDOWS):
        for fmt in ("long", "short"):
            cohort = [r for r in history if r["format"] == fmt and r["hours"] == hours]
            if len(cohort) < 3:
                continue
            mid = median(r["views"] for r in cohort)
            best = max(cohort, key=lambda r: r["views"])
            comparisons.append(dict(hours=hours, format=fmt, median_views=mid, leader=best["id"],
                                    title=best["title"], views=best["views"]))
            if fmt == "long" and best["pillar"] in scores and best["views"] >= max(50, mid*1.5):
                scores[best["pillar"]] += 0.3
    return max(scores, key=scores.get), comparisons


ACTIONS = {
    "opening": "Đưa kết quả bất ngờ lên 2 giây đầu rồi nêu điều kiện.",
    "pacing": "Đưa minh chứng đầu tiên lên sớm hơn và rút phần giải thích lặp.",
    "series": "Nối tập tiếp theo bằng cùng câu hỏi và gắn đúng video liên quan.",
    "thumbnail": "Thử một thay đổi trên ảnh bìa, giữ tiêu đề và so CTR cùng nguồn.",
    "retention": "Kiểm tra điểm rơi 30 giây, đưa bằng chứng lên trước phần bối cảnh.",
    "verify_format": "Xác minh định dạng trước khi so sánh.",
}


def build_report(cid, cfg, rows, history, now, status, studio):
    pillar, comparisons = recommend(cfg, rows, history)
    recent = [r for r in rows if 48 <= r["age_h"] <= 28*24]
    flags = Counter(flag for r in recent for flag in r["flags"] if flag != "verify_format")
    brief = dict(pillar=pillar, experiment=cfg["experiment"],
                 actions=[dict(test=ACTIONS[f], count=count, example=next(
                     r["id"] for r in recent if f in r["flags"])) for f, count in flags.most_common()],
                 reference=comparisons[:2], baseline=cfg.get("baseline"), targets=cfg.get("targets", {}))
    for row in rows:
        row["checkpoints"] = {str(h): "captured" if any(
            x["id"] == row["id"] and x["hours"] == h for x in history)
            else "pending" if row["age_h"] < h+8 else "missed" for h in WINDOWS}
    return dict(channel=cid, youtube_id=cfg["youtube_id"], checked_at=now.isoformat(),
                analytics=status, studio_csv=studio, brief=brief, videos=rows,
                snapshots=history, comparisons=comparisons)


def save(path, obj):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def write_summary(report):
    brief = report["brief"]
    lines = [f"# {report['channel']} · {report['checked_at'][:16]} UTC", "",
             f"Analytics `{report['analytics']}` · Studio CSV `{report['studio_csv']}`",
             "", f"## Tập tiếp theo · {brief['pillar']}", "", brief["experiment"], ""]
    for action in brief["actions"]:
        lines.append(f"- {action['test']} Có {action['count']} tập cần xem lại. "
                     f"[Ví dụ](https://youtu.be/{action['example']})")
    for ref in report["comparisons"]:
        lines.append(f"- {ref['format']} {ref['hours']}h · Trung vị {ref['median_views']} view. "
                     f"Dẫn đầu [{ref['title']}](https://youtu.be/{ref['leader']}) với {ref['views']} view.")
    lines += ["", "## Video công khai", "",
              "View hiện tại lấy từ Data API. Hai cột mốc ghi view lần đầu đo được trong 8 giờ sau mốc. "
              "Dấu — là thiếu dữ liệu, dấu … là chưa tới hạn. Chỉ số Studio và Analytics có thể trễ.",
              "", "| Video | Loại | View | 48h | 7 ngày | Ở lại % | Xem TB % | CTR % | Sub/1.000 |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    snapshots = {(r["id"], r["hours"]): r["views"] for r in report["snapshots"]}
    for row in report["videos"]:
        m = {**row.get("studio", {}), **row}
        marks = [snapshots.get((row["id"], h), "…" if row["checkpoints"][str(h)] == "pending" else "—")
                 for h in WINDOWS]
        title = row["title"].replace("|", "｜").replace("[", "【").replace("]", "】")
        cells = [f"[{title}](https://youtu.be/{row['id']})", row["format"], row["views"], *marks,
                 m.get("stay", "—"), m.get("avg", "—"), m.get("ctr", "—"), m.get("subs_per_1k", "—")]
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    periods = sorted({r["studio_period_end"] for r in report["videos"] if "studio_period_end" in r})
    if periods:
        lines += ["", "Ngày cuối kỳ CSV " + ", ".join(periods) + ". Ưu tiên Analytics cho % xem và sub khi có."]
    curves = [r for r in report["videos"] if r.get("curve")]
    if curves:
        lines += ["", "## Giữ chân tại mốc gần nhất trên biểu đồ", ""]
        for row in curves:
            values = [f"{p['at_s']} giây · {p['pct']}%" for p in row["curve"].values()]
            lines.append(f"- [{row['id']}](https://youtu.be/{row['id']}) " + " → ".join(values))
    path = OUT / (report["channel"] + ".md")
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)


def feedback(cid, cfg):
    profile = cfg.get("growth_review")
    if not profile:
        return {}
    fallback = dict(pillar=next(iter(profile["mix"])), experiment=profile["experiment"],
                    baseline=profile.get("baseline"), status="config_only")
    try:
        report = json.loads((OUT / f"{cid}.json").read_text(encoding="utf-8"))
        age = datetime.now(timezone.utc) - datetime.fromisoformat(report["checked_at"])
        if report["youtube_id"] == profile["youtube_id"] and 0 <= age.total_seconds() < 86400:
            return dict(report["brief"], status=report["analytics"], checked_at=report["checked_at"])
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return fallback


def run(channel=""):
    OUT.mkdir(exist_ok=True, parents=True)
    result = {}
    configs = profiles()
    if channel and channel not in configs:
        return {}
    for cid, cfg in configs.items():
        if channel and cid != channel:
            continue
        try:
            now = datetime.now(timezone.utc)
            rows, status = collect(cid, cfg, now)
            try:
                studio = studio_csv(OUT / f"{cid}.csv", rows, now)
            except (ValueError, csv.Error, OSError, AttributeError):
                studio = "invalid_csv"
            for r in rows:
                r["flags"] = diagnose(r, cfg.get("targets", {}))
            db = sqlite3.connect(OUT / "history.db", timeout=10)
            try:
                history = checkpoints(db, cid, rows, now)
            finally:
                db.close()
            report = build_report(cid, cfg, rows, history, now, status, studio)
            save(OUT / f"{cid}.json", report)
            write_summary(report)
            result[cid] = dict(public=len(rows), snapshots=len(history), analytics=status,
                               studio_csv=studio, brief=report["brief"])
        except Exception as exc:
            # An unavailable channel must not erase the previous report or stop the other channels.
            result[cid] = {"error": error_code(exc)}
    save(OUT / (f"{channel}.last_run.json" if channel and result else "latest.json"),
         dict(checked_at=datetime.now(timezone.utc).isoformat(), channels=result))
    return result
