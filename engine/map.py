"""Карта: тайлы, стены, пленты, точки спавна, линия обзора.

Карта строится из тайловой сетки 40x24 (тайл 32 px), затем стены
объединяются в крупные прямоугольники — так их дешевле проверять
рейкастами и удобнее отдавать ботам в состоянии.

Типы тайлов:
    0 — пусто (проходимо)
    1 — непростреливаемая стена
    2 — простреливаемая стена (дерево/тонкий металл): не пропускает
        движение и обзор, но пули проходят с потерей урона.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence, Tuple, Union

from . import config
from .geometry import (
    Vec,
    circle_rect_overlap,
    point_in_rect,
    segment_circle_intersects,
    segment_rect_t,
    v_dist,
)

TILE = 32
COLS = 40
ROWS = 24

EMPTY = 0
SOLID = 1
PENETRABLE = 2


@dataclass(frozen=True)
class Wall:
    x: float
    y: float
    w: float
    h: float
    penetrable: bool = False
    transparent: bool = False

    @property
    def rect(self) -> Tuple[float, float, float, float]:
        return (self.x, self.y, self.w, self.h)


@dataclass(frozen=True)
class Site:
    name: str
    x: float
    y: float
    radius: float
    level: int = 0

    @property
    def pos(self) -> Vec:
        return (self.x, self.y)


@dataclass(frozen=True)
class Ladder:
    id: str
    lower: Tuple[int, int]
    upper: Tuple[int, int]


@dataclass(frozen=True)
class Smoke:
    x: float
    y: float
    radius: float
    until: float


@dataclass
class Door:
    id: str
    c: int
    r: int
    state: str = "open"
    kind: str = "door"
    level: int = 0
    initial_state: str = field(init=False)
    health: float = field(default=config.DOOR_HEALTH, init=False)

    def __post_init__(self) -> None:
        if (not isinstance(self.id, str) or not self.id.strip() or
                type(self.c) is not int or type(self.r) is not int):
            raise ValueError("Некорректный идентификатор или координаты двери")
        if self.state not in ("open", "closed"):
            raise ValueError(f"Некорректное состояние двери: {self.state}")
        if self.kind not in ("door", "window"):
            raise ValueError(f"Некорректный тип объекта: {self.kind}")
        if type(self.level) is not int or self.level not in (0, 1):
            raise ValueError(f"Некорректный уровень двери: {self.level}")
        self.initial_state = self.state
        self.health = self.max_health

    @property
    def max_health(self) -> float:
        return config.WINDOW_HEALTH if self.kind == "window" else config.DOOR_HEALTH

    @property
    def pos(self) -> Vec:
        return ((self.c + 0.5) * TILE, (self.r + 0.5) * TILE)

    @property
    def rect(self) -> Tuple[float, float, float, float]:
        return (self.c * TILE, self.r * TILE, TILE, TILE)


def default_doors() -> List[Door]:
    return [Door("long", 21, 2), Door("connector_b", 31, 14),
            Door("window_b", 30, 15, kind="window")]


@dataclass
class Cover:
    id: str
    c: int
    r: int
    material: str
    collapse_cells: Tuple[Tuple[int, int], ...] = ()
    health: float = field(init=False)
    broken: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        if (not isinstance(self.id, str) or not self.id.strip() or
                type(self.c) is not int or type(self.r) is not int or
                not isinstance(self.material, str) or self.material not in config.COVER_MATERIALS):
            raise ValueError("Некорректное разрушаемое укрытие")
        if (not isinstance(self.collapse_cells, tuple) or
                any(not isinstance(cell, tuple) or len(cell) != 2 or
                    any(type(value) is not int for value in cell) for cell in self.collapse_cells) or
                len(set(self.collapse_cells)) != len(self.collapse_cells) or
                (self.material == "support") != bool(self.collapse_cells)):
            raise ValueError("Некорректные клетки обвала опоры")
        self.health = config.COVER_MATERIALS[self.material]["health"]

    @property
    def pos(self) -> Vec:
        return ((self.c + 0.5) * TILE, (self.r + 0.5) * TILE)

    @property
    def rect(self) -> Tuple[float, float, float, float]:
        return (self.c * TILE, self.r * TILE, TILE, TILE)


def default_covers() -> List[Cover]:
    return [Cover("wood_a", 6, 6, "wood"), Cover("plaster_b", 34, 17, "plaster"),
            Cover("barrel_long", 9, 2, "barrel"), Cover("gas_mid", 27, 12, "gas"),
            Cover("alarm_b", 35, 18, "alarm")]


def _carve(grid: List[List[int]], c0: int, r0: int, c1: int, r1: int) -> None:
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            if 0 <= c < COLS and 0 <= r < ROWS:
                grid[r][c] = EMPTY


def _fill(grid: List[List[int]], c0: int, r0: int, c1: int, r1: int, tile: int) -> None:
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            if 0 <= c < COLS and 0 <= r < ROWS:
                grid[r][c] = tile


def build_tiles() -> List[List[int]]:
    """Собирает тайловую карту «Даст-лайт»."""
    grid = [[SOLID for _ in range(COLS)] for _ in range(ROWS)]

    # --- Комнаты и коридоры -------------------------------------------------
    _carve(grid, 31, 1, 38, 5)     # спавн T (верхний правый)
    _carve(grid, 1, 18, 8, 22)     # спавн CT (нижний левый)
    _carve(grid, 2, 2, 9, 7)       # плент A (верхний левый)
    _carve(grid, 28, 16, 37, 21)   # плент B (нижний правый)

    _carve(grid, 9, 1, 31, 3)      # верхняя линия (long)
    _carve(grid, 1, 11, 38, 13)    # центр (mid)
    _carve(grid, 8, 20, 28, 22)    # нижняя линия
    _carve(grid, 36, 5, 38, 16)    # правый коридор
    _carve(grid, 1, 7, 2, 11)      # левый коридор (верх)
    _carve(grid, 1, 13, 2, 18)     # левый коридор (низ)
    _carve(grid, 19, 3, 21, 11)    # коннектор top -> mid
    _carve(grid, 14, 13, 16, 20)   # коннектор mid -> bottom
    _carve(grid, 4, 7, 6, 11)      # A -> mid
    _carve(grid, 30, 13, 33, 16)   # B -> mid

    # --- Твёрдые укрытия ----------------------------------------------------
    _fill(grid, 4, 4, 5, 5, SOLID)     # ящики на A
    _fill(grid, 7, 5, 8, 5, SOLID)
    _fill(grid, 32, 18, 33, 19, SOLID)  # ящики на B
    _fill(grid, 29, 17, 30, 17, SOLID)
    _fill(grid, 35, 19, 35, 20, SOLID)
    _fill(grid, 12, 11, 13, 11, SOLID)  # укрытия в центре
    _fill(grid, 24, 12, 25, 13, SOLID)
    _fill(grid, 33, 11, 34, 11, SOLID)
    _fill(grid, 14, 1, 15, 1, SOLID)    # укрытия на long
    _fill(grid, 25, 2, 26, 2, SOLID)
    _fill(grid, 19, 21, 20, 21, SOLID)  # укрытия внизу
    _fill(grid, 24, 22, 25, 22, SOLID)
    _fill(grid, 34, 2, 35, 2, SOLID)    # ящик на спавне T
    _fill(grid, 3, 20, 4, 20, SOLID)    # ящик на спавне CT
    _fill(grid, 37, 9, 38, 10, SOLID)   # правый коридор
    _fill(grid, 1, 9, 1, 10, SOLID)     # левый коридор

    # --- Простреливаемые укрытия (дерево) ----------------------------------
    _fill(grid, 4, 3, 6, 3, PENETRABLE)   # деревянный забор на A
    _fill(grid, 31, 17, 33, 17, PENETRABLE)  # забор на B
    _fill(grid, 20, 12, 22, 12, PENETRABLE)  # забор в центре
    _fill(grid, 17, 2, 19, 2, PENETRABLE)    # забор на long
    _fill(grid, 37, 12, 37, 12, PENETRABLE)  # окно в правом коридоре
    _fill(grid, 22, 20, 23, 20, PENETRABLE)  # забор внизу

    # --- Рамка --------------------------------------------------------------
    for c in range(COLS):
        grid[0][c] = SOLID
        grid[ROWS - 1][c] = SOLID
    for r in range(ROWS):
        grid[r][0] = SOLID
        grid[r][COLS - 1] = SOLID
    return grid


def merge_tiles(grid: List[List[int]], tile_type: int) -> List[Wall]:
    """Жадно объединяет тайлы одного типа в прямоугольники."""
    used = [[False] * COLS for _ in range(ROWS)]
    walls: List[Wall] = []
    for r in range(ROWS):
        for c in range(COLS):
            if used[r][c] or grid[r][c] != tile_type:
                continue
            c2 = c
            while c2 + 1 < COLS and not used[r][c2 + 1] and grid[r][c2 + 1] == tile_type:
                c2 += 1
            r2 = r
            while r2 + 1 < ROWS:
                row_ok = True
                for cc in range(c, c2 + 1):
                    if used[r2 + 1][cc] or grid[r2 + 1][cc] != tile_type:
                        row_ok = False
                        break
                if not row_ok:
                    break
                r2 += 1
            for rr in range(r, r2 + 1):
                for cc in range(c, c2 + 1):
                    used[rr][cc] = True
            walls.append(
                Wall(c * TILE, r * TILE, (c2 - c + 1) * TILE, (r2 - r + 1) * TILE,
                     penetrable=(tile_type == PENETRABLE))
            )
    return walls


@dataclass
class GameMap:
    tiles: List[List[int]] = field(default_factory=build_tiles)
    walls: List[Wall] = field(init=False)
    sites: List[Site] = field(default_factory=lambda: [
        Site("A", 6.5 * TILE, 5.5 * TILE, config.BOMB_PLANT_RADIUS),
        Site("B", 31.5 * TILE, 19.5 * TILE, config.BOMB_PLANT_RADIUS),
    ])
    attack_spawns: List[Vec] = field(default_factory=lambda: [
        (31.6 * TILE + i * 42.0, 3.6 * TILE) for i in range(config.MAX_TEAM_SIZE + 1)
    ])
    defense_spawns: List[Vec] = field(default_factory=lambda: [
        (1.8 * TILE + i * 42.0, 19.1 * TILE) for i in range(config.MAX_TEAM_SIZE + 1)
    ])
    doors: List[Door] = field(default_factory=list)
    covers: List[Cover] = field(default_factory=list)
    levels: List[List[int]] = field(default_factory=lambda: [[0] * COLS for _ in range(ROWS)])
    ladders: List[Ladder] = field(default_factory=list)
    attack_spawn_levels: Optional[List[int]] = None
    defense_spawn_levels: Optional[List[int]] = None

    def __post_init__(self) -> None:
        self._legacy_surface = False
        if (len(self.levels) != ROWS or
                any(len(row) != COLS or any(type(level) is not int or level not in (0, 1)
                                            for level in row) for row in self.levels)):
            raise ValueError(f"Карта высот должна содержать {ROWS} строк по {COLS} значений 0 или 1")
        ids = set()
        cells = set()
        for item in [*self.doors, *self.covers]:
            cell = (item.c, item.r)
            if (not item.id or item.id in ids or cell in cells or
                    not (1 <= item.c < COLS - 1 and 1 <= item.r < ROWS - 1) or
                    self.tiles[item.r][item.c] != EMPTY):
                raise ValueError(f"Некорректный динамический объект: {item.id}")
            ids.add(item.id)
            cells.add(cell)
            if isinstance(item, Door) and item.level == 1 and self.levels[item.r][item.c] != 1:
                raise ValueError(f"Для двери нет верхней площадки: {item.id}")
        collapse_cells = {cell for cover in self.covers for cell in cover.collapse_cells}
        for c, r in collapse_cells:
            if (not (1 <= c < COLS - 1 and 1 <= r < ROWS - 1) or
                    self.tiles[r][c] != EMPTY or (c, r) in cells or
                    any(circle_rect_overlap(site.pos, site.radius, (c * TILE, r * TILE, TILE, TILE))
                        for site in self.sites)):
                raise ValueError(f"Некорректная клетка обвала: {(c, r)}")
        if collapse_cells:
            for level in (0, 1):
                floor_cells = {(c, r) for r in range(1, ROWS - 1)
                               for c in range(1, COLS - 1)
                               if self.tiles[r][c] == EMPTY and
                               (level == 0 or self.levels[r][c] == 1)}
                if floor_cells and not floor_cells - collapse_cells - cells:
                    raise ValueError(f"Нет безопасной клетки для этажа {level}")
        self.static_walls = merge_tiles(self.tiles, SOLID) + merge_tiles(self.tiles, PENETRABLE)
        self._refresh_doors()
        self._validate_spawns()
        for site in self.sites:
            if (type(site.level) is not int or site.level not in (0, 1) or
                    (site.level == 1 and not self.walkable_circle(
                        *site.pos, config.PLAYER_RADIUS, site.level))):
                raise ValueError(f"Некорректный уровень точки: {site.name}")
        ladder_ids = set()
        for ladder in self.ladders:
            if (not isinstance(ladder.id, str) or not ladder.id.strip() or ladder.id in ladder_ids or
                    any(len(cell) != 2 or any(type(value) is not int for value in cell)
                        for cell in (ladder.lower, ladder.upper))):
                raise ValueError("Некорректный идентификатор или координаты лестницы")
            ladder_ids.add(ladder.id)
            lc, lr = ladder.lower
            uc, ur = ladder.upper
            if (abs(lc - uc) + abs(lr - ur) != 1 or
                    not self.tile_walkable(lc, lr) or not self.tile_walkable(uc, ur) or
                    self.levels[ur][uc] != 1 or
                    not self.walkable_circle((lc + 0.5) * TILE, (lr + 0.5) * TILE,
                                             config.PLAYER_RADIUS + 1, 0) or
                    not self.walkable_circle((uc + 0.5) * TILE, (ur + 0.5) * TILE,
                                             config.PLAYER_RADIUS + 1, 1)):
                raise ValueError(f"Некорректные площадки лестницы: {ladder.id}")

    def _refresh_doors(self) -> None:
        self.closed_door_cells = {(door.c, door.r) for door in self.doors
                                  if door.state == "closed"}
        self.opaque_door_cells = {(door.c, door.r) for door in self.doors
                                  if door.state == "closed" and door.kind == "door"}
        cover_cells = {(cover.c, cover.r) for cover in self.covers if not cover.broken}
        self.rubble_cells = {cell for cover in self.covers if cover.broken
                             for cell in cover.collapse_cells}
        self.blocked_cells = self.closed_door_cells | cover_cells | self.rubble_cells
        self.opaque_cells = self.opaque_door_cells | cover_cells | self.rubble_cells
        self.walls = self.static_walls + [
            Wall(*door.rect, penetrable=door.kind == "window",
                 transparent=door.kind == "window")
            for door in self.doors if door.state == "closed"
        ] + [Wall(*cover.rect, penetrable=config.COVER_MATERIALS[cover.material]["damage_mult"] > 0)
             for cover in self.covers if not cover.broken] + [
            Wall(c * TILE, r * TILE, TILE, TILE) for c, r in sorted(self.rubble_cells)
        ]
        self.wall_rects = [wall.rect for wall in self.walls]

    def set_door_state(self, door: Door, state: str) -> None:
        if not any(item is door for item in self.doors) or state not in ("open", "closed", "broken"):
            raise ValueError("Некорректная дверь или состояние")
        door.state = state
        if state == "broken":
            door.health = 0.0
        self._refresh_doors()

    def reset_doors(self) -> None:
        for door in self.doors:
            door.state = door.initial_state
            door.health = door.max_health
        for cover in self.covers:
            cover.health = config.COVER_MATERIALS[cover.material]["health"]
            cover.broken = False
        self._refresh_doors()

    def destroy_cover(self, cover: Cover) -> None:
        if not any(item is cover for item in self.covers):
            raise ValueError("Неизвестное укрытие")
        cover.health = 0.0
        cover.broken = True
        self._refresh_doors()

    # ------------------------------------------------------------------
    # Свойства
    # ------------------------------------------------------------------
    @property
    def width(self) -> float:
        return COLS * TILE

    @property
    def height(self) -> float:
        return ROWS * TILE

    @property
    def tile_size(self) -> int:
        return TILE

    # ------------------------------------------------------------------
    # Тайлы и проходимость
    # ------------------------------------------------------------------
    def tile_at(self, x: float, y: float) -> int:
        c = int(x // TILE)
        r = int(y // TILE)
        if 0 <= c < COLS and 0 <= r < ROWS:
            return SOLID if (c, r) in self.blocked_cells else self.tiles[r][c]
        return SOLID

    def level_at(self, x: float, y: float) -> int:
        c, r = int(x // TILE), int(y // TILE)
        if not (0 <= c < COLS and 0 <= r < ROWS):
            raise ValueError("Координаты вне карты")
        return self.levels[r][c]

    def tile_walkable(self, c: int, r: int) -> bool:
        if not (0 <= c < COLS and 0 <= r < ROWS):
            return False
        return self.tiles[r][c] == EMPTY and (c, r) not in self.blocked_cells

    def tile_transparent(self, c: int, r: int) -> bool:
        """Проверяет проницаемость клетки для зрения, независимо от движения."""
        return (0 <= c < COLS and 0 <= r < ROWS and self.tiles[r][c] == EMPTY
                and (c, r) not in self.opaque_cells)

    def walkable_circle(self, x: float, y: float, radius: float = config.PLAYER_RADIUS,
                        level: Optional[int] = None) -> bool:
        if level is not None and (type(level) is not int or level not in (0, 1)):
            raise ValueError("Неизвестный уровень высоты")
        if x < radius or y < radius or x > self.width - radius or y > self.height - radius:
            return False
        # Проверяем только тайлы вокруг круга — это в разы дешевле обхода
        # всех объединённых стен.
        c0 = int((x - radius) // TILE)
        c1 = int((x + radius) // TILE)
        r0 = int((y - radius) // TILE)
        r1 = int((y + radius) // TILE)
        tiles = self.tiles
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                if (0 <= c < COLS and 0 <= r < ROWS and
                        (tiles[r][c] != EMPTY or (c, r) in self.blocked_cells or
                         (level == 1 and self.levels[r][c] != 1) or
                         (self._legacy_surface and level == 0 and self.levels[r][c] != 0))):
                    rect = (c * TILE, r * TILE, TILE, TILE)
                    if circle_rect_overlap((x, y), radius, rect):
                        return False
        return True

    def nav_grid(self) -> List[List[int]]:
        return [[int(self.tile_walkable(c, r)) for c in range(COLS)] for r in range(ROWS)]

    # ------------------------------------------------------------------
    # Спавны и пленты
    # ------------------------------------------------------------------
    def _validate_spawns(self) -> None:
        for side, points in (("attack", self.attack_spawns), ("defense", self.defense_spawns)):
            levels = self.spawn_levels_for(side)
            if len(levels) != len(points) or any(type(level) is not int or level not in (0, 1)
                                                 for level in levels):
                raise ValueError(f"Некорректные уровни точек спавна {side}")
            for i, (x, y) in enumerate(points):
                if not self.walkable_circle(x, y, config.PLAYER_RADIUS + 1, levels[i]):
                    raise ValueError(f"Некорректная точка спавна {side}[{i}]: {(x, y)}")

    def spawns_for(self, side: str) -> List[Vec]:
        return list(self.attack_spawns if side == config.ATTACK else self.defense_spawns)

    def spawn_levels_for(self, side: str) -> List[int]:
        levels = self.attack_spawn_levels if side == config.ATTACK else self.defense_spawn_levels
        return list(levels) if levels is not None else [0] * len(self.spawns_for(side))

    def site_at(self, pos: Vec) -> Optional[Site]:
        for site in self.sites:
            if v_dist(pos, site.pos) <= site.radius:
                return site
        return None

    def site_by_name(self, name: str) -> Optional[Site]:
        for site in self.sites:
            if site.name == name:
                return site
        return None

    # ------------------------------------------------------------------
    # Обзор и рейкасты
    # ------------------------------------------------------------------
    def ray_hits(self, a: Vec, b: Vec) -> List[Tuple[float, Wall]]:
        hits: List[Tuple[float, Wall]] = []
        walls = self.walls
        for index, rect in enumerate(self.wall_rects):
            t = segment_rect_t(a, b, rect)
            if t is not None:
                hits.append((t[0], walls[index]))
        hits.sort(key=lambda item: item[0])
        return hits

    def first_wall(self, a: Vec, b: Vec) -> Optional[Tuple[float, Wall]]:
        best: Optional[Tuple[float, Wall]] = None
        walls = self.walls
        for index, rect in enumerate(self.wall_rects):
            t = segment_rect_t(a, b, rect)
            if t is not None and (best is None or t[0] < best[0]):
                best = (t[0], walls[index])
        return best

    def los_clear(self, a: Vec, b: Vec, smokes: Sequence[Smoke] = (),
                  ignored_door: Optional[Union[Door, Cover]] = None,
                  ignored_cell: Optional[Tuple[int, int]] = None) -> bool:
        """Есть ли прямая видимость между точками (стены и дым блокируют).

        Трассировка идёт по тайловой сетке (DDA), а не по объединённым
        прямоугольникам: тайлов меньше, и проверка типа клетки дешевле
        пересечения отрезка с AABB.
        """
        if ignored_door is not None:
            ignored_cell = (ignored_door.c, ignored_door.r)
        x0, y0 = a
        x1, y1 = b
        dx = x1 - x0
        dy = y1 - y0
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            tiles = self.tiles
            c, r = int(x0 // TILE), int(y0 // TILE)
            if (0 <= c < COLS and 0 <= r < ROWS and
                    (tiles[r][c] != EMPTY or
                     ((c, r) in self.opaque_cells and
                      (ignored_cell is None or (c, r) != ignored_cell)))):
                return False
            return True

        c = int(x0 // TILE)
        r = int(y0 // TILE)
        step_c = 1 if dx > 0 else -1
        step_r = 1 if dy > 0 else -1
        inf = float("inf")
        t_max_x = (((c + (1 if dx > 0 else 0)) * TILE - x0) / dx) if abs(dx) > 1e-9 else inf
        t_max_y = (((r + (1 if dy > 0 else 0)) * TILE - y0) / dy) if abs(dy) > 1e-9 else inf
        t_delta_x = abs(TILE / dx) if abs(dx) > 1e-9 else inf
        t_delta_y = abs(TILE / dy) if abs(dy) > 1e-9 else inf

        tiles = self.tiles
        for _ in range(COLS + ROWS + 2):
            if not (0 <= c < COLS and 0 <= r < ROWS):
                break
            if (tiles[r][c] != EMPTY or
                    ((c, r) in self.opaque_cells and
                     (ignored_cell is None or (c, r) != ignored_cell))):
                return False
            if t_max_x < t_max_y:
                if t_max_x > 1.0:
                    break
                c += step_c
                t_max_x += t_delta_x
            else:
                if t_max_y > 1.0:
                    break
                r += step_r
                t_max_y += t_delta_y

        for smoke in smokes:
            if segment_circle_intersects(a, b, (smoke.x, smoke.y), smoke.radius):
                return False
        return True

    def point_clear(self, pos: Vec, radius: float = 9.0) -> bool:
        return self.walkable_circle(pos[0], pos[1], radius)

    # ------------------------------------------------------------------
    # Отладка
    # ------------------------------------------------------------------
    def ascii(self) -> str:
        chars = {EMPTY: ".", SOLID: "#", PENETRABLE: "="}
        return "\n".join("".join(chars[t] for t in row) for row in self.tiles)


def create_map() -> GameMap:
    return GameMap()
