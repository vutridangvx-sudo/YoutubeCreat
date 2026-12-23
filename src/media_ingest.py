#!/usr/bin/env python3
"""
Stage 2: Source Video Ingest & Multimodal Inspection Prep
- Downloads source video cleanly via yt-dlp (or copies a local video)
- Pulls available subtitles/auto-captions and converts to plain timestamped text
- Probes exact resolution/duration/audio streams with ffprobe
- Extracts 6 evenly-spaced visual keyframes so Antigravity's multimodal AI Agent
  can inspect the scenes directly and pick transformative highlight cuts.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yt_dlp
from rich.console import Console

console = Console()

DIRECT_MEDIA_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".ogv", ".ogg", ".mpg", ".mpeg", ".m4v"}
DIRECT_MEDIA_HOSTS = (
    "upload.wikimedia.org",
    "archive.org",
    "images-assets.nasa.gov",
    "videos.pexels.com",
    "cdn.pixabay.com",
)
DIRECT_HTTP_HEADERS = {
    "User-Agent": "SocialVideoPipeline/2.0 (https://github.com/local/social-video-pipeline; contact@local.invalid)"
}


def is_direct_http_media_url(url_or_path: str) -> bool:
    s = (url_or_path or "").strip()
    if not s.lower().startswith(("http://", "https://")):
        return False
    parsed = urlparse(s)
    host = (parsed.netloc or "").lower()
    ext = Path(parsed.path).suffix.lower()
    if ext in DIRECT_MEDIA_EXTS:
        return True
    if any(h in host for h in DIRECT_MEDIA_HOSTS) and "/watch" not in parsed.path.lower():
        return True
    return False


def download_direct_http_video(url: str, dest_dir: Path, max_bytes: int = 350_000_000) -> Path:
    parsed = urlparse(url)
    ext = Path(parsed.path).suffix.lower()
    if ext not in DIRECT_MEDIA_EXTS:
        ext = ".mp4"
    out_file = dest_dir / f"raw_dl{ext}"
    out_file.unlink(missing_ok=True)
    total = 0
    with httpx.stream("GET", url, headers=DIRECT_HTTP_HEADERS, follow_redirects=True, timeout=90.0) as resp:
        resp.raise_for_status()
        ctype = (resp.headers.get("content-type") or "").lower()
        if "text/html" in ctype:
            raise ValueError(f"Direct HTTP URL trả về HTML thay vì file video ({ctype}): {url}")
        with out_file.open("wb") as fh:
            for chunk in resp.iter_bytes(chunk_size=262_144):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    fh.close()
                    out_file.unlink(missing_ok=True)
                    raise ValueError(f"Video vượt giới hạn dung lượng an toàn ({total} > {max_bytes} bytes): {url}")
                fh.write(chunk)
    if total < 8192:
        out_file.unlink(missing_ok=True)
        raise ValueError(f"File video tải về quá nhỏ hoặc rỗng ({total} bytes): {url}")
    return out_file


def probe_media(video_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or v_stream.get("duration") or 0.0)
    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    return {
        "duration_sec": round(duration, 2),
        "width": width,
        "height": height,
        "has_audio": a_stream is not None,
        "aspect": "vertical" if height >= width else "landscape",
    }


def clean_vtt_to_text(vtt_path: Path) -> str:
    raw = vtt_path.read_text(encoding="utf-8", errors="ignore")
    lines: list[str] = []
    last_line = ""
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("WEBVTT") or s.startswith("Kind:") or s.startswith("Language:"):
            continue
        if "-->" in s:
            continue
        if s.isdigit():
            continue
        # Strip inline VTT tags like <00:00:01.200><c>
        s = re.sub(r"<[^>]+>", "", s).strip()
        if s and s != last_line:
            lines.append(s)
            last_line = s
    return " ".join(lines)


def extract_keyframes(video_path: Path, duration: float, frames_dir: Path, count: int = 6) -> list[dict[str, Any]]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    if duration <= 0:
        return []
    extracted: list[dict[str, Any]] = []
    step = duration / (count + 1)
    for idx in range(1, count + 1):
        ts = round(step * idx, 2)
        out_jpg = frames_dir / f"frame_{idx:02d}_{int(ts)}s.jpg"
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{ts:.2f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            "scale='min(720,iw)':-2",
            "-q:v",
            "4",
            str(out_jpg),
        ]
        subprocess.run(cmd, capture_output=True, check=False)
        if out_jpg.exists():
            extracted.append({"index": idx, "timestamp_sec": ts, "path": str(out_jpg.resolve())})
    return extracted


def ingest_video(
    url_or_path: str,
    run_dir: Path,
    slot: str = "source",
    *,
    index_shots: bool = False,
    title: str = "",
    uploader: str = "",
    license_name: str = "",
    credit_line: str = "",
) -> dict[str, Any]:
    from channel_manager import extract_canonical_source_id, get_conn
    from project_isolation import (
        RUNS_DIR,
        _is_subpath,
        _scan_sibling_channel_manifests,
        infer_channel_id_for_path,
        is_same_episode_slug,
        resolve_episode_root,
    )

    clean_slot = re.sub(r"[^a-zA-Z0-9_-]", "_", slot.strip()) or "source"
    src_dir = run_dir / clean_slot
    episode_root = resolve_episode_root(run_dir)
    episode_slug = episode_root.name

    local_candidate = Path(url_or_path)
    if local_candidate.exists() and local_candidate.is_file():
        local_res = local_candidate.resolve()
        if _is_subpath(local_res, RUNS_DIR) and not _is_subpath(local_res, episode_root):
            other_ep = resolve_episode_root(local_res).name
            raise RuntimeError(
                f"[media_ingest] BLOCKED cross-project copy: file '{local_res}' thuộc dự án khác '{other_ep}', "
                f"CẤM chép sang dự án '{episode_slug}'! Hãy săn nguồn B-roll mới."
            )
    else:
        # Block downloading a remote URL already locked to a DIFFERENT episode in the same channel
        sid = extract_canonical_source_id(url_or_path)
        if sid and not sid.startswith("local_tactical_hud:") and _is_subpath(episode_root, RUNS_DIR):
            cid = infer_channel_id_for_path(run_dir)
            try:
                conn = get_conn(cid)
                row = conn.execute(
                    "SELECT source_id, used_in_run, title FROM used_sources WHERE source_id = ?",
                    (sid,),
                ).fetchone()
                conn.close()
                if row and not is_same_episode_slug(str(row["used_in_run"] or ""), episode_slug):
                    raise RuntimeError(
                        f"[media_ingest] BLOCKED duplicate cross-project URL: nguồn '{sid}' "
                        f"('{row['title']}') đã được dùng ở dự án '{row['used_in_run']}'. "
                        f"Hãy chọn nguồn video mới cho '{episode_slug}'!"
                    )
            except RuntimeError:
                raise
            except Exception:
                pass
            sib_used = _scan_sibling_channel_manifests(episode_root)
            if sid in sib_used:
                sib = sib_used[sid]
                raise RuntimeError(
                    f"[media_ingest] BLOCKED duplicate cross-project URL: nguồn '{sid}' "
                    f"('{sib['title']}') đã tồn tại trong thư mục dự án khác '{sib['episode_slug']}'. "
                    f"Hãy chọn nguồn video mới cho '{episode_slug}'!"
                )

    src_dir.mkdir(parents=True, exist_ok=True)
    target_video = src_dir / "raw_video.mp4"
    meta_summary: dict[str, Any] = {}

    if local_candidate.exists() and local_candidate.is_file():
        shutil.copy2(local_candidate, target_video)
        meta_summary = {
            "source_type": "local",
            "original_url": str(local_candidate.resolve()),
            "title": title.strip() or local_candidate.stem,
            "description": "",
            "uploader": uploader.strip() or "local",
            **({"license": license_name.strip()} if license_name.strip() else {}),
            **({"credit_line": credit_line.strip()} if credit_line.strip() else {}),
        }
    elif is_direct_http_media_url(url_or_path):
        for stale in src_dir.glob("raw_dl.*"):
            stale.unlink(missing_ok=True)
        dl_file = download_direct_http_video(url_or_path, src_dir)
        parsed_u = urlparse(url_or_path)
        inferred_title = title.strip() or Path(parsed_u.path).stem or clean_slot
        inferred_uploader = uploader.strip() or parsed_u.netloc or "open_archive"
        meta_summary = {
            "source_type": "remote",
            "source_id": extract_canonical_source_id(url_or_path),
            "original_url": url_or_path,
            "title": inferred_title,
            "description": credit_line.strip(),
            "uploader": inferred_uploader,
            "view_count": 0,
            "like_count": 0,
            "license": license_name.strip() or "Creative Commons / Public Domain",
            **({"credit_line": credit_line.strip()} if credit_line.strip() else {}),
        }
        vids = [dl_file]
    else:
        is_short_src = "/shorts/" in url_or_path.lower()
        fmt_selector = (
            (
                "bestvideo[width=1080][height=1920][ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[width=1080][height=1920]+bestaudio/"
                "bestvideo[width>=720][width<=1080][height>=1280][ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[height>=1280]+bestaudio/"
                "best[height>=1280]/best"
            )
            if is_short_src
            else (
                "bestvideo[height=1080][ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[height=1080]+bestaudio/"
                "bestvideo[height>=1080][height<=1440][ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[height>=1080][height<=2160]+bestaudio/"
                "bestvideo[height>=720][height<=1080]+bestaudio/"
                "best[height>=720]/best"
            )
        )
        ydl_opts = {
            "js_runtimes": {"node": {}, "deno": {}},
            "format": fmt_selector,
            "format_sort": ["res:1920" if is_short_src else "res:1080", "vcodec:h264,vp9"],
            "concurrent_fragment_downloads": 8,
            "outtmpl": str(src_dir / "raw_dl.%(ext)s"),
            "writesubtitles": False,
            "writeautomaticsub": False,
            "quiet": False,
            "no_warnings": True,
            "noplaylist": True,
        }
        for stale in src_dir.glob("raw_dl.*"):
            stale.unlink(missing_ok=True)
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url_or_path, download=True)
            meta_summary = {
                "source_type": "remote",
                "original_url": url_or_path,
                "title": (info or {}).get("title", ""),
                "description": ((info or {}).get("description") or "")[:1000],
                "uploader": (info or {}).get("uploader") or (info or {}).get("channel") or "",
                "view_count": (info or {}).get("view_count") or 0,
                "like_count": (info or {}).get("like_count") or 0,
                # yt-dlp reports a license only for Creative Commons uploads.
                "license": license_name.strip() or (info or {}).get("license") or "Standard YouTube License",
                **({"credit_line": credit_line.strip()} if credit_line.strip() else {}),
            }

        # Best-effort subtitle fetch (never blocks video ingestion if rate-limited)
        sub_opts = {
            "js_runtimes": {"node": {}, "deno": {}},
            "skip_download": True,
            "outtmpl": str(src_dir / "raw_video.%(ext)s"),
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": ["en"],
            "ignoreerrors": True,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }
        try:
            with yt_dlp.YoutubeDL(sub_opts) as sub_ydl:
                sub_ydl.extract_info(url_or_path, download=True)
        except Exception:
            pass

        vids = [
            p
            for p in src_dir.glob("raw_dl.*")
            if p.suffix.lower() in DIRECT_MEDIA_EXTS
        ]
    if not local_candidate.is_file():
        if not vids:
            raise FileNotFoundError(f"Failed to download video from {url_or_path}")
        dl_vid = vids[0]
        target_video.unlink(missing_ok=True)
        # Check video codec: stream-copy if already H.264, otherwise transcode at visually lossless CRF 15
        vc_probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1",
                str(dl_vid),
            ],
            capture_output=True,
            text=True,
        )
        vcodec_name = (vc_probe.stdout or "").strip().lower()
        if vcodec_name == "h264" and dl_vid.suffix.lower() == ".mp4":
            shutil.move(str(dl_vid), str(target_video))
        elif vcodec_name == "h264":
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(dl_vid), "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", str(target_video)],
                capture_output=True,
                check=True,
            )
            dl_vid.unlink(missing_ok=True)
        else:
            from hw_accel import run_ffmpeg_encoded, video_encode_args

            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-i", str(dl_vid),
                    *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                    "-c:a", "aac", "-b:a", "160k", str(target_video),
                ],
                check=True,
            )
            dl_vid.unlink(missing_ok=True)

    media_props = probe_media(target_video)

    # Parse any downloaded subtitle files
    transcript_text = ""
    sub_files = sorted(list(src_dir.glob("*.vtt")) + list(src_dir.glob("*.srt")))
    if sub_files:
        transcript_text = clean_vtt_to_text(sub_files[0])
        (src_dir / "transcript.txt").write_text(transcript_text, encoding="utf-8")

    keyframes = extract_keyframes(
        target_video, media_props["duration_sec"], src_dir / "frames", count=6
    )

    scene_frames: list[dict[str, Any]] = []
    detected_scenes: list[dict[str, Any]] = []
    try:
        from smart_editor import extract_scene_aware_keyframes

        scene_frames, detected_scenes = extract_scene_aware_keyframes(
            target_video,
            media_props["duration_sec"],
            src_dir / "scene_frames",
            max_frames=12,
        )
    except Exception as exc:
        console.print(f"[yellow]Warning: Auto scene detection failed: {exc}[/yellow]")

    shot_grid_frames: list[dict[str, Any]] = []
    contact_sheet_path = ""
    contact_sheet_pages: list[str] = []
    try:
        from visual_matcher import extract_dense_timestamp_frames

        shot_grid_frames = extract_dense_timestamp_frames(
            target_video,
            src_dir / "shot_grid",
            step_sec=4.0,
            max_frames=96,
            make_contact_sheet=True,
            detected_scenes=detected_scenes,
        )
        if shot_grid_frames:
            contact_sheet_path = shot_grid_frames[0].get("contact_sheet_path", "")
            gi_p = src_dir / "shot_grid" / "grid_index.json"
            if gi_p.exists():
                try:
                    gi_d = json.loads(gi_p.read_text(encoding="utf-8"))
                    contact_sheet_pages = gi_d.get("contact_sheet_pages") or []
                except Exception:
                    pass
    except Exception as exc:
        console.print(f"[yellow]Warning: Auto shot_grid/contact_sheet failed: {exc}[/yellow]")

    shot_index_path = ""
    if index_shots:
        try:
            from shot_indexer import index_video_slot

            idx_res = index_video_slot(src_dir)
            if idx_res and (src_dir / "shot_index.json").is_file():
                shot_index_path = str((src_dir / "shot_index.json").resolve())
        except Exception as exc:
            console.print(f"[yellow]Warning: Auto shot_indexer failed (non-blocking): {exc}[/yellow]")

    manifest = {
        **meta_summary,
        "video_path": str(target_video.resolve()),
        "media": media_props,
        "transcript_excerpt": transcript_text[:4000],
        "transcript_path": str((src_dir / "transcript.txt").resolve()) if transcript_text else "",
        "keyframes": keyframes,
        "scene_keyframes": scene_frames,
        "scenes": detected_scenes,
        "shot_grid_count": len(shot_grid_frames),
        "contact_sheet_path": contact_sheet_path,
        "contact_sheet_pages": contact_sheet_pages,
        **({"shot_index_path": shot_index_path} if shot_index_path else {}),
    }
    manifest_path = src_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"[bold green]Ingested source video -> {target_video.resolve()}[/bold green]")
    console.print(
        f"Duration: {media_props['duration_sec']}s | "
        f"Resolution: {media_props['width']}x{media_props['height']} | "
        f"Keyframes extracted: {len(keyframes)} | Shot-grid: {len(shot_grid_frames)}"
    )
    if contact_sheet_path:
        console.print(f"[bold cyan]Contact sheet ready -> {contact_sheet_path}[/bold cyan]")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest viral video & extract keyframes/transcript")
    parser.add_argument("--input", required=True, help="Video URL (YouTube/TikTok/Douyin/...) or local file")
    parser.add_argument("--run-dir", required=True, help="Run workspace directory (e.g. runs/20261124_demo)")
    parser.add_argument("--slot", default="source", help="Subfolder slot name (e.g. source_1, source_2 for multi-source B-roll)")
    parser.add_argument("--title", default="", help="Optional media title for attribution/manifest")
    parser.add_argument("--uploader", default="", help="Optional creator/provider name")
    parser.add_argument("--license", default="", help="Optional license string (e.g. CC BY-SA 4.0, Public Domain)")
    parser.add_argument("--credit", default="", help="Optional attribution credit line")
    parser.add_argument("--index-shots", action="store_true", help="Also run SigLIP 2 ONNX shot indexing for semantic B-roll matching")
    args = parser.parse_args()

    ingest_video(
        args.input,
        Path(args.run_dir),
        slot=args.slot,
        index_shots=bool(args.index_shots),
        title=args.title,
        uploader=args.uploader,
        license_name=args.license,
        credit_line=args.credit,
    )


if __name__ == "__main__":
    main()
