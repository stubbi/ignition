"""Rasterise SVG path data into boolean masks, for comparing silhouettes in tests without a browser.

Handles M L H V C S Q T A Z in absolute and relative form, flattens curves and arcs to polygons, and fills
with the even-odd rule, which matches the non-zero rule for the shapes compared here (holes drawn inside
their outlines)."""

from __future__ import annotations

import math
import re

import numpy as np

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _arc(x1, y1, rx, ry, phi, large, sweep, x2, y2, steps):
    """Points along an SVG elliptical arc (endpoint form, SVG 1.1 appendix F.6.5)."""
    if rx == 0 or ry == 0:
        return [(x2, y2)]
    rx, ry, c, s = abs(rx), abs(ry), math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = c * dx + s * dy, -s * dx + c * dy
    lam = xp * xp / (rx * rx) + yp * yp / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    k = math.sqrt(max(num, 0) / (rx * rx * yp * yp + ry * ry * xp * xp)) * (-1 if large == sweep else 1)
    cxp, cyp = k * rx * yp / ry, -k * ry * xp / rx
    cx, cy = c * cxp - s * cyp + (x1 + x2) / 2, s * cxp + c * cyp + (y1 + y2) / 2
    t1 = math.atan2((yp - cyp) / ry, (xp - cxp) / rx)
    dt = math.atan2((-yp - cyp) / ry, (-xp - cxp) / rx) - t1
    if sweep and dt < 0:
        dt += 2 * math.pi
    elif not sweep and dt > 0:
        dt -= 2 * math.pi
    out = []
    for i in range(1, steps + 1):
        t = t1 + dt * i / steps
        out.append((cx + rx * math.cos(t) * c - ry * math.sin(t) * s, cy + rx * math.cos(t) * s + ry * math.sin(t) * c))
    return out


def polygons(d: str, steps: int = 16) -> list[list[tuple[float, float]]]:
    toks, i, cmd = _TOKEN.findall(d), 0, ""
    x = y = sx = sy = 0.0
    polys: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    ctrl = None  # last control point, for S and T

    def num() -> float:
        nonlocal i
        i += 1
        return float(toks[i - 1])

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
        rel, c = cmd.islower(), cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if c == "Z":
            if cur:
                polys.append(cur)
            cur, x, y, ctrl = [], sx, sy, None
            continue
        if c == "M":
            if cur:
                polys.append(cur)
            x, y = ox + num(), oy + num()
            sx, sy, cur, ctrl = x, y, [(x, y)], None
            cmd = "l" if rel else "L"
            continue
        if c in "LHV":
            if c == "L":
                x, y = ox + num(), oy + num()
            elif c == "H":
                x = ox + num()
            else:
                y = oy + num()
            cur.append((x, y))
            ctrl = None
            continue
        if c in "CS":
            if c == "C":
                p1 = (ox + num(), oy + num())
            else:
                p1 = (2 * x - ctrl[0], 2 * y - ctrl[1]) if ctrl and ctrl[2] == "C" else (x, y)
            p2 = (ox + num(), oy + num())
            p3 = (ox + num(), oy + num())
            for k in range(1, steps + 1):
                t = k / steps
                a, b, cc, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                cur.append((a * x + b * p1[0] + cc * p2[0] + e * p3[0], a * y + b * p1[1] + cc * p2[1] + e * p3[1]))
            ctrl, (x, y) = (p2[0], p2[1], "C"), p3
            continue
        if c in "QT":
            if c == "Q":
                p1 = (ox + num(), oy + num())
            else:
                p1 = (2 * x - ctrl[0], 2 * y - ctrl[1]) if ctrl and ctrl[2] == "Q" else (x, y)
            p2 = (ox + num(), oy + num())
            for k in range(1, steps + 1):
                t = k / steps
                cur.append(((1 - t) ** 2 * x + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                            (1 - t) ** 2 * y + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
            ctrl, (x, y) = (p1[0], p1[1], "Q"), p2
            continue
        if c == "A":
            rx, ry, rot, large, sweep = num(), num(), num(), num(), num()
            x2, y2 = ox + num(), oy + num()
            cur += _arc(x, y, rx, ry, math.radians(rot), int(large), int(sweep), x2, y2, steps * 2)
            x, y, ctrl = x2, y2, None
            continue
        raise ValueError(f"unsupported path command {cmd!r}")
    if cur:
        polys.append(cur)
    return polys


def bounds(polys) -> tuple[float, float, float, float]:
    pts = np.array([p for poly in polys for p in poly])
    return pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()


def fill(polys, box: tuple[float, float, float, float], size: tuple[int, int], nonzero: bool = False) -> np.ndarray:
    """Even-odd (or non-zero) fill of the polygons, sampled at pixel centres over box (x0, y0, x1, y1) on a
    w x h grid."""
    x0, y0, x1, y1 = box
    w, h = size
    xs = x0 + (np.arange(w) + 0.5) * (x1 - x0) / w
    ys = y0 + (np.arange(h) + 0.5) * (y1 - y0) / h
    X, Y = np.meshgrid(xs, ys)
    inside, winding = np.zeros((h, w), bool), np.zeros((h, w), int)
    for poly in polys:
        p = np.array(poly + poly[:1])
        for (ax, ay), (bx, by) in zip(p[:-1], p[1:]):
            if ay == by:
                continue
            cross = (ay > Y) != (by > Y)
            xi = ax + (Y - ay) * (bx - ax) / (by - ay)
            hit = cross & (X < xi)
            inside ^= hit
            winding += np.where(hit, 1 if by > ay else -1, 0)
    return winding != 0 if nonzero else inside


def normalise(mask: np.ndarray, n: int = 192, keep_aspect: bool = False) -> np.ndarray:
    """Crop to the filled pixels, then scale to n x n, stretched or fitted with the aspect kept."""
    ys, xs = np.where(mask)
    sub = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = sub.shape
    if not keep_aspect:
        return sub[np.ix_((np.arange(n) * h // n), (np.arange(n) * w // n))]
    s = n / max(h, w)
    nh, nw = max(1, round(h * s)), max(1, round(w * s))
    scaled = sub[np.ix_((np.arange(nh) * h // nh), (np.arange(nw) * w // nw))]
    out = np.zeros((n, n), bool)
    out[(n - nh) // 2:(n - nh) // 2 + nh, (n - nw) // 2:(n - nw) // 2 + nw] = scaled
    return out


def iou(a: np.ndarray, b: np.ndarray) -> float:
    return float((a & b).sum() / max((a | b).sum(), 1))
