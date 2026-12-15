"""Геометрия: векторы, пересечения отрезков с прямоугольниками и кругами.

Модуль не зависит от pygame и используется как движком, так и API ботов.
Все функции работают с обычными кортежами ``(x, y)``.
"""

from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence, Tuple

Vec = Tuple[float, float]
Rect = Tuple[float, float, float, float]  # x, y, w, h


# ---------------------------------------------------------------------------
# Базовые операции с векторами
# ---------------------------------------------------------------------------
def v_add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1])


def v_sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1])


def v_mul(a: Vec, k: float) -> Vec:
    return (a[0] * k, a[1] * k)


def v_len(a: Vec) -> float:
    return math.hypot(a[0], a[1])


def v_dist(a: Vec, b: Vec) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def v_norm(a: Vec) -> Vec:
    length = math.hypot(a[0], a[1])
    if length < 1e-9:
        return (0.0, 0.0)
    return (a[0] / length, a[1] / length)


def v_dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1]


def clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def angle_to(a: Vec, b: Vec) -> float:
    """Угол направления из точки ``a`` в точку ``b`` (радианы)."""
    return math.atan2(b[1] - a[1], b[0] - a[0])


def angle_diff(a: float, b: float) -> float:
    """Кратчайшая разница углов в диапазоне (-pi, pi]."""
    d = (a - b + math.pi) % (2.0 * math.pi) - math.pi
    return d


def angle_lerp(a: float, b: float, t: float) -> float:
    return a + angle_diff(b, a) * clamp(t, 0.0, 1.0)


def vec_from_angle(angle: float, length: float = 1.0) -> Vec:
    return (math.cos(angle) * length, math.sin(angle) * length)


# ---------------------------------------------------------------------------
# Отрезок и прямоугольник (Liang-Barsky)
# ---------------------------------------------------------------------------
def segment_rect_t(p0: Vec, p1: Vec, rect: Rect) -> Optional[Tuple[float, float]]:
    """Возвращает ``(t_enter, t_exit)`` пересечения отрезка с AABB.

    ``t`` нормирован в диапазоне 0..1. Если пересечения нет — ``None``.
    Отрезок, лежащий на границе, считается пересекающим прямоугольник.
    """
    x, y, w, h = rect
    x0, y0 = p0
    dx = p1[0] - x0
    dy = p1[1] - y0
    t0, t1 = 0.0, 1.0

    for p, q in ((-dx, x0 - x), (dx, x + w - x0), (-dy, y0 - y), (dy, y + h - y0)):
        if abs(p) < 1e-12:
            if q < 0:
                return None
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    if t0 > t1:
        return None
    return (t0, t1)


def point_in_rect(p: Vec, rect: Rect) -> bool:
    x, y, w, h = rect
    return x <= p[0] <= x + w and y <= p[1] <= y + h


def point_in_circle(p: Vec, center: Vec, radius: float) -> bool:
    return v_dist(p, center) <= radius


def circle_rect_overlap(center: Vec, radius: float, rect: Rect) -> bool:
    """Пересекается ли круг с прямоугольником (для коллизий игроков)."""
    x, y, w, h = rect
    if (center[0] + radius < x or center[0] - radius > x + w
            or center[1] + radius < y or center[1] - radius > y + h):
        return False
    cx = clamp(center[0], x, x + w)
    cy = clamp(center[1], y, y + h)
    dx = center[0] - cx
    dy = center[1] - cy
    return dx * dx + dy * dy < radius * radius


def segment_circle_t(p0: Vec, p1: Vec, center: Vec, radius: float) -> Optional[float]:
    """Ближайшее ``t`` пересечения отрезка с кругом или ``None``."""
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    fx = p0[0] - center[0]
    fy = p0[1] - center[1]

    a = dx * dx + dy * dy
    if a < 1e-12:
        return 0.0 if fx * fx + fy * fy <= radius * radius else None
    b = 2.0 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - radius * radius
    # Начало отрезка уже внутри круга — попадание мгновенное.
    if c <= 0.0:
        return 0.0
    disc = b * b - 4.0 * a * c
    if disc < 0:
        return None
    disc = math.sqrt(disc)
    t1 = (-b - disc) / (2.0 * a)
    t2 = (-b + disc) / (2.0 * a)
    if 0.0 <= t1 <= 1.0:
        return t1
    if 0.0 <= t2 <= 1.0:
        return t2
    # Отрезок начинается внутри круга.
    if t1 < 0.0 <= t2:
        return 0.0
    return None


def segment_circle_intersects(p0: Vec, p1: Vec, center: Vec, radius: float) -> bool:
    return segment_circle_t(p0, p1, center, radius) is not None


def raycast_walls(
    p0: Vec,
    p1: Vec,
    walls: Iterable,
) -> list[tuple[float, object]]:
    """Все пересечения луча со стенами, отсортированные по расстоянию.

    ``walls`` — итерируемое из объектов с атрибутами ``rect`` и ``penetrable``
    (или кортежей ``(rect, penetrable)``).
    """
    hits: list[tuple[float, object]] = []
    for wall in walls:
        rect = wall[0] if isinstance(wall, tuple) else wall.rect
        t = segment_rect_t(p0, p1, rect)
        if t is not None:
            hits.append((t[0], wall))
    hits.sort(key=lambda item: item[0])
    return hits


def rects_overlap(a: Rect, b: Rect) -> bool:
    return not (a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or
                a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1])


def grid_neighbors(cx: int, cy: int, cols: int, rows: int) -> Iterable[Tuple[int, int]]:
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nx, ny = cx + dx, cy + dy
        if 0 <= nx < cols and 0 <= ny < rows:
            yield nx, ny


def aabb_from_points(points: Sequence[Vec]) -> Rect:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
