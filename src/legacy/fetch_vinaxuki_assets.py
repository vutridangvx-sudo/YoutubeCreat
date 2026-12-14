#!/usr/bin/env python3
r"""
Fresh Asset Sourcing & Visual Audit Tool (`fetch_vinaxuki_assets.py`)
Tải tư liệu ảnh/video thực tế, độ phân giải cao (landscape >= 1100px, sạch watermark/logo)
vào `D:\social-video-pipeline\assets\broll\` cho tập "Vinaxuki vs VinFast & Giấc Mơ Ô Tô Việt".
Tuyệt đối KHÔNG đọc/sao chép từ các thư mục `runs\` cũ.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import yt_dlp
from PIL import Image, ImageDraw
from rich.console import Console

from doc_builder import _load_bvp_font, _probe_duration

console = Console()
ROOT_DIR = Path(__file__).resolve().parent.parent
BROLL_DIR = ROOT_DIR / "assets" / "broll"
AUDIT_DIR = ROOT_DIR / "output" / "_cache" / "broll_audit"
AUDIT_SHEET = ROOT_DIR / "output" / "_cache" / "broll_audit_sheet.jpg"

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {
    "User-Agent": "GocNhinCuaVuDocPipeline/1.0 (https://youtube.com/@GocNhinCuaVu; educational-documentary)",
}

BANNED_TITLE_TOKENS = (
    "logo", "icon", "svg", "diagram", "map", "chart", "coat of arms", "flag",
    "emblem", "signature", "badge", "watermark", "shutterstock", "getty", "alamy",
    "istock", "dreamstime", "123rf", "depositphoto", "screenshot", "poster", "flyer",
    "brochure", "text", "plaque", "stamp", "certificate", "newspaper",
)

NOISY_YT_CHANNEL_OR_TITLE = (
    "vtv", "vtc", "htv", "antv", "thvl", "tuoi tre", "thanh nien", "vnexpress",
    "vov", "thoi su", "ban tin", "podcast", "reaction", "review", "danh gia",
    "livestream", "karaoke", "tiktok", "shorts", "news", "phong su", "truyen hinh",
)


def _strip_html(raw: str) -> str:
    txt = html.unescape(re.sub(r"<[^>]+>", " ", str(raw or "")))
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def _clean_credit_from_meta(meta: dict[str, Any]) -> str:
    artist = _strip_html((meta.get("Artist") or {}).get("value", ""))
    lic = _strip_html((meta.get("LicenseShortName") or {}).get("value", ""))
    # Trim overly long artist names / Wikimedia user strings
    artist = re.sub(r"\([^)]*\)", "", artist).strip()
    if len(artist) > 26:
        artist = artist[:24].rstrip() + "…"
    if artist and lic:
        return f"Wikimedia Commons / {artist} ({lic})"
    if lic:
        return f"Wikimedia Commons ({lic})"
    return "Wikimedia Commons"


def search_commons_candidates(
    client: httpx.Client,
    queries: list[str],
    limit: int = 16,
    prefer_tokens: tuple[str, ...] = (),
    avoid_tokens: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for q in queries:
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": q,
            "gsrlimit": str(limit),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1920",
        }
        try:
            r = client.get(COMMONS_API, params=params, timeout=20.0)
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            console.print(f"[yellow]Commons search lỗi với '{q}': {exc}[/yellow]")
            continue

        pages = (data.get("query") or {}).get("pages") or {}
        for _, pg in pages.items():
            title = str(pg.get("title") or "")
            t_low = title.lower()
            if title in seen_titles or any(bt in t_low for bt in BANNED_TITLE_TOKENS):
                continue
            seen_titles.add(title)
            iilist = pg.get("imageinfo") or []
            if not iilist:
                continue
            ii = iilist[0]
            mime = str(ii.get("mime") or "").lower()
            if mime not in ("image/jpeg", "image/png"):
                continue
            w = int(ii.get("width") or 0)
            h = int(ii.get("height") or 0)
            if w < 1080 or h < 600:
                continue
            ratio = w / max(1, h)
            if ratio < 1.22 or ratio > 2.45:
                continue
            dl_url = str(ii.get("thumburl") or ii.get("url") or "")
            if not dl_url:
                continue
            meta = ii.get("extmetadata") or {}
            desc_meta = _strip_html((meta.get("ImageDescription") or {}).get("value", "")).lower()
            blob = f"{t_low} {desc_meta}"
            if any(av in blob for av in avoid_tokens):
                continue
            credit = _clean_credit_from_meta(meta)
            ratio_score = 90.0 - abs(ratio - 1.65) * 35.0
            res_score = min(35.0, (w / 1920.0) * 22.0)
            kw_bonus = sum(18.0 for pk in prefer_tokens if pk in blob)
            candidates.append(
                {
                    "title": title,
                    "url": dl_url,
                    "orig_url": str(ii.get("url") or ""),
                    "width": w,
                    "height": h,
                    "ratio": round(ratio, 3),
                    "score": round(ratio_score + res_score + kw_bonus, 2),
                    "credit": credit,
                    "query": q,
                }
            )
    candidates.sort(key=lambda x: x["score"], reverse=True)
    return candidates


def download_commons_image(client: httpx.Client, candidates: list[dict[str, Any]], dst_stem: Path, force: bool = False) -> dict[str, Any] | None:
    if not force:
        for ext in (".jpg", ".jpeg", ".png"):
            existing = dst_stem.with_suffix(ext)
            if existing.exists() and existing.stat().st_size > 20_000:
                return {"path": str(existing), "credit": "Existing", "skipped": True}

    for cand in candidates:
        url = cand["url"]
        try:
            r = client.get(url, timeout=30.0, follow_redirects=True)
            r.raise_for_status()
            if len(r.content) < 25_000:
                continue
            out_jpg = dst_stem.with_suffix(".jpg")
            tmp = out_jpg.with_suffix(".tmp.img")
            tmp.write_bytes(r.content)
            # Normalize to crisp landscape RGB JPEG (max 1920px wide) cleanly
            with Image.open(tmp) as im:
                rgb = im.convert("RGB")
                if rgb.width < 1050 or rgb.height < 600:
                    tmp.unlink(missing_ok=True)
                    continue
                if rgb.width > 1920:
                    nh = int(round(rgb.height * (1920.0 / rgb.width)))
                    rgb = rgb.resize((1920, nh), Image.Resampling.LANCZOS)
                rgb.save(out_jpg, "JPEG", quality=92)
            tmp.unlink(missing_ok=True)
            console.print(f"[green]✔ {out_jpg.name}[/green] <- {cand['title']} ({cand['width']}x{cand['height']}) | {cand['credit']}")
            return {
                "path": str(out_jpg),
                "filename": out_jpg.name,
                "source_title": cand["title"],
                "source_url": cand["orig_url"] or url,
                "credit": cand["credit"],
            }
        except Exception as exc:
            console.print(f"[yellow]Thử candidate kế tiếp sau lỗi ({cand['title']}): {exc}[/yellow]")
            continue
    return None


def fetch_clean_youtube_broll(
    *,
    queries: list[str],
    out_mp4: Path,
    trim_start: float = 12.0,
    trim_dur: float = 18.0,
    force: bool = False,
) -> dict[str, Any] | None:
    if not force and out_mp4.exists() and out_mp4.stat().st_size > 100_000:
        return {"path": str(out_mp4), "filename": out_mp4.name, "credit": "Existing", "skipped": True}

    tmp_dir = AUDIT_DIR / f"yt_{out_mp4.stem}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    ydl_opts_search = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }
    picked: dict[str, Any] | None = None
    with yt_dlp.YoutubeDL(ydl_opts_search) as ydl:
        for q in queries:
            try:
                info = ydl.extract_info(f"ytsearch10:{q}", download=False)
            except Exception:
                continue
            entries = (info or {}).get("entries") or []
            for ent in entries:
                if not ent:
                    continue
                url = str(ent.get("url") or ent.get("webpage_url") or "")
                if not url.startswith("http"):
                    vid = ent.get("id")
                    if vid:
                        url = f"https://www.youtube.com/watch?v={vid}"
                    else:
                        continue
                title = str(ent.get("title") or "")
                ch = str(ent.get("channel") or ent.get("uploader") or "")
                dur = float(ent.get("duration") or 0)
                blob = f"{title} {ch}".lower()
                if any(bad in blob for bad in NOISY_YT_CHANNEL_OR_TITLE):
                    continue
                if dur and (dur < 20 or dur > 210):
                    continue
                picked = {"url": url, "title": title, "channel": ch or "YouTube", "duration": dur}
                break
            if picked:
                break

    if not picked:
        console.print(f"[yellow]Không tìm thấy video YouTube phù hợp cho {out_mp4.name}[/yellow]")
        return None

    raw_tmpl = str(tmp_dir / "raw.%(ext)s")
    ydl_opts_dl = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestvideo[height>=720][height<=1080][ext=mp4]/best[height>=720][height<=1080]",
        "download_ranges": yt_dlp.utils.download_range_func(None, [(float(trim_start), float(trim_start + trim_dur + 2.0))]),
        "force_keyframes_at_cuts": True,
        "outtmpl": raw_tmpl,
        "noplaylist": True,
        "socket_timeout": 20,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts_dl) as ydl:
            ydl.download([picked["url"]])
    except Exception as exc:
        console.print(f"[yellow]yt-dlp tải thất bại ({picked['url']}): {exc}[/yellow]")
        return None

    dl_files = [p for p in tmp_dir.iterdir() if p.is_file() and p.stem == "raw"]
    if not dl_files:
        return None
    raw_file = dl_files[0]
    dur = _probe_duration(raw_file)
    ss = min(max(2.0, trim_start), max(0.0, dur - trim_dur - 1.0)) if dur > trim_dur + 3 else 0.0
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{ss:.2f}", "-i", str(raw_file), "-t", f"{trim_dur:.2f}",
            "-an", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p",
            str(out_mp4),
        ],
        capture_output=True,
        check=True,
    )
    shutil.rmtree(tmp_dir, ignore_errors=True)
    console.print(f"[green]✔ {out_mp4.name}[/green] <- {picked['title']} ({picked['channel']})")
    return {
        "path": str(out_mp4),
        "filename": out_mp4.name,
        "source_title": picked["title"],
        "source_url": picked["url"],
        "credit": f"YouTube / {picked['channel']}",
    }


def build_broll_audit_sheet(broll_dir: Path, out_sheet: Path, filter_stems: set[str] | None = None) -> Path:
    items: list[tuple[str, Image.Image]] = []
    tmp_fr = AUDIT_DIR / "_vid_frames"
    tmp_fr.mkdir(parents=True, exist_ok=True)

    for p in sorted(broll_dir.iterdir()):
        if not p.is_file():
            continue
        if filter_stems is not None and p.stem not in filter_stems:
            continue
        ext = p.suffix.lower()
        if ext in (".jpg", ".jpeg", ".png", ".webp"):
            with Image.open(p) as im:
                items.append((f"{p.name} ({im.width}x{im.height})", im.convert("RGB")))
        elif ext in (".mp4", ".mov", ".mkv", ".webm"):
            dur = _probe_duration(p)
            for idx, frac in enumerate((0.25, 0.72), 1):
                ts = max(0.3, min(max(0.3, dur - 0.3), dur * frac))
                fr = tmp_fr / f"{p.stem}_f{idx}.jpg"
                subprocess.run(
                    ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{ts:.2f}", "-i", str(p), "-frames:v", "1", str(fr)],
                    capture_output=True,
                    check=True,
                )
                with Image.open(fr) as im:
                    items.append((f"{p.name} @{ts:.1f}s ({im.width}x{im.height})", im.convert("RGB")))

    if not items:
        raise RuntimeError(f"Không có ảnh/video nào trong {broll_dir}")

    cols = 3
    rows = (len(items) + cols - 1) // cols
    cw, ch = 560, 315
    sheet = Image.new("RGB", (cols * cw, rows * ch), (13, 17, 23))
    draw = ImageDraw.Draw(sheet)
    font = _load_bvp_font("bold", 17)

    for idx, (label, im) in enumerate(items):
        cx = (idx % cols) * cw
        cy = (idx // cols) * ch
        resized = im.resize((cw, ch), Image.Resampling.LANCZOS)
        sheet.paste(resized, (cx, cy))
        draw.rectangle([cx + 6, cy + 6, cx + cw - 12, cy + 36], fill=(13, 17, 23))
        draw.text((cx + 12, cy + 10), label[:58], font=font, fill=(56, 189, 248))

    out_sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_sheet, "JPEG", quality=92)
    return out_sheet


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch & audit real B-roll/images for Act 1+")
    parser.add_argument("--force", action="store_true", help="Re-download existing files")
    parser.add_argument("--skip-yt", action="store_true", help="Skip YouTube video search")
    parser.add_argument("--acts26", action="store_true", help="Fetch & audit only Acts 2-6 real imagery")
    args = parser.parse_args()

    BROLL_DIR.mkdir(parents=True, exist_ok=True)
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    credits_file = BROLL_DIR / "credits.json"
    credits_map: dict[str, Any] = {}
    if credits_file.exists():
        try:
            credits_map = json.loads(credits_file.read_text(encoding="utf-8"))
        except Exception:
            credits_map = {}

    photo_specs: list[dict[str, Any]] = [
        {
            "stem": "s02_thailand_plant",
            "queries": [
                "automobile assembly line",
                "car assembly factory",
                "Toyota factory Thailand",
                "industrial robot welding car",
            ],
            "prefer": ("assembly", "factory", "plant", "robot", "manufacturing", "production"),
            "avoid": ("191", "192", "193", "194", "195", "model t", "museum", "antique", "toy"),
            "desc": "Dây chuyền robot lắp ráp ô tô công nghiệp",
        },
        {
            "stem": "s02_proton_malaysia",
            "queries": [
                "Proton Saga Malaysia sedan",
                "Proton X70 Malaysia",
            ],
            "prefer": ("proton", "malaysia"),
            "avoid": ("scooter", "bus"),
            "desc": "Ô tô thương hiệu Proton tại Malaysia",
        },
        {
            "stem": "s03_vinaxuki_factory",
            "queries": [
                "Vinaxuki",
                "Vinaxuki truck",
            ],
            "prefer": ("vinaxuki", "truck", "hanoi"),
            "avoid": ("scooter",),
            "desc": "Tư liệu xe Vinaxuki tại Việt Nam",
        },
        {
            "stem": "s03_vinaxuki_detail",
            "queries": [
                "abandoned industrial factory interior workshop",
                "abandoned car factory hall machinery",
                "abandoned steel factory workshop",
                "closed industrial warehouse interior",
            ],
            "prefer": ("abandoned", "factory", "workshop", "industrial", "machinery", "hall"),
            "avoid": ("188", "189", "190", "book", "archive", "etching", "engraving", "illustration", "palace", "church", "hotel", "house", "villa", "school"),
            "desc": "Nhà xưởng công nghiệp cơ khí cũ đóng cửa",
        },
        {
            "stem": "s03_vinfast_street_still",
            "queries": [
                "VinFast VF 8",
                "VinFast VF e34",
                "VinFast Lux A2.0",
            ],
            "prefer": ("vinfast", "vf"),
            "avoid": ("scooter", "evo200", "klara", "bus"),
            "desc": "Xe ô tô điện VinFast ngoài phố",
        },
        {
            "stem": "s03_vinfast_street_alt",
            "queries": [
                "VinFast VF e34 Hanoi",
                "VinFast VF 9",
                "VinFast VF 5",
                "Xanh SM VinFast",
            ],
            "prefer": ("vinfast", "vf", "hanoi", "vietnam", "taxi", "xanh"),
            "avoid": ("scooter", "evo200", "klara"),
            "desc": "Xe điện VinFast / Xanh SM trên đường phố Việt Nam",
        },
        {
            "stem": "s03_auto_industry_bg",
            "queries": [
                "BMW robotic welding assembly line",
                "Tesla assembly line robots",
                "Volkswagen assembly line factory",
                "robotic arm car manufacturing",
            ],
            "prefer": ("robot", "welding", "tesla", "bmw", "volkswagen", "assembly"),
            "avoid": ("packard", "193", "194", "195", "196", "vintage", "classic", "convertible", "antique", "gliwice", "morgan"),
            "desc": "Ngành công nghiệp sản xuất ô tô hiện đại",
        },
        {
            "stem": "s03_vietnam_city_night",
            "queries": [
                "Ho Chi Minh City skyline night",
                "Saigon night view",
                "Hanoi skyline night",
                "Landmark 81 night",
            ],
            "prefer": ("night", "skyline", "ho chi minh", "saigon", "hanoi", "landmark"),
            "avoid": ("daytime", "noon", "map"),
            "desc": "Đô thị Việt Nam về đêm",
        },
    ]

    acts26_specs: list[dict[str, Any]] = [
        {
            "stem": "s04_truck_vietnam",
            "queries": [
                "commercial delivery truck Vietnam highway",
                "light truck Vietnam transport",
                "Hyundai Porter truck",
                "Isuzu light truck Asia street",
            ],
            "prefer": ("truck", "vietnam", "transport", "cargo", "isuzu", "hyundai"),
            "avoid": ("188", "189", "190", "antique", "toy", "model", "crash", "wreck"),
            "desc": "Xe tải nhẹ vận tải hàng hóa trên đường bộ",
        },
        {
            "stem": "s05_steel_foundry",
            "queries": [
                "automotive stamping press factory",
                "steel foundry molten metal factory",
                "hydraulic press automotive plant",
                "metal stamping industrial machine",
            ],
            "prefer": ("stamping", "press", "foundry", "steel", "factory", "molten", "industrial"),
            "avoid": ("188", "189", "190", "book", "archive", "etching", "engraving", "sculpture"),
            "desc": "Lò luyện kim & máy dập công nghiệp sản xuất ô tô",
        },
        {
            "stem": "s06_melinh_abandoned",
            "queries": [
                "rusty abandoned machinery industrial",
                "abandoned car manufacturing plant equipment",
                "derelict steel factory machinery",
                "rusted industrial factory machines",
            ],
            "prefer": ("rust", "abandoned", "machinery", "industrial", "factory", "derelict"),
            "avoid": ("188", "189", "190", "book", "office", "desk", "church", "palace", "tractor"),
            "desc": "Nhà xưởng và dây chuyền máy móc cũ hoen gỉ đóng cửa",
        },
        {
            "stem": "s08_car_showroom",
            "queries": [
                "modern car dealership showroom",
                "automobile showroom cars interior",
                "Toyota dealership showroom",
            ],
            "prefer": ("showroom", "dealership", "car", "interior", "toyota", "auto"),
            "avoid": ("193", "194", "195", "196", "vintage", "museum", "antique"),
            "desc": "Showroom đại lý trưng bày ô tô hiện đại",
        },
        {
            "stem": "s10_family_car_budget",
            "queries": [
                "car dealership customer showroom",
                "sedan family car parked city Vietnam",
                "family looking at car dealership",
                "Toyota Vios Vietnam street",
            ],
            "prefer": ("car", "vietnam", "sedan", "showroom", "dealership", "street", "family"),
            "avoid": ("193", "194", "195", "crash", "wreck", "museum", "scooter"),
            "desc": "Khách hàng & xe ô tô phổ thông phục vụ gia đình",
        },
        {
            "stem": "s12_ev_charging",
            "queries": [
                "electric car charging station",
                "EV fast charger plugged in car",
                "electric vehicle charging cable",
            ],
            "prefer": ("charging", "electric", "ev", "charger", "station"),
            "avoid": ("scooter", "bicycle", "bus", "diagram", "sign"),
            "desc": "Trạm sạc nhanh ô tô điện hiện đại",
        },
        {
            "stem": "s14_china_ev_byd",
            "queries": [
                "BYD Atto 3 electric car",
                "BYD Seal electric car",
                "MG4 EV electric car",
                "Chery Omoda car",
            ],
            "prefer": ("byd", "atto", "seal", "mg4", "omoda", "chery", "electric"),
            "avoid": ("bus", "scooter", "logo", "badge"),
            "desc": "Ô tô điện Trung Quốc (BYD / MG / Chery)",
        },
        {
            "stem": "s15_auto_factory_eu_jp",
            "queries": [
                "Honda automobile factory assembly",
                "Nissan factory assembly line",
                "Toyota manufacturing plant assembly",
                "Mercedes car factory robotics",
            ],
            "prefer": ("honda", "nissan", "toyota", "mercedes", "assembly", "factory", "plant", "robot"),
            "avoid": ("193", "194", "195", "196", "vintage", "museum", "gliwice", "wolfsburg"),
            "desc": "Dây chuyền nhà máy ô tô Châu Âu / Nhật Bản",
        },
    ]

    active_specs = acts26_specs if args.acts26 else (photo_specs + acts26_specs)

    with httpx.Client(headers=HEADERS, follow_redirects=True) as client:
        for ps in active_specs:
            stem = ps["stem"]
            cands = search_commons_candidates(
                client,
                ps["queries"],
                limit=16,
                prefer_tokens=ps["prefer"],
                avoid_tokens=ps["avoid"],
            )
            res = download_commons_image(client, cands, BROLL_DIR / stem, force=args.force)
            if res and not res.get("skipped"):
                credits_map[stem] = {
                    "filename": res["filename"],
                    "description": ps["desc"],
                    "credit": res["credit"],
                    "source_url": res["source_url"],
                    "source_title": res["source_title"],
                }
            elif res and stem not in credits_map:
                credits_map[stem] = {
                    "filename": Path(res["path"]).name,
                    "description": ps["desc"],
                    "credit": "Wikimedia Commons",
                }
            elif not res:
                console.print(f"[red]⚠ Không tải được ảnh Wikimedia cho {stem}[/red]")
            time.sleep(0.2)

    if not args.acts26 and not args.skip_yt:
        yt_res = fetch_clean_youtube_broll(
            queries=[
                "VinFast VF8 driving street b-roll",
                "Xanh SM VinFast taxi driving Vietnam street",
                "VinFast VF9 driving road",
            ],
            out_mp4=BROLL_DIR / "s03_vinfast_street.mp4",
            trim_start=12.0,
            trim_dur=18.0,
            force=args.force,
        )
        if yt_res and not yt_res.get("skipped"):
            credits_map["s03_vinfast_street"] = {
                "filename": "s03_vinfast_street.mp4",
                "description": "Footage xe điện VinFast ngoài đường",
                "credit": yt_res["credit"],
                "source_url": yt_res["source_url"],
                "source_title": yt_res["source_title"],
            }

    # Ensure s03_vinfast_factory_still.jpg exists from s03_vinfast_factory.mp4 if available
    vf_fact_mp4 = BROLL_DIR / "s03_vinfast_factory.mp4"
    vf_fact_still = BROLL_DIR / "s03_vinfast_factory_still.jpg"
    if vf_fact_mp4.exists() and not vf_fact_still.exists():
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", "4.5", "-i", str(vf_fact_mp4), "-frames:v", "1", str(vf_fact_still)],
            capture_output=True,
            check=True,
        )
        credits_map["s03_vinfast_factory_still"] = {
            **credits_map.get("s03_vinfast_factory", {"credit": "YouTube / Kyle Field"}),
            "filename": "s03_vinfast_factory_still.jpg",
        }

    # Ensure s03_vinfast_street resolves cleanly even if video download didn't succeed
    if not (BROLL_DIR / "s03_vinfast_street.mp4").exists() and (BROLL_DIR / "s03_vinfast_street_alt.jpg").exists():
        shutil.copy2(BROLL_DIR / "s03_vinfast_street_alt.jpg", BROLL_DIR / "s03_vinfast_street.jpg")
        if "s03_vinfast_street_alt" in credits_map:
            credits_map["s03_vinfast_street"] = {
                **credits_map["s03_vinfast_street_alt"],
                "filename": "s03_vinfast_street.jpg",
            }
    elif not (BROLL_DIR / "s03_vinfast_street.mp4").exists() and (BROLL_DIR / "s03_vinfast_street_still.jpg").exists():
        shutil.copy2(BROLL_DIR / "s03_vinfast_street_still.jpg", BROLL_DIR / "s03_vinfast_street.jpg")
        if "s03_vinfast_street_still" in credits_map:
            credits_map["s03_vinfast_street"] = {
                **credits_map["s03_vinfast_street_still"],
                "filename": "s03_vinfast_street.jpg",
            }

    credits_file.write_text(json.dumps(credits_map, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.acts26:
        acts26_sheet = AUDIT_SHEET.parent / "broll_audit_acts26.jpg"
        stems_26 = {ps["stem"] for ps in acts26_specs}
        sheet = build_broll_audit_sheet(BROLL_DIR, acts26_sheet, filter_stems=stems_26)
    else:
        sheet = build_broll_audit_sheet(BROLL_DIR, AUDIT_SHEET)
    console.print(f"\n[bold green]✔ Hoàn tất săn tư liệu & tạo bảng kiểm duyệt:[/bold green] {sheet}")
    console.print(f"[cyan]Credits JSON:[/cyan] {credits_file}")


if __name__ == "__main__":
    main()
