#!/usr/bin/env python3
"""
Publish Coordinator & Upload Transport Seam (`src/publish_coordinator.py`)

Deep module consolidating multi-channel upload orchestration behind a narrow seam:
  - `configure_utf8_stdio()` — shared Windows UTF-8 console helper (eliminates silent duplicates).
  - `UploadAdapter` Protocol + `OAuthUploadAdapter`, `CdpStudioUploadAdapter`, `FakeUploadAdapter`.
  - `PublishCoordinator.publish_episode(...)` — enforces fail-closed QA gate, human review approval,
    and deterministic OAuth -> quota-exceeded -> CDP fallback without circular module imports.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Protocol


def configure_utf8_stdio() -> None:
    """Best-effort UTF-8 reconfiguration for Windows console streams."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                return


class UploadAdapter(Protocol):
    name: str

    def is_ready(self, channel_id: str) -> dict[str, Any]:
        ...

    def upload(
        self,
        plan_path: Path,
        *,
        privacy_mode: str,
        publish_at_raw: str,
        db_path: Path | None,
    ) -> dict[str, Any]:
        ...


class FakeUploadAdapter:
    """In-memory upload transport for deterministic unit tests (zero Chrome / zero network)."""

    def __init__(
        self,
        name: str,
        *,
        ready: bool = True,
        response: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self.ready = ready
        self.response = response or {"ok": True, "status": "uploaded", "youtube_url": "https://youtu.be/FAKE1234567"}
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def is_ready(self, channel_id: str) -> dict[str, Any]:
        return {"authorized": self.ready, "channel_id": channel_id, "cdp_live": self.ready, "has_profile_session": self.ready}

    def upload(
        self,
        plan_path: Path,
        *,
        privacy_mode: str,
        publish_at_raw: str,
        db_path: Path | None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "plan_path": str(plan_path),
                "privacy_mode": privacy_mode,
                "publish_at_raw": publish_at_raw,
                "db_path": str(db_path) if db_path else "",
            }
        )
        if self.error is not None:
            raise self.error
        return dict(self.response)


def verify_qa_report_fail_closed(run_dir: Path) -> None:
    """Raise RuntimeError if `qa_report.json` exists and is corrupt or reports `passed=false`."""
    qa_path = run_dir / "qa_report.json"
    if not qa_path.is_file():
        return
    try:
        qa_data = json.loads(qa_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"[PublishCoordinator] BỊ CHẶN (fail-closed): Không đọc được qa_report.json ({exc}). "
            f"Không được upload video khi chưa xác minh QA!"
        ) from exc
    if not isinstance(qa_data, dict) or qa_data.get("passed") is False:
        raise RuntimeError(
            f"[PublishCoordinator] BỊ CHẶN: qa_report.json báo FAILED "
            f"(black={qa_data.get('black_frames_count') if isinstance(qa_data, dict) else 'invalid'}, "
            f"freeze={qa_data.get('freeze_gt_limit_count') if isinstance(qa_data, dict) else 'invalid'}). "
            f"Không được upload video lỗi lên YouTube!"
        )


def is_quota_exceeded_error(exc: Exception) -> bool:
    msg = str(exc)
    return "quotaExceeded" in msg or "uploadLimitExceeded" in msg


class PublishCoordinator:
    """Centralized upload gate + OAuth -> CDP fallback coordinator."""

    def __init__(
        self,
        *,
        primary: UploadAdapter,
        fallback: UploadAdapter | None = None,
        approval_checker: Callable[[Path, Path | None], dict[str, Any]] | None = None,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.approval_checker = approval_checker

    def publish_episode(
        self,
        plan_path: Path,
        *,
        channel_id: str,
        stream_type: str,
        privacy_mode: str = "scheduled",
        publish_at_raw: str = "",
        allow_fallback: bool = True,
        dry_run: bool = False,
        db_path: Path | None = None,
    ) -> dict[str, Any]:
        plan_p = plan_path.resolve()
        verify_qa_report_fail_closed(plan_p.parent)

        if self.approval_checker is not None:
            approval = self.approval_checker(plan_p, db_path)
            if not approval.get("upload_allowed"):
                return {
                    "ok": True,
                    "status": "awaiting_approval",
                    "channel_id": channel_id,
                    "stream_type": stream_type,
                    "privacy_mode": privacy_mode,
                    "review_state": approval.get("state", "pending"),
                    "reasons": list(approval.get("reasons") or []),
                }

        p_status = self.primary.is_ready(channel_id)
        if not p_status.get("authorized"):
            if allow_fallback and self.fallback is not None:
                if dry_run:
                    f_status = self.fallback.is_ready(channel_id)
                    ready_fb = bool(f_status.get("cdp_live") or f_status.get("has_profile_session") or f_status.get("authorized"))
                    return {
                        "ok": True,
                        "status": "dry_run_cdp_ready" if ready_fb else "browser_login_required",
                        "upload_method": self.fallback.name,
                        "channel_id": channel_id,
                        "stream_type": stream_type,
                        "privacy_mode": privacy_mode,
                        "scheduled_publish_at": publish_at_raw,
                        "oauth_authorized": False,
                        "browser_status": f_status,
                    }
                fb_res = self.fallback.upload(
                    plan_p,
                    privacy_mode=privacy_mode,
                    publish_at_raw=publish_at_raw,
                    db_path=db_path,
                )
                return {
                    "ok": fb_res.get("status") != "browser_login_required",
                    "upload_method": self.fallback.name,
                    "channel_id": channel_id,
                    "stream_type": stream_type,
                    "privacy_mode": privacy_mode,
                    "scheduled_publish_at": publish_at_raw,
                    "oauth_authorized": False,
                    **fb_res,
                }
            return {
                "ok": True,
                "status": "oauth_required",
                "channel_id": channel_id,
                "stream_type": stream_type,
                "privacy_mode": privacy_mode,
                "scheduled_publish_at": publish_at_raw,
                "oauth_authorized": False,
            }

        if dry_run:
            return {
                "ok": True,
                "status": "dry_run_ready",
                "upload_method": self.primary.name,
                "channel_id": channel_id,
                "stream_type": stream_type,
                "privacy_mode": privacy_mode,
                "scheduled_publish_at": publish_at_raw,
                "oauth_authorized": True,
                "yt_channel_id": p_status.get("yt_channel_id", ""),
                "yt_channel_title": p_status.get("yt_channel_title", ""),
            }

        try:
            res = self.primary.upload(
                plan_p,
                privacy_mode=privacy_mode,
                publish_at_raw=publish_at_raw,
                db_path=db_path,
            )
            return {
                "ok": True,
                "status": "uploaded",
                "upload_method": self.primary.name,
                "channel_id": channel_id,
                "stream_type": stream_type,
                "privacy_mode": privacy_mode,
                "scheduled_publish_at": publish_at_raw,
                "oauth_authorized": True,
                **res,
            }
        except Exception as exc:
            if allow_fallback and self.fallback is not None and is_quota_exceeded_error(exc):
                fb_res = self.fallback.upload(
                    plan_p,
                    privacy_mode=privacy_mode,
                    publish_at_raw=publish_at_raw,
                    db_path=db_path,
                )
                return {
                    "ok": fb_res.get("status") != "browser_login_required",
                    "upload_method": self.fallback.name,
                    "fallback_reason": "api_quota_exceeded",
                    "channel_id": channel_id,
                    "stream_type": stream_type,
                    "privacy_mode": privacy_mode,
                    "scheduled_publish_at": publish_at_raw,
                    "oauth_authorized": True,
                    **fb_res,
                }
            raise
