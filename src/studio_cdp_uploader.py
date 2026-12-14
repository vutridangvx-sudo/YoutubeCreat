#!/usr/bin/env python3
"""
Playwright CDP & Persistent Channel Browser Automation (`src/studio_cdp_uploader.py`)

Tier-2 Zero-Touch YouTube Studio Publisher for channels without YouTube Data API OAuth tokens
(or when Google's daily API upload quota is exceeded):
  1. Reuses 100% of `youtube_publisher.py`'s safety guards (`prepare_validated_upload_context` +
     `finalize_uploaded_episode_record`), blocking duplicate MP4s, duplicate titles, and wrong-channel
     uploads (`WrongChannelError` / `DuplicateUploadError`) BEFORE touching the browser.
  2. Connects either to a live user browser via CDP (`--cdp-url` / `SVP_CDP_URL`) or launches an
     isolated per-channel persistent Chrome/Brave profile (`data/browser_profiles/<channel_id>/`).
  3. Strictly respects anti-bot & auth boundaries: if Google Sign-In, 2FA, or CAPTCHA appears,
     immediately stops and returns `browser_login_required` (never attempts to bypass challenges).
  4. Automates full Studio upload (`MP4` + `Thumbnail` + `SRT` + `Title` + `Description` + `Tags`
     + `Not Made For Kids` + `Altered Content` + `Scheduled` golden-hour date/time), waits for
     100% upload completion before closing, plus CDP comment replies & Community Post + Poll.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from comment_hub import (  # noqa: E402
    build_reply_suggestions,
    ensure_comment_schema,
    query_viewer_comments,
    validate_outgoing_reply_safety,
)
from youtube_publisher import (  # noqa: E402
    DEFAULT_PUBLISH_DB,
    WrongChannelError,
    build_channels_overview,
    finalize_uploaded_episode_record,
    get_channel_binding,
    get_publish_db,
    load_all_channel_configs,
    log_audit_event,
    prepare_validated_upload_context,
    upsert_channel_binding,
)

BROWSER_PROFILES_DIR = ROOT_DIR / "data" / "browser_profiles"

CHROME_EXE_CANDIDATES = (
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    Path(os.environ.get("LocalAppData", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
)
BRAVE_EXE_CANDIDATES = (
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
    Path(os.environ.get("LocalAppData", "")) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
)

LOGIN_OR_CHALLENGE_URL_TOKENS = (
    "accounts.google.com",
    "servicelogin",
    "/signin",
    "/v3/signin",
    "/challenge",
    "consent.youtube.com",
)


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def channel_profile_dir(channel_id: str) -> Path:
    BROWSER_PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    return BROWSER_PROFILES_DIR / channel_id


def profile_meta_path(channel_id: str) -> Path:
    return channel_profile_dir(channel_id) / "profile_meta.json"


def _read_profile_meta(channel_id: str) -> dict[str, Any]:
    mp = profile_meta_path(channel_id)
    if not mp.is_file():
        return {}
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_profile_meta(channel_id: str, meta: dict[str, Any]) -> None:
    pdir = channel_profile_dir(channel_id)
    pdir.mkdir(parents=True, exist_ok=True)
    existing = _read_profile_meta(channel_id)
    merged = {**existing, **meta, "updated_at": dt.datetime.now().isoformat(timespec="seconds")}
    profile_meta_path(channel_id).write_text(
        json.dumps(merged, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _resolve_browser_executable(chrome_profile_label: str = "") -> str:
    low = (chrome_profile_label or "").lower()
    ordered = (
        (*BRAVE_EXE_CANDIDATES, *CHROME_EXE_CANDIDATES)
        if "brave" in low
        else (*CHROME_EXE_CANDIDATES, *BRAVE_EXE_CANDIDATES)
    )
    for cand in ordered:
        if cand and cand.is_file():
            return str(cand)
    return ""


def _resolve_cdp_url(cdp_url: str = "", chrome_profile_label: str = "") -> str:
    raw = (cdp_url or os.environ.get("SVP_CDP_URL", "")).strip()
    if raw:
        return raw.rstrip("/")
    m_url = re.search(r"https?://(?:127\.0\.0\.1|localhost):\d+", chrome_profile_label or "")
    if m_url:
        return m_url.group(0).rstrip("/")
    m_port = re.search(r"cdp\s*:\s*(\d{4,5})", chrome_profile_label or "", flags=re.IGNORECASE)
    if m_port:
        return f"http://127.0.0.1:{m_port.group(1)}"
    return ""


def _probe_cdp_endpoint(cdp_url: str, timeout_sec: float = 1.0) -> bool:
    if not cdp_url:
        return False
    target = f"{cdp_url.rstrip('/')}/json/version"
    try:
        with urllib.request.urlopen(target, timeout=timeout_sec) as resp:
            return int(getattr(resp, "status", 200)) == 200
    except Exception:
        return False


def _has_initialized_profile_session(channel_id: str) -> bool:
    pdir = channel_profile_dir(channel_id)
    meta = _read_profile_meta(channel_id)
    if meta.get("logged_in"):
        return True
    default_dir = pdir / "Default"
    cookies_file = default_dir / "Network" / "Cookies"
    alt_cookies = default_dir / "Cookies"
    return bool(
        (pdir / "Local State").is_file()
        and (cookies_file.is_file() or alt_cookies.is_file())
    )


def build_login_command(channel_id: str) -> str:
    py_exe = str(ROOT_DIR / ".venv" / "Scripts" / "python.exe")
    return f'& "{py_exe}" "{Path(__file__).resolve()}" login-profile --channel {channel_id}'


def get_channel_browser_auth_status(
    channel_id: str,
    *,
    cdp_url: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Fast non-invasive inspection of per-channel browser profile & live CDP availability."""
    cfgs = load_all_channel_configs()
    cfg = cfgs.get(channel_id) or {}
    con = get_publish_db(db_path)
    try:
        binding = get_channel_binding(con, channel_id, cfg=cfg)
    finally:
        con.close()

    label = str(binding.get("chrome_profile_label") or "")
    eff_cdp = _resolve_cdp_url(cdp_url, label)
    cdp_live = _probe_cdp_endpoint(eff_cdp) if eff_cdp else False
    pdir = channel_profile_dir(channel_id)
    meta = _read_profile_meta(channel_id)
    has_session = _has_initialized_profile_session(channel_id)
    browser_exe = _resolve_browser_executable(label)

    return {
        "channel_id": channel_id,
        "bound_yt_channel_id": str(binding.get("bound_yt_channel_id") or ""),
        "bound_yt_handle": str(binding.get("bound_yt_handle") or ""),
        "chrome_profile_label": label,
        "browser_exe": browser_exe,
        "cdp_url": eff_cdp,
        "cdp_live": cdp_live,
        "profile_dir": str(pdir),
        "has_profile_session": has_session,
        "last_verified_uc_id": str(meta.get("last_verified_uc_id") or ""),
        "last_verified_title": str(meta.get("last_verified_title") or ""),
        "ready_for_cdp_autopilot": bool(cdp_live or has_session),
        "login_cmd": build_login_command(channel_id),
    }


def _detect_login_or_challenge_gate(url: str, page: Any = None) -> dict[str, Any]:
    """Detect Google Login, 2FA, consent, or CAPTCHA walls without ever attempting bypass."""
    low = (url or "").strip().lower()
    for tok in LOGIN_OR_CHALLENGE_URL_TOKENS:
        if tok in low:
            return {"gated": True, "reason": f"login_or_challenge_url:{tok}", "url": url}

    if page is not None:
        try:
            dom_gate = page.evaluate(
                """() => {
                    if (document.querySelector('input[type="password"]')) return 'password_input';
                    if (document.querySelector('iframe[src*="recaptcha"], iframe[src*="challenges"], #captchaimg')) return 'captcha_or_challenge';
                    return '';
                }"""
            )
            if dom_gate:
                return {"gated": True, "reason": f"dom:{dom_gate}", "url": url}
        except Exception:
            pass

    return {"gated": False, "reason": "", "url": url}


def _extract_live_studio_identity(page: Any) -> dict[str, str]:
    """Read active YouTube Studio UC... channel ID & display title directly from the open page."""
    try:
        info = page.evaluate(
            """() => {
                let ucId = '';
                const mPath = (window.location.pathname || '').match(/\\/channel\\/(UC[A-Za-z0-9_-]{20,})/);
                if (mPath) ucId = mPath[1];
                if (!ucId) {
                    const links = document.querySelectorAll('a[href*="/channel/UC"]');
                    for (const a of links) {
                        const m = (a.getAttribute('href') || '').match(/\\/channel\\/(UC[A-Za-z0-9_-]{20,})/);
                        if (m) { ucId = m[1]; break; }
                    }
                }
                let title = '';
                const sels = [
                    'ytcp-navigation-drawer #entity-name',
                    '#entity-name',
                    'ytcp-entity-page-header #entity-name',
                ];
                for (const s of sels) {
                    const el = document.querySelector(s);
                    if (el && (el.textContent || '').trim()) {
                        title = (el.textContent || '').trim();
                        break;
                    }
                }
                return {
                    studio_uc_id: ucId,
                    studio_channel_title: title,
                    studio_url: window.location.href,
                };
            }"""
        )
        if isinstance(info, dict):
            return {
                "studio_uc_id": str(info.get("studio_uc_id") or "").strip(),
                "studio_channel_title": str(info.get("studio_channel_title") or "").strip(),
                "studio_url": str(info.get("studio_url") or "").strip(),
            }
    except Exception:
        pass
    return {"studio_uc_id": "", "studio_channel_title": "", "studio_url": ""}


def verify_and_bind_live_studio_channel(
    con: sqlite3.Connection,
    channel_id: str,
    live_identity: dict[str, str],
    *,
    cfg: dict[str, Any] | None = None,
) -> dict[str, str]:
    """
    Enforce hard channel lock on live YouTube Studio:
      - If `channel_id` already has a `bound_yt_channel_id` and `studio_uc_id` differs -> raise WrongChannelError.
      - If `studio_uc_id` already belongs to another `channel_id` -> raise WrongChannelError.
      - If `channel_id` is unbound and `studio_uc_id` starts with `UC` -> auto-bind it now.
    """
    studio_uc = (live_identity.get("studio_uc_id") or "").strip()
    studio_title = (live_identity.get("studio_channel_title") or "").strip()

    cfgs = load_all_channel_configs()
    ch_cfg = cfg if cfg is not None else cfgs.get(channel_id)
    binding = get_channel_binding(con, channel_id, cfg=ch_cfg)
    expected_uc = (binding.get("bound_yt_channel_id") or "").strip()

    if studio_uc:
        other = con.execute(
            "SELECT channel_id, bound_yt_title FROM channel_bindings WHERE bound_yt_channel_id = ? AND channel_id != ?",
            (studio_uc, channel_id),
        ).fetchone()
        if other:
            log_audit_event(
                con,
                "blocked_wrong_channel_cdp",
                f"Studio UC `{studio_uc}` ({studio_title}) thuộc kênh `{other['channel_id']}`, chặn dùng cho `{channel_id}`!",
                channel_id=channel_id,
            )
            raise WrongChannelError(
                f"⛔ CHẶN ĐĂNG SAI KÊNH (CDP): Tab Studio đang mở là `{studio_title or studio_uc}` ({studio_uc}), "
                f"thuộc về kênh `{other['channel_id']}` — KHÔNG PHẢI kênh `{channel_id}`!"
            )

    if expected_uc:
        if not studio_uc:
            raise WrongChannelError(
                f"⛔ KHÔNG ĐỌC ĐƯỢC MÃ KÊNH `UC...` trên YouTube Studio để đối chiếu với khóa `{expected_uc}` của `{channel_id}`!"
            )
        if studio_uc != expected_uc:
            log_audit_event(
                con,
                "blocked_wrong_channel_cdp",
                f"Kênh `{channel_id}` khóa `{expected_uc}`, nhưng tab Studio là `{studio_uc}` ({studio_title})!",
                channel_id=channel_id,
            )
            raise WrongChannelError(
                f"⛔ CHẶN ĐĂNG SAI KÊNH (CDP): Kênh `{channel_id}` đã khóa cứng `{expected_uc}` "
                f"({binding.get('bound_yt_title')}), nhưng Studio đang mở `{studio_title}` ({studio_uc})!"
            )
    elif studio_uc.startswith("UC") and len(studio_uc) >= 20:
        upsert_channel_binding(
            con,
            channel_id,
            {
                "bound_yt_channel_id": studio_uc,
                "bound_yt_title": studio_title or binding.get("bound_yt_title", ""),
            },
            cfg=ch_cfg,
        )

    return {
        "yt_channel_id": studio_uc or expected_uc,
        "yt_channel_title": studio_title or str(binding.get("bound_yt_title") or channel_id),
    }


class BrowserSessionManager:
    """
    Context manager supporting both:
      - Mode 1: Attach to a live user browser via CDP (`connect_over_cdp`); closes only the opened tab.
      - Mode 2: Launch an isolated persistent profile (`data/browser_profiles/<channel_id>/`) on Chrome/Brave.
    """

    def __init__(
        self,
        channel_id: str,
        *,
        cdp_url: str = "",
        chrome_profile_label: str = "",
        headless: bool = False,
    ) -> None:
        self.channel_id = channel_id
        self.chrome_profile_label = chrome_profile_label
        self.cdp_url = _resolve_cdp_url(cdp_url, chrome_profile_label)
        self.headless = headless
        self._pw_cm: Any = None
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._owns_context = False
        self.mode = ""
        self.browser_exe = ""

    def __enter__(self) -> tuple[Any, str]:
        from playwright.sync_api import sync_playwright

        self._pw_cm = sync_playwright()
        self._pw = self._pw_cm.__enter__()

        if self.cdp_url and _probe_cdp_endpoint(self.cdp_url):
            self.mode = "cdp_attach"
            self._browser = self._pw.chromium.connect_over_cdp(self.cdp_url)
            if self._browser.contexts:
                self._context = self._browser.contexts[0]
            else:
                self._context = self._browser.new_context(viewport={"width": 1440, "height": 920})
            self._page = self._context.new_page()
            self._owns_context = False
            return self._page, self.mode

        self.mode = "persistent_profile"
        pdir = channel_profile_dir(self.channel_id)
        pdir.mkdir(parents=True, exist_ok=True)
        self.browser_exe = _resolve_browser_executable(self.chrome_profile_label)
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(pdir),
            "headless": self.headless,
            "viewport": {"width": 1440, "height": 920},
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        }
        if self.browser_exe:
            launch_kwargs["executable_path"] = self.browser_exe

        self._context = self._pw.chromium.launch_persistent_context(**launch_kwargs)
        self._owns_context = True
        self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
        return self._page, self.mode

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        with contextlib.suppress(Exception):
            if self._owns_context and self._context is not None:
                self._context.close()
            elif not self._owns_context and self._page is not None:
                self._page.close()
        with contextlib.suppress(Exception):
            if self._pw_cm is not None:
                self._pw_cm.__exit__(exc_type, exc, tb)


def _format_schedule_date_candidates(publish_at_raw: str) -> tuple[dt.datetime, list[str], str]:
    """Parse schedule timestamp and return `(dt_obj, date_strings, hh_mm_24h)` in VN time."""
    raw = (publish_at_raw or "").strip().replace(" ", "T")
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(raw)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(dt.timezone(dt.timedelta(hours=7))).replace(tzinfo=None)
    candidates = [
        f"{parsed.day} thg {parsed.month}, {parsed.year}",
        parsed.strftime("%b %d, %Y").replace(" 0", " "),
        parsed.strftime("%Y-%m-%d"),
        parsed.strftime("%d/%m/%Y"),
        parsed.strftime("%d.%m.%Y"),
        parsed.strftime("%Y/%m/%d"),
    ]
    return parsed, candidates, parsed.strftime("%H:%M")


def _extract_video_id_from_dialog(page: Any) -> str:
    try:
        vid = page.evaluate(
            """() => {
                const anchors = document.querySelectorAll(
                    'ytcp-uploads-dialog a[href*="youtu.be/"], ytcp-uploads-dialog a[href*="youtube.com/shorts/"], ytcp-uploads-dialog a[href*="watch?v="], a[href*="youtu.be/"], a[href*="youtube.com/shorts/"]'
                );
                for (const a of anchors) {
                    const href = (a.getAttribute('href') || '').trim();
                    let m = href.match(/youtu\\.be\\/([A-Za-z0-9_-]{11})/);
                    if (m) return m[1];
                    m = href.match(/youtube\\.com\\/shorts\\/([A-Za-z0-9_-]{11})/);
                    if (m) return m[1];
                    m = href.match(/[?&]v=([A-Za-z0-9_-]{11})/);
                    if (m) return m[1];
                }
                const mPath = (window.location.pathname || '').match(/\\/video\\/([A-Za-z0-9_-]{11})\\//);
                return mPath ? mPath[1] : '';
            }"""
        )
        return str(vid or "").strip()
    except Exception:
        return ""


def _fill_studio_textbox(page: Any, selectors: list[str], text: str) -> bool:
    if not text:
        return False
    res = page.evaluate(
        """([sels, value]) => {
            const root = document.querySelector('ytcp-uploads-dialog') || document.querySelector('ytcp-video-metadata-editor') || document;
            let box = null;
            for (const s of sels) {
                for (const el of root.querySelectorAll(s)) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) { box = el; break; }
                }
                if (box) break;
            }
            if (!box) return false;
            box.scrollIntoView({ behavior: 'instant', block: 'center' });
            box.focus();
            const sel = window.getSelection();
            const range = document.createRange();
            range.selectNodeContents(box);
            sel.removeAllRanges();
            sel.addRange(range);
            let inserted = false;
            try {
                inserted = document.execCommand('insertText', false, value);
            } catch (_) {
                inserted = false;
            }
            if (!inserted || (box.innerText || '').trim() !== value.trim()) {
                box.textContent = value;
            }
            box.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, data: value, inputType: 'insertText' }));
            box.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
            box.dispatchEvent(new Event('blur', { bubbles: true, composed: true }));
            return (box.innerText || box.textContent || '').trim().length > 0;
        }""",
        [selectors, text],
    )
    return bool(res)


def _click_visible_selector(page: Any, selectors: list[str], *, inside_dialog: bool = True) -> bool:
    res = page.evaluate(
        """([sels, useDialog]) => {
            const root = (useDialog && document.querySelector('ytcp-uploads-dialog')) || document;
            for (const s of sels) {
                for (const el of root.querySelectorAll(s)) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) {
                        el.scrollIntoView({ behavior: 'instant', block: 'center' });
                        el.click();
                        return true;
                    }
                }
            }
            return false;
        }""",
        [selectors, inside_dialog],
    )
    return bool(res)


def _wait_for_upload_bytes_complete(page: Any, *, timeout_sec: float = 1800.0) -> dict[str, Any]:
    """
    Ensure 100% of the MP4 file bytes finished uploading to YouTube before closing the Studio tab.
    Prevents truncated/aborted uploads when clicking Schedule early!
    """
    deadline = time.monotonic() + max(30.0, timeout_sec)
    last_label = ""
    while time.monotonic() < deadline:
        state = page.evaluate(
            """() => {
                const dlg = document.querySelector('ytcp-uploads-dialog');
                if (!dlg) return { dialog_gone: true, txt: '' };
                const prog = dlg.querySelector('ytcp-video-upload-progress, .progress-label');
                const txt = prog ? (prog.innerText || prog.textContent || '').trim() : '';
                const doneBtn = dlg.querySelector('#done-button');
                const doneDisabled = doneBtn ? (doneBtn.hasAttribute('disabled') || doneBtn.getAttribute('aria-disabled') === 'true') : true;
                return { dialog_gone: false, txt, done_disabled: doneDisabled };
            }"""
        )
        if state.get("dialog_gone"):
            return {"completed": True, "detail": "dialog_closed"}

        txt = str(state.get("txt") or "")
        low = txt.lower()
        last_label = txt
        # Signals that byte transfer reached 100% and YouTube moved to Processing / Checks / Complete
        uploading_pct = re.search(r"(\d{1,3})\s*%", txt)
        if any(
            tok in low
            for tok in (
                "processing",
                "checks complete",
                "check complete",
                "finished processing",
                "đang xử lý",
                "kiểm tra xong",
                "hoàn tất",
                "処理中",
                "チェック完了",
                "przetwarzanie",
                "weryfikacja",
                "verarbeitung",
                "überprüfung",
            )
        ) or (uploading_pct and int(uploading_pct.group(1)) >= 100):
            return {"completed": True, "detail": txt or "100%"}

        time.sleep(2.0)

    return {"completed": False, "detail": last_label or "upload_progress_timeout"}


def login_channel_browser_profile(
    channel_id: str,
    *,
    cdp_url: str = "",
    timeout_sec: int = 300,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """
    Open the channel's isolated Chrome/Brave profile visibly so the user can sign in ONCE.
    Polls until `studio.youtube.com` loads and a valid `UC...` ID is verified, then locks binding.
    """
    cfgs = load_all_channel_configs()
    if channel_id not in cfgs:
        raise ValueError(f"Không tìm thấy kênh `{channel_id}` trong config/channels/*.json.")

    con = get_publish_db(db_path)
    try:
        binding = get_channel_binding(con, channel_id, cfg=cfgs[channel_id])
    finally:
        con.close()

    expected_uc = str(binding.get("bound_yt_channel_id") or "").strip()
    target_url = (
        f"https://studio.youtube.com/channel/{expected_uc}"
        if expected_uc.startswith("UC")
        else "https://studio.youtube.com"
    )

    with BrowserSessionManager(
        channel_id,
        cdp_url=cdp_url,
        chrome_profile_label=str(binding.get("chrome_profile_label") or ""),
        headless=False,
    ) as (page, mode):
        page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
        deadline = time.monotonic() + max(30, int(timeout_sec))
        while time.monotonic() < deadline:
            cur_url = page.url or ""
            gate = _detect_login_or_challenge_gate(cur_url, page)
            if not gate["gated"] and "studio.youtube.com" in cur_url.lower():
                ident = _extract_live_studio_identity(page)
                if ident.get("studio_uc_id", "").startswith("UC"):
                    con = get_publish_db(db_path)
                    try:
                        verified = verify_and_bind_live_studio_channel(
                            con,
                            channel_id,
                            ident,
                            cfg=cfgs[channel_id],
                        )
                    finally:
                        con.close()
                    _write_profile_meta(
                        channel_id,
                        {
                            "logged_in": True,
                            "last_verified_uc_id": verified["yt_channel_id"],
                            "last_verified_title": verified["yt_channel_title"],
                            "mode": mode,
                        },
                    )
                    return {
                        "ok": True,
                        "status": "logged_in",
                        "channel_id": channel_id,
                        "yt_channel_id": verified["yt_channel_id"],
                        "yt_channel_title": verified["yt_channel_title"],
                        "profile_dir": str(channel_profile_dir(channel_id)),
                        "mode": mode,
                    }
            time.sleep(2.0)

    return {
        "ok": False,
        "status": "login_timeout",
        "channel_id": channel_id,
        "profile_dir": str(channel_profile_dir(channel_id)),
        "message": f"Hết thời gian chờ ({timeout_sec}s) mà chưa hoàn tất đăng nhập YouTube Studio cho `{channel_id}`.",
    }


def execute_cdp_studio_upload(
    plan_path: Path,
    *,
    privacy_mode: str = "scheduled",
    publish_at_raw: str = "",
    title_index: int | None = None,
    thumb_name: str = "",
    category_id: str = "",
    contains_synthetic_media: bool | None = None,
    upload_thumbnail: bool = True,
    upload_captions: bool = True,
    force_despite_audit_errors: bool = False,
    allow_reupload: bool = False,
    cdp_url: str = "",
    db_path: Path | None = None,
    headless: bool = False,
) -> dict[str, Any]:
    """
    Zero-touch Playwright CDP / Persistent Profile upload on live YouTube Studio.
    Reuses 100% of `prepare_validated_upload_context` and `finalize_uploaded_episode_record`.
    """
    ctx = prepare_validated_upload_context(
        plan_path,
        privacy_mode=privacy_mode,
        publish_at_raw=publish_at_raw,
        title_index=title_index,
        thumb_name=thumb_name,
        category_id=category_id,
        contains_synthetic_media=contains_synthetic_media,
        force_despite_audit_errors=force_despite_audit_errors,
        allow_reupload=allow_reupload,
        db_path=db_path,
    )
    cid = ctx["channel_id"]
    binding = ctx["binding"]
    vr = ctx["video_resource"]
    snippet = vr["snippet"]
    status_obj = vr["status"]
    mp4_file = ctx["mp4_file"]
    chosen_thumb = ctx["chosen_thumb_path"]
    srt_file = ctx["srt_file"]

    expected_uc = str(binding.get("bound_yt_channel_id") or "").strip()
    upload_url = (
        f"https://studio.youtube.com/channel/{expected_uc}/videos/upload?d=ud"
        if expected_uc.startswith("UC")
        else "https://studio.youtube.com"
    )

    warnings: list[str] = []
    with BrowserSessionManager(
        cid,
        cdp_url=cdp_url,
        chrome_profile_label=str(binding.get("chrome_profile_label") or ""),
        headless=headless,
    ) as (page, mode):
        page.goto(upload_url, wait_until="domcontentloaded", timeout=60000)
        time.sleep(2.5)

        gate = _detect_login_or_challenge_gate(page.url or "", page)
        if gate["gated"]:
            return {
                "ok": False,
                "status": "browser_login_required",
                "channel_id": cid,
                "gate_reason": gate["reason"],
                "profile_dir": str(channel_profile_dir(cid)),
                "login_cmd": build_login_command(cid),
                "message": (
                    f"Kênh `{cid}` chưa đăng nhập trên Chrome/Brave Profile ({gate['reason']}). "
                    f"Chạy 1 lần: {build_login_command(cid)}"
                ),
            }

        live_ident = _extract_live_studio_identity(page)
        con = get_publish_db(db_path)
        try:
            verified_ch = verify_and_bind_live_studio_channel(con, cid, live_ident)
        finally:
            con.close()

        _write_profile_meta(
            cid,
            {
                "logged_in": True,
                "last_verified_uc_id": verified_ch["yt_channel_id"],
                "last_verified_title": verified_ch["yt_channel_title"],
                "mode": mode,
            },
        )

        # Open Upload picker if landing on Studio Dashboard instead of `?d=ud`
        picker = page.locator('ytcp-uploads-file-picker input[type="file"], input[type="file"][name="Filedata"]').first
        if picker.count() == 0:
            _click_visible_selector(page, ["#create-icon", "ytcp-button#create-icon"], inside_dialog=False)
            time.sleep(0.8)
            _click_visible_selector(page, ["#text-item-0", "tp-yt-paper-item#text-item-0"], inside_dialog=False)
            time.sleep(1.0)
            picker = page.locator('ytcp-uploads-file-picker input[type="file"], input[type="file"][name="Filedata"]').first

        picker.wait_for(state="attached", timeout=25000)
        picker.set_input_files(str(mp4_file))

        # Wait for Details editor dialog to render
        page.locator("ytcp-uploads-dialog").wait_for(state="visible", timeout=60000)
        page.locator(
            'ytcp-uploads-dialog #title-textarea #textbox[contenteditable="true"], ytcp-video-title #textbox[contenteditable="true"]'
        ).first.wait_for(state="visible", timeout=45000)
        time.sleep(1.5)

        # Extract video ID generated by Studio
        video_id = ""
        for _ in range(15):
            video_id = _extract_video_id_from_dialog(page)
            if video_id:
                break
            time.sleep(1.0)
        if not video_id:
            raise RuntimeError("Không trích xuất được YouTube Video ID sau khi nạp file MP4 vào Studio.")

        # 1. Fill Title & Description
        ok_title = _fill_studio_textbox(
            page,
            [
                "ytcp-social-suggestions-textbox#title-textarea #textbox[contenteditable='true']",
                "#title-textarea #textbox[contenteditable='true']",
                "ytcp-video-title #textbox[contenteditable='true']",
            ],
            snippet["title"],
        )
        if not ok_title:
            raise RuntimeError("Không điền được ô Tiêu đề trên YouTube Studio.")
        time.sleep(0.4)

        ok_desc = _fill_studio_textbox(
            page,
            [
                "ytcp-social-suggestions-textbox#description-textarea #textbox[contenteditable='true']",
                "#description-textarea #textbox[contenteditable='true']",
                "ytcp-video-description #textbox[contenteditable='true']",
            ],
            snippet["description"],
        )
        if not ok_desc:
            warnings.append("Không điền được ô Mô tả trên Studio.")
        time.sleep(0.4)

        # 2. Upload Custom Thumbnail
        thumb_uploaded = False
        if upload_thumbnail and chosen_thumb is not None:
            try:
                thumb_input = page.locator(
                    "ytcp-uploads-dialog ytcp-thumbnails-compact-editor input#file-loader[type='file'], "
                    "ytcp-uploads-dialog ytcp-video-thumbnail-editor input#file-loader[type='file'], "
                    "ytcp-uploads-dialog input#file-loader[type='file']"
                ).first
                if thumb_input.count() > 0:
                    thumb_input.set_input_files(str(chosen_thumb))
                    thumb_uploaded = True
                    time.sleep(0.8)
                else:
                    warnings.append("Studio chưa mở ô tải Custom Thumbnail (có thể là Short hoặc kênh mới).")
            except Exception as exc:
                warnings.append(f"Gắn Thumbnail qua Studio gặp cảnh báo: {exc}")

        # 3. Made for Kids
        mfk_sel = (
            'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_MFK"]'
            if status_obj.get("selfDeclaredMadeForKids")
            else 'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]'
        )
        _click_visible_selector(page, [mfk_sel])
        time.sleep(0.3)

        # 4. Expand Show More -> Altered Content + Tags
        _click_visible_selector(page, ["ytcp-video-metadata-editor #toggle-button", "ytcp-button#toggle-button", "#toggle-button"])
        time.sleep(0.6)

        synth_sel = (
            'tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_YES"]'
            if status_obj.get("containsSyntheticMedia")
            else 'tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_NO"]'
        )
        _click_visible_selector(page, [synth_sel])
        time.sleep(0.3)

        tags_list = snippet.get("tags") or []
        if tags_list:
            tags_csv = ", ".join(tags_list) + ","
            page.evaluate(
                """(csv) => {
                    const dlg = document.querySelector('ytcp-uploads-dialog') || document;
                    const clearBtn = dlg.querySelector('#tags-container #clear-button, ytcp-chip-bar #clear-button');
                    if (clearBtn) clearBtn.click();
                    const inp = dlg.querySelector('ytcp-form-input-container#tags-container input#text-input, #tags-container input#text-input');
                    if (!inp) return false;
                    inp.scrollIntoView({ behavior: 'instant', block: 'center' });
                    inp.focus();
                    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
                    if (setter) setter.call(inp, csv); else inp.value = csv;
                    inp.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, data: csv }));
                    inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, composed: true }));
                    inp.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
                    inp.blur();
                    return true;
                }""",
                tags_csv,
            )
            time.sleep(0.4)

        # 5. Optional SRT upload on Step 2 (Video Elements)
        srt_uploaded = False
        if upload_captions and srt_file is not None:
            try:
                _click_visible_selector(page, ["#step-badge-1", 'ytcp-stepper [step-index="1"]'])
                time.sleep(0.8)
                sub_btn = page.locator("ytcp-uploads-dialog #subtitles-button, ytcp-uploads-dialog #add-translations-button").first
                if sub_btn.count() > 0 and sub_btn.is_enabled():
                    sub_btn.click()
                    time.sleep(0.8)
                    upload_file_opt = page.locator(
                        "ytcp-uploads-subtitles-dialog #upload-file-option, ytcp-captions-upload-dialog #upload-file-option"
                    ).first
                    if upload_file_opt.count() > 0:
                        upload_file_opt.click()
                        time.sleep(0.4)
                    srt_input = page.locator("input[type='file'][accept*='.srt'], ytcp-captions-upload-dialog input[type='file']").first
                    if srt_input.count() > 0:
                        srt_input.set_input_files(str(srt_file))
                        time.sleep(1.0)
                        _click_visible_selector(page, ["#publish-button", "ytcp-captions-upload-dialog #save-button", "#done-button"])
                        srt_uploaded = True
                        time.sleep(0.6)
            except Exception as exc:
                warnings.append(f"Gắn phụ đề SRT qua Studio chưa thực hiện được (có thể bổ sung sau): {exc}")

        # 6. Jump to Step 4 (Visibility)
        jumped = _click_visible_selector(page, ["#step-badge-3", 'ytcp-stepper [step-index="3"]'])
        if not jumped:
            for _ in range(3):
                if _click_visible_selector(page, ["#next-button"]):
                    time.sleep(0.7)
        else:
            time.sleep(0.8)

        mode_low = (privacy_mode or "scheduled").strip().lower()
        sched_str = ""
        if mode_low == "scheduled":
            sched_str = publish_at_raw or status_obj.get("publishAt", "")
            _dt_obj, date_cands, hh_mm = _format_schedule_date_candidates(sched_str)
            _click_visible_selector(
                page,
                [
                    "ytcp-video-visibility-select #second-container-expand-button",
                    "#second-container-expand-button",
                    'tp-yt-paper-radio-button[name="SCHEDULE"]',
                    "#schedule-radio-button",
                ],
            )
            time.sleep(0.6)
            # Uncheck Premiere if accidentally active
            page.evaluate(
                """() => {
                    const dlg = document.querySelector('ytcp-uploads-dialog') || document;
                    const chk = dlg.querySelector('ytcp-checkbox-lit#enable-premiere-checkbox');
                    if (chk && (chk.hasAttribute('checked') || chk.getAttribute('aria-checked') === 'true')) {
                        chk.click();
                    }
                }"""
            )
            # Set Date via datepicker input if present
            _click_visible_selector(page, ["ytcp-visibility-scheduler ytcp-date-picker #datepicker-trigger", "ytcp-visibility-scheduler #datepicker-trigger"])
            time.sleep(0.4)
            date_inp = page.locator("ytcp-date-picker tp-yt-paper-input input, ytcp-date-picker input").first
            if date_inp.count() > 0:
                date_inp.fill(date_cands[0])
                date_inp.press("Enter")
                time.sleep(0.4)
            # Set Time (24h VN local clock)
            page.evaluate(
                """(tVal) => {
                    const dlg = document.querySelector('ytcp-uploads-dialog') || document;
                    const tInp = dlg.querySelector('ytcp-visibility-scheduler ytcp-datetime-picker #time-of-day-container input')
                        || dlg.querySelector('ytcp-visibility-scheduler #time-of-day-container input')
                        || dlg.querySelector('ytcp-visibility-scheduler tp-yt-paper-input input');
                    if (!tInp) return false;
                    tInp.focus();
                    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
                    if (setter) setter.call(tInp, tVal); else tInp.value = tVal;
                    tInp.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, data: tVal }));
                    tInp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, composed: true }));
                    tInp.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
                    tInp.blur();
                    return true;
                }""",
                hh_mm,
            )
            time.sleep(0.5)
        else:
            vis_name = {"private": "PRIVATE", "unlisted": "UNLISTED", "public": "PUBLIC"}.get(mode_low, "PRIVATE")
            _click_visible_selector(page, [f'tp-yt-paper-radio-button[name="{vis_name}"]'])
            time.sleep(0.4)

        # 7. Wait for 100% MP4 byte transfer BEFORE final save/close!
        up_wait = _wait_for_upload_bytes_complete(page, timeout_sec=1800.0)
        if not up_wait.get("completed"):
            raise RuntimeError(f"Quá thời gian chờ tải MP4 lên YouTube Studio ({up_wait.get('detail')}).")

        # Click Done / Save / Schedule
        _click_visible_selector(page, ["ytcp-uploads-dialog #done-button", "#done-button"])
        time.sleep(2.0)

        # Close still-processing or share confirmation dialog cleanly if shown
        _click_visible_selector(
            page,
            [
                "ytcp-uploads-still-processing-dialog #close-button",
                "ytcp-video-share-dialog #close-button",
            ],
            inside_dialog=False,
        )
        time.sleep(1.0)

    fin = finalize_uploaded_episode_record(
        context=ctx,
        video_id=video_id,
        live_yt_channel_id=verified_ch["yt_channel_id"],
        live_yt_channel_title=verified_ch["yt_channel_title"],
        privacy_mode=privacy_mode,
        scheduled_publish_at=status_obj.get("publishAt", "") or publish_at_raw,
        thumb_uploaded=thumb_uploaded,
        srt_uploaded=srt_uploaded,
        warnings=warnings,
        upload_method="playwright_cdp",
        db_path=db_path,
    )
    return {
        "ok": True,
        "status": "uploaded",
        "upload_method": "playwright_cdp",
        "browser_mode": mode,
        "episode_key": ctx["episode_key"],
        "channel_id": cid,
        "yt_channel_id": fin["yt_channel_id"],
        "yt_channel_title": fin["yt_channel_title"],
        "youtube_video_id": fin["youtube_video_id"],
        "youtube_url": fin["youtube_url"],
        "studio_url": fin["studio_url"],
        "publish_status": fin["publish_status"],
        "thumbnail": {"uploaded": thumb_uploaded},
        "captions": {"uploaded": srt_uploaded},
        "warnings": warnings,
        "message": (
            f"Playwright CDP đã tự động tải lên & {fin['publish_status']} trên `{fin['yt_channel_title']}`: "
            f"{fin['youtube_url']}"
        ),
    }


def reply_studio_comments_cdp(
    channel_id: str,
    *,
    max_replies: int = 5,
    cdp_url: str = "",
    db_path: Path | None = None,
    headless: bool = False,
) -> dict[str, Any]:
    """Automatically reply to `needs_reply` viewer comments via YouTube Studio Inbox (0 API)."""
    cfgs = load_all_channel_configs()
    if channel_id not in cfgs:
        raise ValueError(f"Không tìm thấy kênh `{channel_id}`.")
    cfg = cfgs[channel_id]
    c_lang = str(cfg.get("language") or cfg.get("target_market") or "vi")
    ch_langs = {cid: str(c.get("language") or c.get("target_market") or "vi") for cid, c in cfgs.items()}

    con = get_publish_db(db_path)
    try:
        ensure_comment_schema(con)
        binding = get_channel_binding(con, channel_id, cfg=cfg)
        pending = query_viewer_comments(
            con,
            channel_id=channel_id,
            reply_status_filter="needs_reply",
            channel_langs=ch_langs,
            limit=max(1, int(max_replies) * 2),
        )
    finally:
        con.close()

    candidates: list[tuple[dict[str, Any], str]] = []
    for cm in pending:
        if cm.get("intent_category") == "spam_or_toxic":
            continue
        sugs = cm.get("reply_suggestions") or build_reply_suggestions(
            channel_id=channel_id,
            language=c_lang,
            intent_category=str(cm.get("intent_category") or "praise"),
            author=str(cm.get("author") or ""),
        )
        if not sugs:
            continue
        reply_txt = str(sugs[0].get("reply_text") or "").strip()
        if not reply_txt or validate_outgoing_reply_safety(reply_txt, c_lang):
            continue
        candidates.append((cm, reply_txt))
        if len(candidates) >= max_replies:
            break

    if not candidates:
        return {"ok": True, "channel_id": channel_id, "replied_count": 0, "replied": [], "message": "Không có bình luận cần trả lời."}

    expected_uc = str(binding.get("bound_yt_channel_id") or "").strip()
    inbox_url = (
        f"https://studio.youtube.com/channel/{expected_uc}/comments/inbox"
        if expected_uc.startswith("UC")
        else "https://studio.youtube.com/comments"
    )

    replied: list[dict[str, Any]] = []
    with BrowserSessionManager(
        channel_id,
        cdp_url=cdp_url,
        chrome_profile_label=str(binding.get("chrome_profile_label") or ""),
        headless=headless,
    ) as (page, mode):
        page.goto(inbox_url, wait_until="domcontentloaded", timeout=60000)
        time.sleep(3.0)
        gate = _detect_login_or_challenge_gate(page.url or "", page)
        if gate["gated"]:
            return {
                "ok": False,
                "status": "browser_login_required",
                "channel_id": channel_id,
                "login_cmd": build_login_command(channel_id),
                "replied_count": 0,
                "replied": [],
            }

        live_ident = _extract_live_studio_identity(page)
        con = get_publish_db(db_path)
        try:
            verify_and_bind_live_studio_channel(con, channel_id, live_ident, cfg=cfg)
        finally:
            con.close()

        for cm, reply_txt in candidates:
            orig_prefix = str(cm.get("text_original") or "").strip()[:48]
            if not orig_prefix:
                continue
            submitted = page.evaluate(
                """([snippet, replyText]) => {
                    const cards = document.querySelectorAll('ytcp-comment-thread, ytcp-comment');
                    for (const card of cards) {
                        const contentEl = card.querySelector('#content-text, yt-formatted-string#content-text');
                        const txt = contentEl ? (contentEl.innerText || contentEl.textContent || '').trim() : '';
                        if (!txt || !txt.includes(snippet)) continue;
                        const replyBtn = card.querySelector('#reply-button, ytcp-button#reply-button');
                        if (!replyBtn) continue;
                        replyBtn.click();
                        return true;
                    }
                    return false;
                }""",
                [orig_prefix, reply_txt],
            )
            if not submitted:
                continue
            time.sleep(0.7)
            filled = page.evaluate(
                """(replyText) => {
                    const sels = [
                        'ytcp-comment-reply #textarea',
                        'ytcp-commentbox textarea#textarea',
                        'tp-yt-iron-autogrow-textarea textarea#textarea',
                        'ytcp-comment-reply [contenteditable="true"]',
                        '#contenteditable-root[contenteditable="true"]',
                    ];
                    let inp = null;
                    for (const s of sels) {
                        for (const el of document.querySelectorAll(s)) {
                            const r = el.getBoundingClientRect();
                            if (r.width > 0 && r.height > 0) { inp = el; break; }
                        }
                        if (inp) break;
                    }
                    if (!inp) return false;
                    inp.focus();
                    if (inp.tagName && inp.tagName.toLowerCase() === 'textarea') {
                        const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
                        if (setter) setter.call(inp, replyText); else inp.value = replyText;
                        inp.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, data: replyText }));
                    } else {
                        inp.textContent = replyText;
                        inp.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, data: replyText }));
                    }
                    const submitBtn = document.querySelector('ytcp-comment-reply #submit-button, ytcp-commentbox #submit-button');
                    if (!submitBtn) return false;
                    submitBtn.click();
                    return true;
                }""",
                reply_txt,
            )
            if not filled:
                continue
            time.sleep(1.5)
            now_iso = dt.datetime.now().isoformat(timespec="seconds")
            con = get_publish_db(db_path)
            try:
                con.execute(
                    """
                    UPDATE viewer_comments
                    SET reply_status = 'replied',
                        our_reply_text = ?,
                        replied_at = ?,
                        updated_at = ?
                    WHERE comment_id = ?
                    """,
                    (reply_txt, now_iso, now_iso, cm["comment_id"]),
                )
                con.commit()
            finally:
                con.close()
            replied.append(
                {
                    "channel_id": channel_id,
                    "comment_id": cm["comment_id"],
                    "author": cm.get("author", ""),
                    "reply_text": reply_txt,
                    "method": f"playwright_cdp:{mode}",
                }
            )

    return {
        "ok": True,
        "channel_id": channel_id,
        "replied_count": len(replied),
        "replied": replied,
    }


def post_community_update_cdp(
    plan_path: Path,
    *,
    cdp_url: str = "",
    db_path: Path | None = None,
    headless: bool = False,
) -> dict[str, Any]:
    """Publish Companion Community Post + Poll (<= 65 chars/option) via YouTube Posts UI."""
    from engagement_copilot import _extract_or_synthesize_posts
    from youtube_publisher import build_publish_payload

    cfgs = load_all_channel_configs()
    con = get_publish_db(db_path)
    try:
        payload = build_publish_payload(plan_path.resolve(), db_con=con)
        cid = payload["channel_id"]
        dna = cfgs.get(cid) or {}
        binding = get_channel_binding(con, cid, cfg=dna)
    finally:
        con.close()

    pack = _extract_or_synthesize_posts(payload, dna)
    post_text = str(pack.get("youtube_community_text") or "").strip()
    poll = pack.get("youtube_community_poll") or {}
    poll_options = [str(opt).strip()[:65] for opt in (poll.get("options") or []) if str(opt).strip()]
    if not post_text:
        raise ValueError(f"Không có nội dung Community Post cho `{payload['episode_key']}`.")

    handle = str(binding.get("bound_yt_handle") or dna.get("brand_tag") or "").strip()
    if handle and not handle.startswith("@"):
        handle = f"@{handle}"
    expected_uc = str(binding.get("bound_yt_channel_id") or "").strip()
    posts_url = (
        f"https://studio.youtube.com/channel/{expected_uc}/content/posts"
        if expected_uc.startswith("UC")
        else (f"https://www.youtube.com/{handle}/posts" if handle else "https://studio.youtube.com")
    )

    with BrowserSessionManager(
        cid,
        cdp_url=cdp_url,
        chrome_profile_label=str(binding.get("chrome_profile_label") or ""),
        headless=headless,
    ) as (page, mode):
        page.goto(posts_url, wait_until="domcontentloaded", timeout=60000)
        time.sleep(2.5)
        gate = _detect_login_or_challenge_gate(page.url or "", page)
        if gate["gated"]:
            return {
                "ok": False,
                "status": "browser_login_required",
                "channel_id": cid,
                "login_cmd": build_login_command(cid),
            }

        # Open Post composer on Studio Posts or YouTube Posts
        _click_visible_selector(page, ["ytcp-button#create-post-button", "#create-post-button", "ytd-backstage-post-thread-renderer #placeholder-area"], inside_dialog=False)
        time.sleep(1.0)
        ok_txt = _fill_studio_textbox(
            page,
            [
                "ytcp-post-composer #contenteditable-root[contenteditable='true']",
                "ytd-backstage-post-dialog-renderer #contenteditable-root[contenteditable='true']",
                "#contenteditable-root[contenteditable='true']",
            ],
            post_text,
        )
        if not ok_txt:
            raise RuntimeError("Không mở được hộp soạn Bài đăng Cộng đồng trên YouTube.")

        if len(poll_options) >= 2:
            _click_visible_selector(page, ["#poll-button", "button[aria-label*='Poll']", "button[aria-label*='Thăm dò']"], inside_dialog=False)
            time.sleep(0.5)
            page.evaluate(
                """(opts) => {
                    const inputs = Array.from(document.querySelectorAll('ytd-poll-renderer input, ytcp-poll-editor input')).filter(el => {
                        const r = el.getBoundingClientRect();
                        return r.width > 0 && r.height > 0;
                    });
                    opts.forEach((txt, idx) => {
                        if (!inputs[idx]) return;
                        inputs[idx].focus();
                        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
                        if (setter) setter.call(inputs[idx], txt); else inputs[idx].value = txt;
                        inputs[idx].dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, data: txt }));
                    });
                }""",
                poll_options[:4],
            )
            time.sleep(0.5)

        _click_visible_selector(page, ["#submit-button", "#post-button", "ytcp-button#post-button"], inside_dialog=False)
        time.sleep(2.0)

    return {
        "ok": True,
        "status": "posted",
        "channel_id": cid,
        "episode_key": payload["episode_key"],
        "mode": mode,
        "poll_options_count": len(poll_options),
        "posts_url": posts_url,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Playwright CDP & Persistent Browser Studio Automation")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("status", help="Show per-channel OAuth + Browser Profile / CDP readiness")
    p_st.add_argument("--channel", default="")
    p_st.add_argument("--cdp-url", default="")
    p_st.add_argument("--json", action="store_true")

    p_lg = sub.add_parser("login-profile", help="Open isolated channel Chrome/Brave profile for 1-time manual Studio sign-in")
    p_lg.add_argument("--channel", required=True)
    p_lg.add_argument("--cdp-url", default="")
    p_lg.add_argument("--timeout-sec", type=int, default=300)
    p_lg.add_argument("--json", action="store_true")

    p_up = sub.add_parser("upload", help="Upload MP4 + Thumb + SRT + Schedule via Playwright CDP / Persistent Profile")
    p_up.add_argument("--plan", required=True)
    p_up.add_argument("--privacy", choices=["scheduled", "private", "unlisted", "public"], default="scheduled")
    p_up.add_argument("--publish-at", default="")
    p_up.add_argument("--cdp-url", default="")
    p_up.add_argument("--no-thumbnail", action="store_true")
    p_up.add_argument("--no-captions", action="store_true")
    p_up.add_argument("--allow-reupload", action="store_true")
    p_up.add_argument("--json", action="store_true")

    p_rc = sub.add_parser("reply-comments", help="Auto-reply pending comments via YouTube Studio Inbox (0 API)")
    p_rc.add_argument("--channel", required=True)
    p_rc.add_argument("--max-replies", type=int, default=5)
    p_rc.add_argument("--cdp-url", default="")
    p_rc.add_argument("--json", action="store_true")

    p_cp = sub.add_parser("community-post", help="Publish Companion Community Post + Poll via YouTube Posts UI")
    p_cp.add_argument("--plan", required=True)
    p_cp.add_argument("--cdp-url", default="")
    p_cp.add_argument("--json", action="store_true")
    return p


def main() -> int:
    _configure_utf8_stdio()
    args = build_parser().parse_args()

    if args.cmd == "status":
        con = get_publish_db()
        try:
            overview = build_channels_overview(con)
        finally:
            con.close()
        rows = []
        for ch in overview:
            cid = ch["channel_id"]
            if args.channel and cid != args.channel:
                continue
            b_st = get_channel_browser_auth_status(cid, cdp_url=args.cdp_url)
            oa = ch.get("oauth") or {}
            rows.append(
                {
                    "channel_id": cid,
                    "operational_status": (ch.get("binding") or {}).get("operational_status", "active"),
                    "oauth_authorized": bool(oa.get("authorized")),
                    "bound_yt_channel_id": b_st["bound_yt_channel_id"],
                    "ready_for_cdp_autopilot": b_st["ready_for_cdp_autopilot"],
                    "cdp_live": b_st["cdp_live"],
                    "has_profile_session": b_st["has_profile_session"],
                    "profile_dir": b_st["profile_dir"],
                    "tier": "tier1_oauth_api" if oa.get("authorized") else ("tier2_playwright_cdp" if b_st["ready_for_cdp_autopilot"] else "awaiting_1x_login"),
                }
            )
        if args.json:
            print(json.dumps({"channels": rows}, ensure_ascii=False, indent=2))
        else:
            for r in rows:
                print(
                    f"{r['channel_id']:22s} | {r['tier']:21s} | OAuth={r['oauth_authorized']} | "
                    f"CDP={r['ready_for_cdp_autopilot']} | UC={r['bound_yt_channel_id'] or '-'}"
                )
        return 0

    if args.cmd == "login-profile":
        res = login_channel_browser_profile(
            args.channel,
            cdp_url=args.cdp_url,
            timeout_sec=args.timeout_sec,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "upload":
        res = execute_cdp_studio_upload(
            Path(args.plan).resolve(),
            privacy_mode=args.privacy,
            publish_at_raw=args.publish_at,
            upload_thumbnail=not args.no_thumbnail,
            upload_captions=not args.no_captions,
            allow_reupload=args.allow_reupload,
            cdp_url=args.cdp_url,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "reply-comments":
        res = reply_studio_comments_cdp(
            args.channel,
            max_replies=args.max_replies,
            cdp_url=args.cdp_url,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "community-post":
        res = post_community_update_cdp(
            Path(args.plan).resolve(),
            cdp_url=args.cdp_url,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
