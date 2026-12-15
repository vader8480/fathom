"""LED wall devices (SPEC §4.3.8): validation of ``device.led_wall``.

An LED wall is one device whose ``count`` is ``columns × rows`` panels, so the bill of materials
(:func:`fathom.bom.bom`) lists every panel with no special case. ``led_wall.panel`` holds only the
specs the user entered; nothing is looked up or assumed. The editor and the pixel map live in
``fathom/static/js/ledwall-core.js``, whose limits mirror the ones here.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

MAX_SIDE = 200
MAX_PANEL_PX = 4096
MAX_CANVAS_PX = 65535

#: (key, integer?, maximum); every value must be positive when set
PANEL_NUMBERS: Tuple[Tuple[str, bool, float], ...] = (
    ("px_w", True, MAX_PANEL_PX), ("px_h", True, MAX_PANEL_PX),
    ("width_mm", False, 10000), ("height_mm", False, 10000),
    ("power_max_w", False, 100000), ("power_typ_w", False, 100000), ("weight_kg", False, 10000),
)
PANEL_STRINGS = ("model", "manufacturer")
CANVAS_NUMBERS: Tuple[Tuple[str, int], ...] = (("width", 1), ("height", 1), ("x", 0), ("y", 0))

Problem = Dict[str, Any]


def _prob(level: str, code: str, ref: str, path: str, message: str) -> Problem:
    return {"level": level, "code": code, "ref": ref, "path": path, "message": message}


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_int(v: Any) -> bool:
    return _is_num(v) and float(v) == int(v)


def panel_count(wall: Any) -> Optional[int]:
    """``columns × rows`` for a well-formed wall, else ``None``."""
    if not isinstance(wall, dict):
        return None
    c, r = wall.get("columns"), wall.get("rows")
    if _is_int(c) and _is_int(r) and 1 <= c <= MAX_SIDE and 1 <= r <= MAX_SIDE:
        return int(c) * int(r)
    return None


def led_wall_problems(dev: Dict[str, Any], ref: str) -> List[Problem]:
    """``bad_type`` errors for a malformed ``led_wall`` and the warning ``led_wall_count_mismatch``
    when ``count`` is not ``columns × rows`` (the BOM counts ``count``)."""
    wall = dev.get("led_wall")
    if wall is None:
        return []
    base = ref + "/led_wall"
    if not isinstance(wall, dict):
        return [_prob("error", "bad_type", ref, base, "led_wall must be an object")]
    P: List[Problem] = []
    for k in ("columns", "rows"):
        v = wall.get(k)
        if not (_is_int(v) and 1 <= v <= MAX_SIDE):
            P.append(_prob("error", "bad_type", ref, f"{base}/{k}", f"led_wall {k} must be a whole number from 1 to {MAX_SIDE}"))
    panel = wall.get("panel")
    if not isinstance(panel, dict):
        P.append(_prob("error", "bad_type", ref, base + "/panel", "led_wall panel must be an object"))
    else:
        for k in PANEL_STRINGS:
            if panel.get(k) is not None and not isinstance(panel.get(k), str):
                P.append(_prob("error", "bad_type", ref, f"{base}/panel/{k}", f"panel {k} must be text"))
        for k, integer, hi in PANEL_NUMBERS:
            v = panel.get(k)
            if v is None:
                continue
            if not ((_is_int(v) if integer else _is_num(v)) and 0 < v <= hi):
                what = "a whole number" if integer else "a number"
                P.append(_prob("error", "bad_type", ref, f"{base}/panel/{k}", f"panel {k} must be {what} above 0 and at most {hi:g}"))
        for k in ("px_w", "px_h"):
            if panel.get(k) is None:
                P.append(_prob("error", "bad_type", ref, f"{base}/panel/{k}", f"panel {k} is required"))
    canvas = wall.get("canvas")
    if canvas is not None:
        if not isinstance(canvas, dict):
            P.append(_prob("error", "bad_type", ref, base + "/canvas", "led_wall canvas must be an object"))
        else:
            for k, lo in CANVAS_NUMBERS:
                v = canvas.get(k)
                if v is not None and not (_is_int(v) and lo <= v <= MAX_CANVAS_PX):
                    P.append(_prob("error", "bad_type", ref, f"{base}/canvas/{k}", f"canvas {k} must be a whole number from {lo} to {MAX_CANVAS_PX}"))
    n = panel_count(wall)
    count = dev.get("count")
    have = int(count) if _is_int(count) else 1
    if n is not None and have != n:
        P.append(_prob("warning", "led_wall_count_mismatch", ref, ref + "/count",
                       f"count is {have} but the LED wall grid has {n} panels; the BOM counts {have}"))
    return P


__all__ = ["led_wall_problems", "panel_count", "MAX_SIDE", "MAX_PANEL_PX", "MAX_CANVAS_PX"]
