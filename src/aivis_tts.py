"""
AivisSpeech local TTS client (`aivis_tts.py`)
=============================================

AivisSpeech Engine (Style-Bert-VITS2 based, natural Japanese) runs locally and exposes a
VOICEVOX-compatible HTTP API, default `http://127.0.0.1:10101`:

  GET  /version, GET /speakers
  POST /audio_query?text=...&speaker=<style_id>   -> AudioQuery JSON
  POST /synthesis?speaker=<style_id>  (body: AudioQuery) -> WAV bytes

Used by `video_builder.py` when `voice_and_style.tts_engine == "aivis"`. Synthesis runs one
sentence at a time (see `ja_editorial.split_ja_for_pauses`), so subtitle cues are built per
sentence and split by character share (AivisSpeech does not return reliable mora timings).

Channel config (`voice_and_style.aivis`):
  {"base_url": "http://127.0.0.1:10101", "speaker": "<speaker name or style id>", "style": "ノーマル",
   "speed_scale": 0.92, "intonation_scale": 1.0, "tempo_dynamics_scale": 1.0,
   "pitch_scale": 0.0, "volume_scale": 1.0}
Check each voice model's licence on AivisHub before commercial (YouTube) use.

Kanji readings: `sync_user_dict()` pushes word-level entries of `config/pronunciation_ja.json` into the
engine's user dictionary (`/user_dict_word`), so the TTS text keeps its Kanji (natural BERT intonation)
while the reading is forced. Phrase-level entries (punctuation/digits) stay as kana replacements.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_BASE_URL = "http://127.0.0.1:10101"
USER_DICT_PRIORITY = 8

_KANA_ONLY_RE = re.compile(r"^[ぁ-ゖァ-ヺー]+$")
_DICT_BAD_CHARS = set(" 　、。・，,.!?！？%％()（）「」『』\"'")


def hira_to_kata(s: str) -> str:
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s or "")


def is_user_dict_eligible(surface: str, reading: str) -> bool:
    """A single word (no punctuation/space, ≤ 24 chars) whose reading is pure kana."""
    s, r = (surface or "").strip(), (reading or "").strip()
    if not s or not r or len(s) > 24 or any(c in _DICT_BAD_CHARS for c in s):
        return False
    return bool(_KANA_ONLY_RE.match(r))


def _surface_key(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip()


class AivisSpeechError(RuntimeError):
    pass


class AivisSpeechClient:
    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        speaker: str | int = "",
        style: str = "",
        speed_scale: float = 1.0,
        intonation_scale: float = 1.0,
        tempo_dynamics_scale: float = 1.0,
        pitch_scale: float = 0.0,
        volume_scale: float = 1.0,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.speaker = speaker
        self.style = style
        self.speed_scale = float(speed_scale)
        self.intonation_scale = float(intonation_scale)
        self.tempo_dynamics_scale = float(tempo_dynamics_scale)
        self.pitch_scale = float(pitch_scale)
        self.volume_scale = float(volume_scale)
        self.timeout = float(timeout)
        self._style_id: int | None = None
        self._style_label = ""
        # Filled by sync_user_dict(): surfaces whose reading the engine dictionary now enforces.
        self.dict_surfaces: frozenset[str] = frozenset()
        self.user_dict_fp = ""

    @classmethod
    def from_config(cls, cfg: dict[str, Any] | None) -> "AivisSpeechClient":
        c = cfg or {}
        return cls(
            base_url=str(c.get("base_url") or DEFAULT_BASE_URL),
            speaker=c.get("speaker") if c.get("speaker") is not None else "",
            style=str(c.get("style") or ""),
            speed_scale=float(c.get("speed_scale", 1.0)),
            intonation_scale=float(c.get("intonation_scale", 1.0)),
            tempo_dynamics_scale=float(c.get("tempo_dynamics_scale", 1.0)),
            pitch_scale=float(c.get("pitch_scale", 0.0)),
            volume_scale=float(c.get("volume_scale", 1.0)),
            timeout=float(c.get("timeout_sec", 120.0)),
        )

    # -- HTTP ---------------------------------------------------------------
    def _request(self, method: str, path: str, params: dict[str, Any] | None = None, body: Any = None) -> bytes:
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = None
        headers = {"Accept": "*/*"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            raise AivisSpeechError(f"AivisSpeech {method} {path} -> HTTP {e.code}: {detail}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise AivisSpeechError(
                f"Không kết nối được AivisSpeech Engine tại {self.base_url} ({e}). "
                "Hãy mở ứng dụng AivisSpeech (hoặc AivisSpeech Engine) trước khi dựng."
            ) from e

    def version(self) -> str:
        return json.loads(self._request("GET", "/version").decode("utf-8"))

    def speakers(self) -> list[dict[str, Any]]:
        return json.loads(self._request("GET", "/speakers").decode("utf-8"))

    # -- Voice selection ----------------------------------------------------
    def resolve_style_id(self, speakers_cache: list[dict[str, Any]] | None = None) -> int:
        if self._style_id is not None:
            return self._style_id
        spk = self.speaker
        if isinstance(spk, int) or (isinstance(spk, str) and spk.strip().isdigit()):
            # Fail-fast: ensure engine is reachable before locking a numeric style_id
            self.version()
            self._style_id = int(spk)
            self._style_label = f"style_id={self._style_id}"
            return self._style_id
        name = str(spk or "").strip()
        if not name:
            raise AivisSpeechError("Chưa cấu hình `voice_and_style.aivis.speaker` (tên giọng hoặc style id).")
        all_spk = speakers_cache if speakers_cache is not None else self.speakers()
        match = next((s for s in all_spk if str(s.get("name") or "").strip() == name), None)
        if match is None:
            avail = ", ".join(str(s.get("name")) for s in all_spk) or "(chưa cài model nào)"
            raise AivisSpeechError(f"Không tìm thấy giọng AivisSpeech `{name}`. Có sẵn: {avail}")
        styles = [st for st in (match.get("styles") or []) if isinstance(st, dict)]
        if not styles:
            raise AivisSpeechError(f"Giọng `{name}` không có style nào.")
        want = (self.style or "").strip()
        st = next((x for x in styles if str(x.get("name") or "") == want), None) if want else None
        if st is None and want:
            avail = ", ".join(str(x.get("name")) for x in styles)
            raise AivisSpeechError(f"Giọng `{name}` không có style `{want}`. Có sẵn: {avail}")
        st = st or next((x for x in styles if str(x.get("name") or "") == "ノーマル"), styles[0])
        self._style_id = int(st["id"])
        self._style_label = f"{name}/{st.get('name')}"
        return self._style_id

    def signature(self) -> dict[str, Any]:
        """Stable cache key: voice identity + synthesis scales (not the URL)."""
        return {
            "engine": "aivis_v1",
            "speaker": str(self.speaker),
            "style": self.style,
            "speed": round(self.speed_scale, 3),
            "intonation": round(self.intonation_scale, 3),
            "tempo_dynamics": round(self.tempo_dynamics_scale, 3),
            "pitch": round(self.pitch_scale, 3),
            "volume": round(self.volume_scale, 3),
            "user_dict": self.user_dict_fp,
        }

    # -- User dictionary ----------------------------------------------------
    def user_dict(self) -> dict[str, dict[str, Any]]:
        return json.loads(self._request("GET", "/user_dict").decode("utf-8"))

    def _estimate_accent(self, kata: str) -> int:
        """Accent type the engine itself predicts for the bare reading (0 = flat when ambiguous)."""
        aps = self.audio_query(kata).get("accent_phrases") or []
        if len(aps) == 1:
            acc = int(aps[0].get("accent") or 0)
            n = len(aps[0].get("moras") or [])
            return acc if 0 <= acc <= n else 0
        return 0

    def sync_user_dict(self, entries: dict[str, str], *, priority: int = USER_DICT_PRIORITY) -> dict[str, Any]:
        """
        Add/update word-level `{surface: reading}` entries in the engine user dictionary.
        Words the user added by hand are never deleted; an entry is only rewritten when its
        pronunciation differs from ours. Returns a report and sets `dict_surfaces` / `user_dict_fp`.
        """
        eligible = {s.strip(): hira_to_kata(r.strip()) for s, r in entries.items() if is_user_dict_eligible(s, r)}
        existing: dict[str, tuple[str, dict[str, Any]]] = {}
        prons: set[str] = set()
        for uuid, w in self.user_dict().items():
            if isinstance(w, dict):
                existing[_surface_key(str(w.get("surface") or ""))] = (uuid, w)
                prons.add(str(w.get("pronunciation") or ""))
        report: dict[str, Any] = {"eligible": len(eligible), "added": [], "updated": [], "kept": 0, "errors": []}
        synced: dict[str, str] = {}
        for surface, kata in sorted(eligible.items()):
            hit = existing.get(_surface_key(surface))
            # The engine stores Latin surfaces as their English katakana (BIS -> ビス, REIT -> ライト),
            # so a Latin word is matched by its pronunciation instead.
            latin = bool(re.search(r"[A-Za-z]", _surface_key(surface)))
            if (hit and str(hit[1].get("pronunciation") or "") == kata) or (not hit and latin and kata in prons):
                report["kept"] += 1
                synced[surface] = kata
                continue
            try:
                params = {
                    "surface": surface,
                    "pronunciation": kata,
                    "accent_type": self._estimate_accent(kata),
                    "word_type": "COMMON_NOUN",  # enum name; the API docs show 普通名詞 but reject it
                    "priority": int(priority),
                }
                if hit:
                    self._request("PUT", f"/user_dict_word/{hit[0]}", params=params)
                    report["updated"].append(surface)
                else:
                    self._request("POST", "/user_dict_word", params=params)
                    report["added"].append(surface)
                synced[surface] = kata
            except AivisSpeechError as e:
                report["errors"].append(f"{surface}: {e}")
        self.dict_surfaces = frozenset(synced)
        self.user_dict_fp = (
            hashlib.sha256(json.dumps(synced, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
            if synced
            else ""
        )
        return report

    # -- Synthesis ----------------------------------------------------------
    def audio_query(self, text: str) -> dict[str, Any]:
        style_id = self.resolve_style_id()
        return json.loads(
            self._request("POST", "/audio_query", params={"text": text, "speaker": style_id}).decode("utf-8")
        )

    def reading(self, text: str) -> str:
        """Katakana reading the engine will speak, accent phrases joined by `/`."""
        aps = self.audio_query(text).get("accent_phrases") or []
        return "/".join("".join(str(m.get("text") or "") for m in (ap.get("moras") or [])) for ap in aps)

    def synthesize_wav(self, text: str) -> bytes:
        style_id = self.resolve_style_id()
        query = self.audio_query(text)
        query["speedScale"] = self.speed_scale
        query["intonationScale"] = self.intonation_scale
        query["pitchScale"] = self.pitch_scale
        query["volumeScale"] = self.volume_scale
        if "tempoDynamicsScale" in query or self.tempo_dynamics_scale != 1.0:
            query["tempoDynamicsScale"] = self.tempo_dynamics_scale
        query["prePhonemeLength"] = 0.05
        query["postPhonemeLength"] = 0.05
        query["outputStereo"] = False
        wav = self._request("POST", "/synthesis", params={"speaker": style_id}, body=query)
        if not wav.startswith(b"RIFF"):
            raise AivisSpeechError("AivisSpeech /synthesis không trả về WAV.")
        return wav


_CUE_BREAK_RE = re.compile(r"(?<=[、，,])")


def proportional_cues(text: str, duration: float, max_chars: int = 24) -> list[dict[str, Any]]:
    """
    Split one synthesized sentence into telop cues (≤ `max_chars`, preferring `、` breaks)
    and spread `duration` over them by character share.
    """
    t = (text or "").strip()
    if not t or duration <= 0:
        return []
    chunks: list[str] = []
    cur = ""
    for piece in _CUE_BREAK_RE.split(t):
        if not piece:
            continue
        if cur and len(cur) + len(piece) > max_chars:
            chunks.append(cur)
            cur = ""
        while len(piece) > max_chars:
            chunks.append(piece[:max_chars])
            piece = piece[max_chars:]
        cur += piece
    if cur:
        chunks.append(cur)
    total = sum(len(c) for c in chunks) or 1
    cues: list[dict[str, Any]] = []
    pos = 0.0
    for c in chunks:
        dur = duration * len(c) / total
        cues.append({"start": round(pos, 3), "end": round(pos + dur, 3), "text": c})
        pos += dur
    return cues


_EDGE_BCP47_RE = re.compile(r"^[a-z]{2,3}-[A-Z]{2}-.+Neural$", re.IGNORECASE)


def is_edge_voice_spec(spec: dict[str, Any] | None) -> bool:
    """True when a role voice spec targets Microsoft Edge-TTS Neural instead of local AivisSpeech."""
    if not isinstance(spec, dict) or not spec:
        return False
    if str(spec.get("engine") or "").strip().lower() == "edge":
        return True
    cand = str(spec.get("voice") or spec.get("speaker") or "").strip()
    return bool(_EDGE_BCP47_RE.match(cand))


def normalize_voice_spec(spec: Any) -> dict[str, Any]:
    """Normalize a voice spec (`"TANAKA"`, `"まお/からかい"`, `"ja-JP-NanamiNeural"`, or `{speaker, style, ...}`) into a dict."""
    if isinstance(spec, int):
        return {"speaker": spec}
    if isinstance(spec, str):
        raw = spec.strip()
        if not raw:
            return {}
        if _EDGE_BCP47_RE.match(raw):
            return {"engine": "edge", "voice": raw, "speaker": raw}
        if "/" in raw and not raw.isdigit():
            spk, st = raw.split("/", 1)
            return {"speaker": spk.strip(), "style": st.strip()}
        return {"speaker": int(raw) if raw.isdigit() else raw}
    if isinstance(spec, dict):
        out: dict[str, Any] = {}
        for k in (
            "engine",
            "speaker",
            "voice",
            "style",
            "speed_scale",
            "intonation_scale",
            "tempo_dynamics_scale",
            "pitch_scale",
            "volume_scale",
            "rate",
            "pitch",
        ):
            if spec.get(k) is not None and spec.get(k) != "":
                out[k] = spec[k]
        if "speaker" not in out and "voice" in out:
            out["speaker"] = out["voice"]
        if is_edge_voice_spec(out):
            out["engine"] = "edge"
            out.setdefault("voice", str(out["speaker"]))
        return out
    return {}


def extract_plan_voice_cast(plan_or_pkg: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """
    Collect character/narrator voice cast declarations from `characters[].voice` / `aivis_voice`,
    `narrator_voice`, and top-level `voice_cast`. Returns `{role_id: normalized_spec}` (empty if single-voice).
    """
    p = plan_or_pkg or {}
    cast: dict[str, dict[str, Any]] = {}
    for ch in p.get("characters") or []:
        if not isinstance(ch, dict):
            continue
        cid = str(ch.get("id") or "").strip()
        raw_v = ch.get("voice") if ch.get("voice") is not None else ch.get("aivis_voice")
        norm_v = normalize_voice_spec(raw_v)
        if cid and norm_v:
            cast[cid] = norm_v
    if p.get("narrator_voice") is not None:
        nv = normalize_voice_spec(p.get("narrator_voice"))
        if nv:
            cast["narrator"] = nv
    vc = p.get("voice_cast")
    if isinstance(vc, dict):
        for role_id, raw_spec in vc.items():
            rk = str(role_id or "").strip()
            norm_v = normalize_voice_spec(raw_spec)
            if rk and norm_v:
                cast[rk] = {**cast.get(rk, {}), **norm_v}
    return cast


class AivisVoiceCast:
    """
    Multi-character AivisSpeech dispatcher for role-based story audio (`narrator` + `char_*` roles).
    Shares a single `/speakers` lookup and user dictionary fingerprint across all cast voices.
    """

    def __init__(
        self,
        base_cfg: dict[str, Any],
        role_specs: dict[str, dict[str, Any]],
        *,
        narrator_client: AivisSpeechClient | None = None,
    ) -> None:
        self.base_cfg = dict(base_cfg or {})
        self.role_specs = {str(k): dict(v) for k, v in (role_specs or {}).items() if v}
        narr_cfg = {**self.base_cfg, **self.role_specs.get("narrator", {})}
        if "narrator" in self.role_specs and "style" not in self.role_specs["narrator"]:
            # If narrator overrides speaker without specifying style, don't carry over another speaker's style
            if str(self.role_specs["narrator"].get("speaker", "")) != str(self.base_cfg.get("speaker", "")):
                narr_cfg["style"] = ""
        self.narrator_client = (
            AivisSpeechClient.from_config(narr_cfg)
            if ("narrator" in self.role_specs or narrator_client is None)
            else narrator_client
        )
        self._clients: dict[tuple[str, str], AivisSpeechClient] = {("narrator", ""): self.narrator_client}
        self._speakers_cache: list[dict[str, Any]] | None = None

    @classmethod
    def from_plan(
        cls,
        base_cfg: dict[str, Any],
        plan: dict[str, Any] | None,
        *,
        narrator_client: AivisSpeechClient | None = None,
    ) -> "AivisVoiceCast | None":
        specs = extract_plan_voice_cast(plan)
        if not specs:
            return None
        return cls(base_cfg, specs, narrator_client=narrator_client)

    def _build_role_cfg(self, role: str, style_override: str = "") -> dict[str, Any]:
        spec = self.role_specs.get(role) or {}
        cfg = dict(self.base_cfg)
        if spec:
            if "speaker" in spec and str(spec["speaker"]) != str(self.base_cfg.get("speaker", "")) and "style" not in spec:
                cfg["style"] = ""
            cfg.update(spec)
        if style_override:
            cfg["style"] = style_override
        return cfg

    def is_edge_role(self, role: str) -> bool:
        rk = str(role or "narrator").strip() or "narrator"
        return is_edge_voice_spec(self.role_specs.get(rk))

    def edge_spec_for(self, role: str) -> dict[str, Any] | None:
        rk = str(role or "narrator").strip() or "narrator"
        spec = self.role_specs.get(rk)
        if not is_edge_voice_spec(spec):
            return None
        v = str(spec.get("voice") or spec.get("speaker") or "").strip()
        return {
            "engine": "edge_v1",
            "voice": v,
            "rate": str(spec.get("rate") or "-6%"),
            "pitch": str(spec.get("pitch") or "+0Hz"),
        }

    def client_for(self, role: str = "narrator", style_override: str = "") -> AivisSpeechClient | None:
        rk = (str(role or "narrator").strip() or "narrator")
        if self.is_edge_role(rk):
            return None
        st = str(style_override or "").strip()
        if rk not in self.role_specs and rk != "narrator":
            rk = "narrator"
        key = (rk, st)
        if key in self._clients:
            return self._clients[key]
        c = AivisSpeechClient.from_config(self._build_role_cfg(rk, st))
        c.dict_surfaces = self.narrator_client.dict_surfaces
        c.user_dict_fp = self.narrator_client.user_dict_fp
        c.resolve_style_id(speakers_cache=self._speakers_cache)
        self._clients[key] = c
        return c

    def resolve_all(self) -> None:
        try:
            self._speakers_cache = self.narrator_client.speakers()
        except AivisSpeechError:
            self._speakers_cache = None
        self.narrator_client.resolve_style_id(speakers_cache=self._speakers_cache)
        for rk in sorted(self.role_specs):
            if not self.is_edge_role(rk):
                self.client_for(rk)

    def propagate_user_dict(self) -> None:
        for c in self._clients.values():
            c.dict_surfaces = self.narrator_client.dict_surfaces
            c.user_dict_fp = self.narrator_client.user_dict_fp

    def signature(self) -> dict[str, Any]:
        out: dict[str, Any] = {"narrator": self.narrator_client.signature()}
        for rk in sorted(self.role_specs):
            if self.is_edge_role(rk):
                out[rk] = self.edge_spec_for(rk)
            else:
                c = self.client_for(rk)
                if c is not None:
                    out[rk] = c.signature()
        return out

    def summary_labels(self) -> dict[str, str]:
        out = {"narrator": f"{self.narrator_client._style_label} (x{self.narrator_client.speed_scale})"}
        for rk in sorted(self.role_specs):
            if self.is_edge_role(rk):
                es = self.edge_spec_for(rk) or {}
                out[rk] = f"edge:{es.get('voice')} ({es.get('rate')}, {es.get('pitch')})"
            else:
                c = self.client_for(rk)
                if c is not None:
                    out[rk] = f"{c._style_label} (x{c.speed_scale})"
        return out
