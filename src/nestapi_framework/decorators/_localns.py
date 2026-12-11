from __future__ import annotations

import sys
from typing import Any

LOCALNS_METADATA_KEY = "__nestapi_localns__"


def capture_localns(target: Any) -> None:
    """If `target` is defined inside a function (`<locals>`), snapshot enclosing `f_locals`
    so `typing.get_type_hints` resolves PEP 563 postponed annotations cleanly.
    """
    qualname: str = getattr(target, "__qualname__", "")
    if "<locals>" not in qualname:
        return

    merged: dict[str, Any] = {}
    frames: list[Any] = []
    frame: Any = sys._getframe(1)
    while frame is not None:
        mod_name: str = frame.f_globals.get("__name__", "")
        if not mod_name.startswith("nestapi_framework.decorators"):
            frames.append(frame)
            if frame.f_code.co_name == "<module>":
                break
        frame = frame.f_back

    # Outer-to-inner so inner local definitions shadow outer ones
    for f in reversed(frames):
        if f.f_code.co_name != "<module>":
            merged.update(f.f_locals)

    if merged:
        setattr(target, LOCALNS_METADATA_KEY, merged)


def get_captured_localns(*targets: Any) -> dict[str, Any]:
    """Merge captured local namespaces from one or more decorated classes/callables."""
    combined: dict[str, Any] = {}
    for t in targets:
        if t is None:
            continue
        ns: dict[str, Any] | None = getattr(t, LOCALNS_METADATA_KEY, None)
        if ns:
            combined.update(ns)
    return combined
