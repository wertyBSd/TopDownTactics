"""Публичное API для ботов.

Импорт из бота::

    from engine import bot_api as api

Модуль не имеет доступа к движку: все функции работают только с тем
``state``, который бот получает в ``update(state)``. Это гарантирует,
что бот не может случайно изменить симуляцию.
"""

from __future__ import annotations

import heapq
import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .config import LADDER_INTERACT_RADIUS
from .geometry import angle_diff, angle_to, circle_rect_overlap, clamp, v_dist, v_norm

Vec = Tuple[float, float]

# Константы, продублированные для удобства ботов.
FOV = math.radians(110.0)
VIEW_RANGE = 900.0
#: Радиус персонажа. Пути и проверки прохода считаются с запасом.
AGENT_RADIUS = 11.0
PATH_CLEARANCE = AGENT_RADIUS + 1.0


# ---------------------------------------------------------------------------
# Векторы и углы
# ---------------------------------------------------------------------------
def dist(a: Vec, b: Vec) -> float:
    return v_dist(a, b)


def norm(v: Vec) -> Vec:
    return v_norm(v)


def direction(a: Vec, b: Vec) -> Vec:
    return v_norm((b[0] - a[0], b[1] - a[1]))


def angle(a: Vec, b: Vec) -> float:
    return angle_to(a, b)


def angle_between(a: float, b: float) -> float:
    return abs(angle_diff(a, b))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * clamp(t, 0.0, 1.0)


# ---------------------------------------------------------------------------
# Информация о состоянии
# ---------------------------------------------------------------------------
def me(state: dict) -> dict:
    return state["me"]


def my_pos(state: dict) -> Vec:
    return tuple(state["me"]["pos"])  # type: ignore[return-value]


def my_team(state: dict) -> str:
    return state["me"]["team"]


def is_attacker(state: dict) -> bool:
    return state["me"]["side"] == "attack"


def round_time_left(state: dict) -> float:
    return float(state["round"]["time_left"])


def visible_enemies(state: dict) -> List[dict]:
    return list(state.get("enemies", []))


def closest_enemy(state: dict, max_dist: Optional[float] = None) -> Optional[dict]:
    enemies = state.get("enemies", [])
    if not enemies:
        return None
    pos = my_pos(state)
    if max_dist is None:
        return min(enemies, key=lambda e: dist(pos, e["pos"]))
    filtered = [e for e in enemies if dist(pos, e["pos"]) <= max_dist]
    return min(filtered, key=lambda e: dist(pos, e["pos"])) if filtered else None


def known_enemies(state: dict) -> List[dict]:
    """Враги, которых бот видел сам или о которых сообщили союзники."""
    return list(state.get("known_enemies", []))


def teammates_alive(state: dict) -> List[dict]:
    return [t for t in state.get("teammates", []) if t.get("alive")]


def bomb_info(state: dict) -> dict:
    return state.get("bomb", {})


def bomb_is_planted(state: dict) -> bool:
    return state.get("bomb", {}).get("state") == "planted"


def bomb_timer(state: dict) -> Optional[float]:
    return state.get("bomb", {}).get("timer")


def site_pos(state: dict, name: str) -> Optional[Vec]:
    for site in state.get("sites", []):
        if site["name"] == name:
            return tuple(site["pos"])  # type: ignore[return-value]
    return None


def sites(state: dict) -> List[dict]:
    return list(state.get("sites", []))


def spawn_pos(state: dict) -> Optional[Vec]:
    return state.get("spawn")


def smokes(state: dict) -> List[Vec]:
    return [(s[0], s[1]) for s in state.get("smokes", [])]


# ---------------------------------------------------------------------------
# Геометрия: стены, видимость, проходимость
# ---------------------------------------------------------------------------
def _wall_blocks_segment(a: Vec, b: Vec, wall: dict) -> bool:
    x, y, w, h = wall["x"], wall["y"], wall["w"], wall["h"]
    x0, y0 = a
    dx = b[0] - x0
    dy = b[1] - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - x), (dx, x + w - x0), (-dy, y0 - y), (dy, y + h - y0)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _circle_hits_segment(a: Vec, b: Vec, center: Vec, radius: float) -> bool:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    fx = a[0] - center[0]
    fy = a[1] - center[1]
    aa = dx * dx + dy * dy
    if aa < 1e-9:
        return fx * fx + fy * fy <= radius * radius
    bb = 2 * (fx * dx + fy * dy)
    cc = fx * fx + fy * fy - radius * radius
    disc = bb * bb - 4 * aa * cc
    if disc < 0:
        return False
    disc = math.sqrt(disc)
    t1 = (-bb - disc) / (2 * aa)
    t2 = (-bb + disc) / (2 * aa)
    return (0 <= t1 <= 1) or (0 <= t2 <= 1) or (t1 < 0 <= t2)


def has_los(state: dict, a: Vec, b: Vec) -> bool:
    """Прямая видимость: стены (любые) и дым блокируют."""
    for wall in state.get("walls", ()):
        if not wall.get("transparent", False) and _wall_blocks_segment(a, b, wall):
            return False
    for smoke in state.get("smokes", ()):
        if _circle_hits_segment(a, b, (smoke[0], smoke[1]), smoke[2]):
            return False
    return True


def point_walkable(state: dict, pos: Vec, radius: float = 9.0) -> bool:
    walls = state.get("walls", ())
    width = state.get("map", {}).get("width", 1280)
    height = state.get("map", {}).get("height", 768)
    x, y = pos
    if not (radius <= x <= width - radius and radius <= y <= height - radius):
        return False
    radius_sq = radius * radius
    for wall in walls:
        wx, wy = wall["x"], wall["y"]
        right, bottom = wx + wall["w"], wy + wall["h"]
        if radius >= 0 and (x + radius <= wx or x - radius >= right or
                            y + radius <= wy or y - radius >= bottom):
            continue
        cx = clamp(x, wx, right)
        cy = clamp(y, wy, bottom)
        if (x - cx) ** 2 + (y - cy) ** 2 < radius_sq:
            return False
    levels = state.get("levels")
    if levels is not None and state.get("me", {}).get("level", 0) == 1:
        tile = float(state.get("map", {}).get("tile", 32))
        for r in range(max(0, int((y - radius) // tile)),
                       min(len(levels), int((y + radius) // tile) + 1)):
            for c in range(max(0, int((x - radius) // tile)),
                           min(len(levels[r]), int((x + radius) // tile) + 1)):
                if levels[r][c] != 1 and circle_rect_overlap(
                        pos, radius, (c * tile, r * tile, tile, tile)):
                    return False
    return True


def walk_clear(state: dict, a: Vec, b: Vec, radius: float = 9.0) -> bool:
    """Свободен ли прямой проход (для сглаживания пути)."""
    distance = dist(a, b)
    steps = max(1, int(distance / 8.0))
    for i in range(1, steps + 1):
        t = i / steps
        p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        if not point_walkable(state, p, radius):
            return False
    return True


# ---------------------------------------------------------------------------
# Разброс и точность
# ---------------------------------------------------------------------------
def spread_deg(state: dict) -> float:
    """Текущий разброс оружия в градусах (половина конуса)."""
    combat = state.get("combat") or {}
    value = combat.get("spread_deg")
    if value is None:
        value = state.get("me", {}).get("spread_deg", 0.0)
    return float(value)


def cone_radius_px(state: dict, distance: float) -> float:
    """Насколько пикселей бот может «промахнуться» на дистанции."""
    return math.tan(math.radians(max(0.0, spread_deg(state)))) * max(0.0, distance)


def hit_probability(state: dict, distance: float,
                    target_radius: Optional[float] = None) -> float:
    """Вероятность попасть в круг цели, если прицел стоит точно в центр.

    Это математическая оценка для текущего оружия и состояния движения:
    разброс равномерен внутри конуса ``±spread_deg``.
    """
    if target_radius is None:
        target_radius = float(state.get("combat", {}).get(
            "target_radius", state.get("spread_rules", {}).get("target_radius", AGENT_RADIUS)))
    if distance <= 0.0:
        return 1.0
    half = math.atan2(target_radius, distance)
    spread = math.radians(max(0.0, spread_deg(state)))
    if spread <= 1e-9:
        return 1.0
    return max(0.0, min(1.0, half / spread))


def aim_error(state: dict, target: Vec) -> float:
    """Абсолютная ошибка прицела в градусах (0 — точно в цель)."""
    me_info = state["me"]
    wanted = angle_to(me_info["pos"], target)
    return abs(angle_diff(wanted, me_info.get("angle", 0.0)))


def hit_chance(state: dict, target: Vec, target_radius: Optional[float] = None) -> float:
    """Вероятность попасть в точку с учётом текущего прицела и разброса."""
    me_info = state["me"]
    distance = dist(me_info["pos"], target)
    if distance <= 1e-6:
        return 1.0
    if target_radius is None:
        target_radius = float(state.get("combat", {}).get(
            "target_radius", state.get("spread_rules", {}).get("target_radius", AGENT_RADIUS)))
    spread = math.radians(max(0.0, spread_deg(state)))
    half = math.atan2(target_radius, distance)
    error = angle_diff(angle_to(me_info["pos"], target), me_info.get("angle", 0.0))
    if spread <= 1e-9:
        return 1.0 if abs(error) <= half else 0.0
    lo = max(-spread, error - half)
    hi = min(spread, error + half)
    if hi <= lo:
        return 0.0
    return max(0.0, min(1.0, (hi - lo) / (2.0 * spread)))


def _ray_rect_distance(px: float, py: float, dx: float, dy: float,
                       wall: dict, max_distance: float) -> Optional[float]:
    """Расстояние вдоль луча до прямоугольника (метод слэбов)."""
    t_min = 0.0
    t_max = max_distance
    for p, d, lo, hi in (
        (px, dx, wall["x"], wall["x"] + wall["w"]),
        (py, dy, wall["y"], wall["y"] + wall["h"]),
    ):
        if abs(d) < 1e-9:
            if p < lo or p > hi:
                return None
            continue
        t1 = (lo - p) / d
        t2 = (hi - p) / d
        if t1 > t2:
            t1, t2 = t2, t1
        t_min = max(t_min, t1)
        t_max = min(t_max, t2)
        if t_min > t_max:
            return None
    return t_min if t_min > 1e-6 else None


def aim_wall(state: dict, angle: Optional[float] = None,
             max_distance: Optional[float] = None) -> Optional[dict]:
    """Первая стена на линии прицела.

    Возвращает ``{"distance": px, "penetrable": bool, "pos": (x, y)}`` или
    ``None``, если в пределах дистанции стены нет. Помогает не стрелять
    в стену: сравните ``distance`` с дистанцией до цели.
    """
    me_info = state["me"]
    px, py = me_info["pos"]
    if angle is None:
        angle = float(me_info.get("angle", 0.0))
    dx, dy = math.cos(angle), math.sin(angle)
    if max_distance is None:
        map_info = state.get("map", {})
        max_distance = max(map_info.get("width", 1280), map_info.get("height", 768)) * 1.5
    best: Optional[dict] = None
    for wall in state.get("walls", ()):
        t = _ray_rect_distance(px, py, dx, dy, wall, max_distance)
        if t is None:
            continue
        if best is None or t < best["distance"]:
            best = {
                "distance": t,
                "penetrable": bool(wall.get("penetrable")),
                "pos": (px + dx * t, py + dy * t),
            }
    return best


def aim_blocked(state: dict, target: Vec) -> bool:
    """Перекрыта ли линия прицела стеной до цели (дым не учитывается)."""
    wall = aim_wall(state, max_distance=dist(state["me"]["pos"], target))
    return wall is not None and wall["distance"] < dist(state["me"]["pos"], target)


# ---------------------------------------------------------------------------
# Ближний бой
# ---------------------------------------------------------------------------
def out_of_ammo(state: dict) -> bool:
    """Закончились ли и магазин, и запас: остаётся только нож."""
    me_info = state["me"]
    if "out_of_ammo" in me_info:
        return bool(me_info["out_of_ammo"])
    return me_info.get("ammo", 1) <= 0 and me_info.get("reserve", 1) <= 0


def knife_ready(state: dict) -> bool:
    """Готов ли бот ударить ножом (учитывает общий кулдаун атаки)."""
    return bool(state["me"].get("knife_ready", state["me"].get("fire_ready", True)))


def in_knife_range(state: dict, target: Optional[Vec] = None) -> bool:
    """Достаёт ли бот ножом до точки/цели (по прямой, без стен)."""
    me_info = state["me"]
    if target is None:
        level = me_info.get("level", 0)
        enemies = [enemy for enemy in state.get("enemies", ())
                   if enemy.get("level", level) == level]
        if not enemies:
            return False
        enemy = min(enemies, key=lambda item: dist(me_info["pos"], item["pos"]))
        target = enemy["pos"]
    distance = dist(me_info["pos"], target)
    reach = float(state.get("combat", {}).get("knife", {}).get("range", 46.0))
    if distance > reach:
        return False
    if distance > 1e-6 and not has_los(state, me_info["pos"], target):
        return False
    return True


def nearby_enemies(state: dict) -> List[dict]:
    """Враги, которых бот заметил в упор (вне конуса обзора)."""
    return [enemy for enemy in state.get("enemies", ()) if enemy.get("proximity")]


# ---------------------------------------------------------------------------
# Поиск пути (A* по навигационной сетке)
# ---------------------------------------------------------------------------
def _walkable_cell(state: dict, c: int, r: int) -> bool:
    nav = state["nav"]
    if 0 <= r < len(nav) and 0 <= c < len(nav[0]):
        return nav[r][c] == 1
    return False


def _nearest_walkable(state: dict, c: int, r: int) -> Tuple[int, int]:
    if _walkable_cell(state, c, r):
        return c, r
    nav = state["nav"]
    rows, cols = len(nav), len(nav[0])
    best = (c, r)
    best_d = 1e9
    for rr in range(max(0, r - 6), min(rows, r + 7)):
        for cc in range(max(0, c - 6), min(cols, c + 7)):
            if nav[rr][cc]:
                d = (cc - c) ** 2 + (rr - r) ** 2
                if d < best_d:
                    best_d = d
                    best = (cc, rr)
    return best


def find_path(
    state: dict,
    start: Vec,
    goal: Vec,
    smooth: bool = True,
    max_nodes: int = 3000,
) -> List[Vec]:
    """A* по сетке. Возвращает список точек пути (без стартовой)."""
    tile = float(state.get("map", {}).get("tile", 32))
    cols = len(state["nav"][0])
    rows = len(state["nav"])
    sc = int(clamp(start[0] // tile, 0, cols - 1))
    sr = int(clamp(start[1] // tile, 0, rows - 1))
    gc = int(clamp(goal[0] // tile, 0, cols - 1))
    gr = int(clamp(goal[1] // tile, 0, rows - 1))
    goal_cell_exact = (gc, gr)
    sc, sr = _nearest_walkable(state, sc, sr)
    gc, gr = _nearest_walkable(state, gc, gr)
    if (sc, sr) == (gc, gr):
        return [goal] if walk_clear(state, start, goal, PATH_CLEARANCE) else []

    def heuristic(c: int, r: int) -> float:
        dx, dy = abs(c - gc), abs(r - gr)
        return (dx + dy) + (math.sqrt(2) - 2) * min(dx, dy)

    open_heap = [(heuristic(sc, sr), 0.0, (sc, sr))]
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    costs: Dict[Tuple[int, int], float] = {(sc, sr): 0.0}
    neighbours = ((1, 0), (-1, 0), (0, 1), (0, -1),
                  (1, 1), (1, -1), (-1, 1), (-1, -1))
    goal_cell = (gc, gr)
    visited = 0
    found = False

    while open_heap and visited < max_nodes:
        _, cost, cell = heapq.heappop(open_heap)
        if cell == goal_cell:
            found = True
            break
        if cost > costs.get(cell, 1e9):
            continue
        visited += 1
        c, r = cell
        for dc, dr in neighbours:
            nc, nr = c + dc, r + dr
            if not _walkable_cell(state, nc, nr):
                continue
            if dc and dr:
                if not (_walkable_cell(state, c + dc, r) and _walkable_cell(state, c, r + dr)):
                    continue
            step = 1.4142135 if dc and dr else 1.0
            new_cost = cost + step
            if new_cost < costs.get((nc, nr), 1e9):
                costs[(nc, nr)] = new_cost
                came_from[(nc, nr)] = cell
                heapq.heappush(open_heap, (new_cost + heuristic(nc, nr), new_cost, (nc, nr)))

    if not found:
        # Частичный путь: до ближайшей к цели исследованной клетки.
        if not costs:
            return []
        goal_cell = min(costs, key=lambda cell: (cell[0] - gc) ** 2 + (cell[1] - gr) ** 2)

    cells = [goal_cell]
    while cells[-1] != (sc, sr):
        prev = came_from.get(cells[-1])
        if prev is None:
            break
        cells.append(prev)
    cells.reverse()

    points = [((c + 0.5) * tile, (r + 0.5) * tile) for c, r in cells[1:]]
    if not points:
        return []
    if found and goal_cell == goal_cell_exact and point_walkable(state, goal, PATH_CLEARANCE):
        points[-1] = goal
    if not smooth:
        return points

    start_center = ((sc + 0.5) * tile, (sr + 0.5) * tile)
    if (not walk_clear(state, start, points[0], PATH_CLEARANCE)
            and walk_clear(state, start, start_center, PATH_CLEARANCE)
            and walk_clear(state, start_center, points[0], PATH_CLEARANCE)):
        points.insert(0, start_center)

    # Сглаживание: выкидываем промежуточные точки, пока проход свободен.
    # Проверяем именно зазор под радиус бота (а не просто «клетка свободна»),
    # иначе сглаженный путь срезает углы и бот застревает в стене.
    def line_free(a: Vec, b: Vec) -> bool:
        return walk_clear(state, a, b, PATH_CLEARANCE)

    result: List[Vec] = []
    current = start
    index = 0
    total = len(points)
    while index < total - 1:
        furthest = index
        for probe in range(index + 1, total):
            if line_free(current, points[probe]):
                furthest = probe
            else:
                break
        if not line_free(current, points[furthest]):
            break
        result.append(points[furthest])
        current = points[furthest]
        index = furthest + 1
    if index == total - 1:
        # Последняя точка — цель. Добавляем её только если к ней есть
        # проход с запасом; иначе остаёмся на последней клетке пути.
        if line_free(current, points[-1]):
            result.append(points[-1])
    return result


def unreachable_sites(state: dict, start: Optional[Vec] = None) -> List[dict]:
    """Возвращает точки, до центров которых не найден безопасный путь."""
    origin = my_pos(state) if start is None else start
    result = []
    for site in state.get("sites", []):
        target = tuple(site["pos"])
        target_level = site.get("level", 0)
        if target_level == state.get("me", {}).get("level", 0):
            path = find_path(state, origin, target)
            if path and dist(path[-1], target) <= 1e-6:
                continue
            if not state.get("ladders"):
                result.append(site)
                continue
        if "levels" in state and "level" in site:
            target_state = dict(state)
            target_state["me"] = {**state.get("me", {}), "level": target_level}
            if not point_walkable(target_state, target, PATH_CLEARANCE):
                result.append(site)
                continue
            route = _level_route(state, origin, target, target_level)
            tile = float(state.get("map", {}).get("tile", 32))
            same_cell = (int(origin[0] // tile), int(origin[1] // tile),
                         state.get("me", {}).get("level", 0)) == (
                             int(target[0] // tile), int(target[1] // tile), target_level)
            if not route and not (same_cell and walk_clear(state, origin, target, PATH_CLEARANCE)):
                result.append(site)
            continue
        path = find_path(state, origin, target)
        if not path or dist(path[-1], target) > 1e-6:
            result.append(site)
    return result


def _level_route(state: dict, start: Vec, goal: Vec, goal_level: int):
    """Строит путь по клеткам двух этажей, переходя между ними только по лестницам."""
    nav = state.get("nav_ground", state["nav"])
    levels = state.get("levels")
    tile = float(state.get("map", {}).get("tile", 32))
    rows, cols = len(nav), len(nav[0])

    def cell(pos):
        return int(pos[0] // tile), int(pos[1] // tile)

    def available(c, r, level):
        return (0 <= r < rows and 0 <= c < cols and nav[r][c] == 1 and
                (level == 0 or (levels is not None and levels[r][c] == 1)))

    start_cell = (*cell(start), state.get("me", {}).get("level", 0))
    goal_cell = (*cell(goal), goal_level)
    if not available(*start_cell) or not available(*goal_cell):
        return []
    ladder_links = {}
    for ladder in state.get("ladders", ()):
        low = (*ladder["lower"], 0)
        high = (*ladder["upper"], 1)
        if available(*low) and available(*high):
            ladder_links.setdefault(low, []).append((high, ladder["id"]))
            ladder_links.setdefault(high, []).append((low, ladder["id"]))

    # Dijkstra accounts for ladders that may lead away from the destination.
    queue = [(0.0, start_cell)]
    costs = {start_cell: 0.0}
    previous = {}
    while queue:
        cost, current = heapq.heappop(queue)
        if cost > costs[current]:
            continue
        if current == goal_cell:
            break
        c, r, level = current
        edges = [(node, 1.0, ladder_id)
                 for node, ladder_id in ladder_links.get(current, ())]
        for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1),
                       (1, 1), (1, -1), (-1, 1), (-1, -1)):
            nc, nr = c + dc, r + dr
            if not available(nc, nr, level):
                continue
            if dc and dr and not (available(c + dc, r, level) and available(c, r + dr, level)):
                continue
            edges.append(((nc, nr, level), math.sqrt(2) if dc and dr else 1.0, None))
        for node, step, ladder_id in edges:
            new_cost = cost + step
            if new_cost < costs.get(node, math.inf):
                costs[node] = new_cost
                previous[node] = (current, ladder_id)
                heapq.heappush(queue, (new_cost, node))
    if goal_cell not in costs:
        return []
    route = []
    node = goal_cell
    while node != start_cell:
        parent, ladder_id = previous[node]
        route.append((parent, node, ladder_id))
        node = parent
    route.reverse()
    return route


class Navigator:
    """Удобная обёртка с кэшированием пути — держите один на бота."""

    def __init__(self, repath_interval: float = 1.2, arrive: float = 16.0):
        self.repath_interval = repath_interval
        self.arrive = arrive
        self.path: List[Vec] = []
        self.goal: Optional[Vec] = None
        self._repath_at = 0.0
        self._tick = -1
        self._last_pos: Optional[Vec] = None
        self._last_time: Optional[float] = None
        self._stuck_time = 0.0
        self._map_revision = None
        self._level_route_key = None
        self._level_route = []

    def reset(self) -> None:
        self.path = []
        self.goal = None
        self._repath_at = 0.0
        self._last_pos = None
        self._last_time = None
        self._stuck_time = 0.0
        self._map_revision = None
        self._level_route_key = None
        self._level_route = []

    def action(self, state: dict, goal: Vec, goal_level: int) -> Optional[dict]:
        """Возвращает движение или переход по лестнице; None означает недостижимую цель."""
        if type(goal_level) is not int or goal_level not in (0, 1):
            raise ValueError("Уровень цели должен быть 0 или 1")
        goal_state = dict(state)
        goal_state["me"] = {**state.get("me", {}), "level": goal_level}
        if not point_walkable(goal_state, goal, PATH_CLEARANCE):
            return None
        pos = my_pos(state)
        tile = float(state.get("map", {}).get("tile", 32))
        current_level = state.get("me", {}).get("level", 0)
        key = (int(pos[0] // tile), int(pos[1] // tile), current_level,
               int(goal[0] // tile), int(goal[1] // tile), goal_level,
               state.get("map_revision"))
        if key != self._level_route_key:
            self._level_route = _level_route(state, pos, goal, goal_level)
            self._level_route_key = key
        if not self._level_route:
            if key[:3] != key[3:6]:
                return None
            return {"move": self.direction(state, goal)}
        for source, _, ladder_id in self._level_route:
            if ladder_id is None:
                continue
            landing = ((source[0] + 0.5) * tile, (source[1] + 0.5) * tile)
            if dist(pos, landing) <= LADDER_INTERACT_RADIUS:
                return {"climb": ladder_id}
            if dist(pos, landing) < self.arrive * 1.5 and walk_clear(
                    state, pos, landing, PATH_CLEARANCE):
                return {"move": direction(pos, landing)}
            return {"move": self.direction(state, landing)}
        return {"move": self.direction(state, goal)}

    def direction(self, state: dict, goal: Vec) -> Vec:
        now = float(state.get("time_total", 0.0))
        pos = my_pos(state)

        # Если бот хочет идти, но позиция не меняется, путь бесполезен:
        # сбрасываем его и строим заново (стена/угол/толпа союзников).
        if self._last_pos is not None and self._last_time is not None:
            elapsed = now - self._last_time
            if elapsed > 0.0 and self.path and dist(pos, self._last_pos) < 1.0:
                self._stuck_time += elapsed
            else:
                self._stuck_time = 0.0
            if self._stuck_time >= 0.6:
                self.path = []
                self.goal = None
                self._stuck_time = 0.0
        self._last_pos = pos
        self._last_time = now

        need_repath = (
            not self.path
            or self.goal is None
            or self._map_revision != state.get("map_revision")
            or dist(self.goal, goal) > 40.0
            or (now - self._repath_at) > self.repath_interval
        )
        if need_repath:
            self.path = find_path(state, pos, goal)
            self.goal = goal
            self._repath_at = now
            self._map_revision = state.get("map_revision")

        while (self.path and dist(pos, self.path[0]) < self.arrive
               and (len(self.path) == 1
                    or walk_clear(state, pos, self.path[1], PATH_CLEARANCE))):
            self.path.pop(0)
        if not self.path:
            if dist(pos, goal) < self.arrive * 1.5:
                return (0.0, 0.0)
            if not point_walkable(state, pos, PATH_CLEARANCE):
                return direction(pos, goal)
            return direction(pos, goal) if walk_clear(state, pos, goal, PATH_CLEARANCE) else (0.0, 0.0)
        return direction(pos, self.path[0])


# ---------------------------------------------------------------------------
# Экономика и покупки
# ---------------------------------------------------------------------------
def expected_ttk(damage: float, rpm: float, hp: float = 100.0,
                 hit_probability: float = 1.0) -> float:
    """Среднее время до нужного числа попаданий, без учёта перезарядки."""
    values = (damage, rpm, hp, hit_probability)
    if (not all(math.isfinite(value) for value in values) or damage < 0 or rpm <= 0
            or hp < 0 or not 0 <= hit_probability <= 1):
        raise ValueError("некорректные параметры оценки времени убийства")
    if hp == 0:
        return 0.0
    if damage == 0 or hit_probability == 0:
        return math.inf
    hits_needed = hp / damage
    if math.isinf(hits_needed):
        return math.inf
    hits = math.ceil(hits_needed)
    return (hits / hit_probability - 1.0) * 60.0 / rpm


def armor_effective_hp(hp: float, armor: float, armor_pen: float = 0.0,
                       armor_absorb: float = 0.5) -> float:
    """Приближённый суммарный урон до смерти без округления отдельных попаданий."""
    values = (hp, armor, armor_pen, armor_absorb)
    if (not all(math.isfinite(value) for value in values) or hp < 0 or armor < 0
            or not 0 <= armor_pen <= 1 or not 0 <= armor_absorb < 1):
        raise ValueError("некорректные параметры брони")
    fraction = armor_absorb * (1.0 - armor_pen)
    return hp + min(armor, hp * fraction / (1.0 - fraction))


def defuse_time_left(state: dict) -> Optional[float]:
    """Время до разминирования для защитника при известном прогрессе."""
    if state["me"]["side"] != "defense" or state["bomb"]["state"] != "planted":
        return None
    rules = state["rules"]
    remaining = max(0.0, rules["defuse_time"] - state["bomb"]["defuse_progress"])
    rate = rules["defuse_kit_mult"] if state["me"]["has_defuse_kit"] else 1.0
    return remaining / rate


def can_afford(state: dict, item: str) -> bool:
    price = state.get("shop", {}).get(item, 999999)
    return state["me"]["money"] >= price


def affordable(state: dict, items: Sequence[str]) -> List[str]:
    return [item for item in items if can_afford(state, item)]


def plan_buy(state: dict, items: Sequence[str]) -> List[str]:
    """Жадно выбирает предметы, на которые хватает денег, по порядку."""
    money = state["me"]["money"]
    prices = state.get("shop", {})
    plan: List[str] = []
    for item in items:
        price = prices.get(item)
        if price is None or price > money:
            continue
        plan.append(item)
        money -= price
    return plan


def plan_purchase(state: dict, items: Sequence[str]) -> List[str]:
    """Как ``plan_buy``, но учитывает экипировку и лимит гранат."""
    me_info = state["me"]
    money = me_info["money"]
    prices = state.get("shop", {})
    grenades = me_info["grenades"]
    grenade_types = set(state.get("rules", {}).get(
        "grenade_types", ("he", "smoke", "flash", "decoy", "molotov", "incendiary"))) | set(grenades)
    grenade_count = sum(grenades.values())
    grenade_limit = state.get("rules", {}).get("grenade_limit", 4)
    plan: List[str] = []
    for item in items:
        if item == "armor" and (me_info["armor"] >= 100 or item in plan):
            continue
        if item == "helmet" and (me_info.get("has_helmet", False) or item in plan):
            continue
        if item == "defuse_kit" and (
                me_info.get("side") != "defense" or me_info.get("has_defuse_kit", False)
                or item in plan):
            continue
        if item in ("molotov", "incendiary"):
            if ((item == "molotov" and me_info.get("side") != "attack") or
                    (item == "incendiary" and me_info.get("side") != "defense") or
                    any(grenades.get(kind, 0) or kind in plan
                        for kind in ("molotov", "incendiary"))):
                continue
        if item in grenade_types and (
                grenades.get(item, 0) >= 1 or item in plan or grenade_count >= grenade_limit):
            continue
        price = prices.get(item)
        if price is None or price > money:
            continue
        plan.append(item)
        money -= price
        if item in grenade_types:
            grenade_count += 1
    return plan


# ---------------------------------------------------------------------------
# Прочие помощники
# ---------------------------------------------------------------------------
def ammo_ratio(state: dict) -> float:
    me_info = state["me"]
    mag = max(1, int(me_info.get("mag", 1)))
    return me_info["ammo"] / mag


def needs_reload(state: dict) -> bool:
    me_info = state["me"]
    return (not me_info["reloading"] and me_info["ammo"] <= 0
            and me_info.get("reserve", 0) > 0)


def facing_enemy(state: dict) -> Optional[dict]:
    """Ближайший враг в конусе обзора (уже проверено движком)."""
    return closest_enemy(state)


def teammate_distance(state: dict) -> float:
    pos = my_pos(state)
    alive = teammates_alive(state)
    if not alive:
        return 9999.0
    return min(dist(pos, t["pos"]) for t in alive)


def in_site(state: dict) -> Optional[dict]:
    pos = my_pos(state)
    for site in state.get("sites", []):
        if dist(pos, tuple(site["pos"])) <= site.get("radius", 95):
            return site
    return None


def active_sites(state: dict) -> list[dict]:
    """Возвращает точки, доступные для закладки в текущем раунде."""
    return [site for site in state.get("sites", []) if site.get("active", True)]


def in_active_site(state: dict) -> Optional[dict]:
    """Возвращает активную точку, в которой находится игрок."""
    pos = my_pos(state)
    return next((site for site in active_sites(state)
                 if dist(pos, tuple(site["pos"])) <= site.get("radius", 95)), None)
