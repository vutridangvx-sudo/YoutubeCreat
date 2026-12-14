#!/usr/bin/env python3
"""Zero-dependency YAML configuration loader (with PyYAML fallback if installed)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def _parse_scalar(val: str) -> Any:
    s = val.strip()
    if not s:
        return ""
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    # Strip inline comment when unquoted
    if " #" in s:
        s = s.split(" #", 1)[0].strip()
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "none", "~"):
        return None
    if re.fullmatch(r"[+-]?\d+", s):
        return int(s)
    if re.fullmatch(r"[+-]?\d+\.\d+", s):
        return float(s)
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    return s


def _simple_yaml_load(text: str) -> dict[str, Any]:
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]

    raw_lines = text.splitlines()
    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]

        if stripped.startswith("- "):
            item_str = stripped[2:].strip()
            if isinstance(parent, list):
                parent.append(_parse_scalar(item_str))
            continue

        if ":" not in stripped:
            continue
        key, rest = stripped.split(":", 1)
        key = key.strip().strip('"').strip("'")
        rest = rest.strip()

        if not rest or rest.startswith("#"):
            # Peek next non-empty line to see if list or dict
            child: Any = {}
            idx = raw_lines.index(raw)
            for nxt in raw_lines[idx + 1 :]:
                ns = nxt.strip()
                if not ns or ns.startswith("#"):
                    continue
                if ns.startswith("- "):
                    child = []
                break
            if isinstance(parent, dict):
                parent[key] = child
                stack.append((indent, child))
        else:
            if isinstance(parent, dict):
                parent[key] = _parse_scalar(rest)
    return root


def load_config(path: Path) -> dict[str, Any]:
    p = Path(path).resolve()
    if not p.exists():
        raise FileNotFoundError(f"Config file not found: {p}")
    text = p.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}
    except ImportError:
        return _simple_yaml_load(text)
