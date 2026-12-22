"""Collect direct video alternatives for manual review, without calling yt-dlp."""
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlparse

from compliance_guard import restricted_cc
from media_ingest import DIRECT_MEDIA_HOSTS, ingest_video, is_direct_http_media_url, probe_media
from project_isolation import resolve_episode_root


def eligible(item):
    url = item.get("url", "")
    parsed = urlparse(url)
    if (item.get("compliance_verdict") != "APPROVED" or item.get("reject_reasons")
            or parsed.scheme != "https" or parsed.hostname not in DIRECT_MEDIA_HOSTS
            or not is_direct_http_media_url(url)):
        return False
    license_name = item.get("license") or ""
    if restricted_cc(license_name) or not re.search(
        r"public domain|cc0|cc by|creativecommons.org/(?:licenses/by|publicdomain/)|"
        r"pexels free commercial license|pixabay content license", license_name, re.I
    ):
        return False
    description = " ".join(str(item.get(k, "")) for k in ("title", "channel", "description_snippet"))
    return not re.search(r"\b(?:sora/openai|ai[- ]generated|generated (?:with|using|by) (?:ai|sora)|text-to-video)\b",
                         description, re.I)


def matches(shot, item):
    def words(value):
        return set(re.findall(r"[^\W_]{3,}", value.casefold())) - {
            "the", "and", "from", "with", "video", "footage", "webm", "mp4", "aerial", "stock"}
    metadata = words(f"{item.get('title', '')} {item.get('description_snippet', '')}")
    return any(len(words(q) & metadata) >= 2 for q in shot.get("queries", []))


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def collect(root, download=False):
    episode = resolve_episode_root(root)
    sources = episode / "sources"
    if sources.resolve() != episode.resolve() / "sources":
        raise ValueError("sources must belong to this episode")
    approved = {v["url"]: v for v in read(root / "approved_sources.json")["approved_candidates"]
                if eligible(v)}
    cached = {}
    for manifest in sources.glob("*/manifest.json"):
        video = manifest.parent / "raw_video.mp4"
        if not video.is_file() or video.resolve().parent.parent != sources.resolve():
            continue
        try:
            url = read(manifest).get("original_url")
            if url in approved:
                media = probe_media(video)
                if media["duration_sec"] > 0 and media["width"] > 0:
                    cached[url] = manifest.parent.name
        except Exception:
            continue  # Unreadable or incomplete slots never count as available.
    failed = {}
    rows = []
    for shot in read(root / "shot_candidates.json")["shots"]:
        if shot["recommended_asset_type"] not in ("video_broll", "video_with_overlay"):
            continue
        urls = list(dict.fromkeys(c["url"] for c in shot["video_candidates"]
                                  if c.get("url") in approved
                                  and shot["scene_id"] in approved[c["url"]].get("for_scenes", [])))
        weak = [u for u in urls if not matches(shot, approved[u])]
        urls = [u for u in urls if u not in weak]
        row = dict(shot_id=shot["shot_id"], scene_id=shot["scene_id"], queries=shot.get("queries", []),
                   weak_matches=weak,
                   candidates=urls, status="pending" if urls else "missing")
        rows.append(row)
        selected = next((u for u in urls if u in cached), None)
        if not selected and download:
            for url in urls:
                if url in failed:
                    continue
                item = approved[url]
                slot = "open_" + hashlib.sha256(url.encode()).hexdigest()[:16]
                slot_dir: Path | None = None
                try:
                    sources.mkdir(exist_ok=True)
                    slot_dir = Path(mkdtemp(prefix=slot + "_", dir=sources))
                    slot = slot_dir.name
                    manifest = ingest_video(url, sources, slot=slot, title=item.get("title") or "",
                                            uploader=item.get("channel") or "", license_name=item["license"],
                                            credit_line=item.get("credit_line") or "")
                    if manifest["media"]["duration_sec"] <= 0 or not manifest["media"]["width"]:
                        raise ValueError("Invalid video")
                except Exception as exc:
                    if slot_dir is not None:
                        shutil.rmtree(slot_dir, ignore_errors=True)
                    failed[url] = type(exc).__name__
                    continue
                cached[url] = slot
                selected = url
                break
            if not selected:
                row["status"] = "missing"
        if selected:
            row.update(status="needs_review", slot=cached[selected], url=selected)
    return {"shots": rows, "failed": failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episode", type=Path, required=True)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    report = collect(args.episode, args.download)
    path = args.episode / "open_video_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print({s: sum(r["status"] == s for r in report["shots"]) for s in ("needs_review", "pending", "missing")})
    return 2 if any(r["status"] == "missing" for r in report["shots"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
