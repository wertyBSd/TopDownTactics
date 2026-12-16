"""Статическая отрисовка карты «Верона, Италия».

Карта остаётся той же тайловой сеткой 40x24 (это важно для физики,
рейкастов и ботов), но рисуется как старый итальянский город: брусчатка,
черепичные крыши, каменные стены, деревянные ограды, фонтаны, кафе,
кипарисы и фонари. Вся тяжёлая работа выполняется один раз и кэшируется
рендерером, поэтому на каждый кадр остаётся только динамика.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Sequence, Tuple

import pygame

from engine.map import COLS, EMPTY, ROWS, SOLID, TILE, GameMap, Wall

MAP_W = COLS * TILE
MAP_H = ROWS * TILE

CITY_NAME = "ВЕРОНА"
COUNTRY = "ИТАЛИЯ"
MAP_LABEL = f"{CITY_NAME} · {COUNTRY}"

# ---------------------------------------------------------------------------
# Палитра
# ---------------------------------------------------------------------------
VOID = (10, 9, 12)
COBBLE_BASE = (79, 74, 65)
COBBLE_STONES = ((108, 100, 86), (101, 94, 81), (115, 106, 90), (93, 87, 76))
SIDEWALK = (176, 161, 132)
SIDEWALK_EDGE = (138, 125, 102)
STONE_WALL = (148, 134, 108)
STONE_DARK = (106, 95, 78)
ROOF_COLORS = ((176, 84, 58), (192, 100, 66), (162, 76, 52),
               (201, 114, 76), (150, 70, 50), (186, 94, 60))
WOOD = (112, 78, 46)
WOOD_DARK = (76, 53, 33)
WOOD_LIGHT = (156, 114, 70)
GREEN_DARK = (43, 70, 42)
GREEN = (62, 95, 52)
GREEN_LIGHT = (91, 129, 64)
FLOWER = (208, 98, 102)
WATER = (72, 116, 122)
WATER_LIGHT = (126, 168, 168)
TERRACOTTA = (172, 92, 64)
CREAM = (226, 212, 182)

Color = Tuple[int, int, int]


def _shade(color: Sequence[int], factor: float) -> Color:
    return tuple(max(0, min(255, int(c * factor))) for c in color[:3])  # type: ignore[return-value]


def _hash(*parts: int) -> int:
    """Быстрый детерминированный хеш: одинаковый рисунок при каждом запуске."""
    value = 2166136261
    for part in parts:
        value ^= int(part) & 0xFFFFFFFF
        value = (value * 16777619) & 0xFFFFFFFF
        value ^= value >> 13
    return value & 0xFFFFFFFF


def _rng(*parts: int) -> random.Random:
    return random.Random(_hash(*parts))


# ---------------------------------------------------------------------------
# Отрисовщик
# ---------------------------------------------------------------------------
class CityPainter:
    def __init__(self, game_map: GameMap, fonts) -> None:
        self.map = game_map
        self.fonts = fonts
        self.area_by_cell = self._solid_components()
        self.solid_walls: List[Wall] = [w for w in game_map.static_walls if not w.penetrable]
        self.wood_walls: List[Wall] = [w for w in game_map.static_walls if w.penetrable]
        self.buildings: List[Wall] = []
        self.city_walls: List[Wall] = []
        self.props: List[Wall] = []
        self._classify_walls()
        self.all_spawns: List[Tuple[float, float]] = [
            (float(x), float(y))
            for side in ("attack", "defense")
            for x, y in game_map.spawns_for(side)
        ]
        self.decor = self._plan_decor()

    # ------------------------------------------------------------------
    # Анализ тайлов
    # ------------------------------------------------------------------
    def _solid_components(self) -> Dict[Tuple[int, int], int]:
        tiles = self.map.tiles
        area: Dict[Tuple[int, int], int] = {}
        seen = [[False] * COLS for _ in range(ROWS)]
        for r in range(ROWS):
            for c in range(COLS):
                if tiles[r][c] != SOLID or seen[r][c]:
                    continue
                stack = [(r, c)]
                seen[r][c] = True
                cells: List[Tuple[int, int]] = []
                while stack:
                    rr, cc = stack.pop()
                    cells.append((rr, cc))
                    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nr, nc = rr + dr, cc + dc
                        if (0 <= nr < ROWS and 0 <= nc < COLS
                                and tiles[nr][nc] == SOLID and not seen[nr][nc]):
                            seen[nr][nc] = True
                            stack.append((nr, nc))
                for cell in cells:
                    area[cell] = len(cells)
        return area

    def _classify_walls(self) -> None:
        for wall in self.solid_walls:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            border = (rect.x <= 1 or rect.y <= 1
                      or rect.right >= MAP_W - 1 or rect.bottom >= MAP_H - 1)
            if border and min(rect.w, rect.h) <= TILE + 1:
                self.city_walls.append(wall)
                continue
            cell = (int(wall.y // TILE), int(wall.x // TILE))
            if self.area_by_cell.get(cell, 99) <= 4:
                self.props.append(wall)
            else:
                self.buildings.append(wall)

    # ------------------------------------------------------------------
    # Публичная точка входа
    # ------------------------------------------------------------------
    def paint(self) -> pygame.Surface:
        surface = pygame.Surface((MAP_W, MAP_H))
        surface.fill(VOID)
        self._draw_ground(surface)
        self._draw_site_plazas(surface)
        self._draw_ground_details(surface)
        self._draw_sidewalks(surface)
        self._draw_shadows(surface)
        self._draw_light_pools(surface)
        self._draw_city_walls(surface)
        self._draw_buildings(surface)
        self._draw_wood(surface)
        self._draw_props(surface)
        self._draw_spawn_marks(surface)
        self._draw_decor(surface)
        self._draw_vignette(surface)
        return surface

    # ------------------------------------------------------------------
    # Земля: брусчатка, площади, мелкие детали
    # ------------------------------------------------------------------
    def _draw_ground(self, surface: pygame.Surface) -> None:
        tiles = self.map.tiles
        for r in range(ROWS):
            for c in range(COLS):
                if tiles[r][c] != EMPTY:
                    continue
                x0, y0 = c * TILE, r * TILE
                pygame.draw.rect(surface, COBBLE_BASE, (x0, y0, TILE, TILE))
                for sy in range(2):
                    for sx in range(2):
                        rnd = _rng(r, c, sx, sy)
                        jx = rnd.randint(-1, 1)
                        jy = rnd.randint(-1, 1)
                        color = COBBLE_STONES[rnd.randrange(len(COBBLE_STONES))]
                        rect = pygame.Rect(x0 + sx * 16 + 2 + jx,
                                           y0 + sy * 16 + 2 + jy, 13, 13)
                        pygame.draw.rect(surface, color, rect, border_radius=3)
                        pygame.draw.line(surface, _shade(color, 1.18),
                                         (rect.x + 2, rect.y + 1),
                                         (rect.right - 3, rect.y + 1), 1)
                        pygame.draw.line(surface, _shade(color, 0.8),
                                         (rect.x + 2, rect.bottom - 2),
                                         (rect.right - 3, rect.bottom - 2), 1)
                if _hash(r, c, 17) % 29 == 0:
                    pygame.draw.rect(surface, _shade(COBBLE_BASE, 0.82),
                                     (x0 + 5, y0 + 5, 22, 22), border_radius=3)

    def _draw_site_plazas(self, surface: pygame.Surface) -> None:
        for site in self.map.sites:
            cx, cy = int(site.x), int(site.y)
            radius = int(site.radius)
            pygame.draw.circle(surface, (190, 176, 146), (cx, cy), radius)
            pygame.draw.circle(surface, (205, 191, 161), (cx, cy), radius - 5)
            pygame.draw.circle(surface, (160, 146, 118), (cx, cy), radius, 3)
            # Радиальный рисунок плитки.
            for i in range(24):
                angle = i * math.tau / 24.0
                if i % 2 == 0:
                    continue
                x1 = cx + math.cos(angle) * 34
                y1 = cy + math.sin(angle) * 34
                x2 = cx + math.cos(angle) * (radius - 10)
                y2 = cy + math.sin(angle) * (radius - 10)
                pygame.draw.line(surface, (176, 162, 132), (x1, y1), (x2, y2), 1)
            pygame.draw.circle(surface, (170, 156, 128), (cx, cy), radius - 8, 1)
            pygame.draw.circle(surface, (170, 156, 128), (cx, cy), 44, 2)
            pygame.draw.circle(surface, (199, 185, 155), (cx, cy), 35)
            pygame.draw.circle(surface, TERRACOTTA, (cx, cy), 28)
            pygame.draw.circle(surface, _shade(TERRACOTTA, 1.25), (cx, cy), 28, 2)
            letter = self.fonts.huge.render(site.name, True, CREAM)
            surface.blit(letter, letter.get_rect(center=(cx, cy - 2)))
            # Небольшие декоративные ромбы по сторонам.
            for angle in (0.0, math.pi / 2, math.pi, 3 * math.pi / 2):
                px = cx + math.cos(angle) * (radius - 15)
                py = cy + math.sin(angle) * (radius - 15)
                points = [(px, py - 4), (px + 4, py), (px, py + 4), (px - 4, py)]
                pygame.draw.polygon(surface, (168, 154, 126), points)

    def _near_site(self, x: float, y: float, margin: float = 0.0) -> bool:
        for site in self.map.sites:
            if math.hypot(x - site.x, y - site.y) <= site.radius + margin:
                return True
        return False

    def _draw_ground_details(self, surface: pygame.Surface) -> None:
        for r in range(ROWS):
            for c in range(COLS):
                if self.map.tiles[r][c] != EMPTY:
                    continue
                h = _hash(r, c, 71)
                if h % 53 == 0:
                    rnd = _rng(r, c, 3)
                    x = c * TILE + 16 + rnd.randint(-7, 7)
                    y = r * TILE + 16 + rnd.randint(-7, 7)
                    if self._near_site(x, y, -12):
                        continue
                    pygame.draw.circle(surface, (57, 55, 51), (x, y), 6)
                    pygame.draw.circle(surface, (102, 97, 88), (x, y), 6, 1)
                    for dx, dy in ((-2, -2), (2, -2), (-2, 2), (2, 2)):
                        pygame.draw.circle(surface, (40, 39, 37), (x + dx, y + dy), 1)
                elif h % 71 == 0:
                    rnd = _rng(r, c, 5)
                    x = c * TILE + 16 + rnd.randint(-6, 6)
                    y = r * TILE + 16 + rnd.randint(-6, 6)
                    if self._near_site(x, y, 4):
                        continue
                    pygame.draw.ellipse(surface, (66, 80, 84),
                                        (x - 12, y - 6, 24, 12))
                    pygame.draw.ellipse(surface, (116, 138, 142),
                                        (x - 7, y - 4, 10, 4))
                elif h % 31 == 0:
                    rnd = _rng(r, c, 7)
                    x = c * TILE + rnd.randint(4, 28)
                    y = r * TILE + rnd.randint(4, 28)
                    color = (132, 112, 62) if h % 3 else (94, 118, 58)
                    pygame.draw.line(surface, color, (x, y), (x + 3, y + 2), 1)
        # Трещины на брусчатке.
        for r, c in ((6, 24), (14, 10), (18, 32), (4, 17), (21, 3)):
            if not (0 <= r < ROWS and 0 <= c < COLS) or self.map.tiles[r][c] != EMPTY:
                continue
            rnd = _rng(r, c, 11)
            x = c * TILE + 8
            y = r * TILE + 8
            points = [(x, y)]
            for _ in range(4):
                x += rnd.randint(4, 9)
                y += rnd.randint(-4, 5)
                points.append((x, y))
            pygame.draw.lines(surface, (52, 49, 44), False, points, 1)

    def _draw_sidewalks(self, surface: pygame.Surface) -> None:
        for wall in self.buildings + self.city_walls:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            outer = rect.inflate(10, 10)
            inner = rect.inflate(5, 5)
            pygame.draw.rect(surface, SIDEWALK_EDGE, outer, border_radius=3)
            pygame.draw.rect(surface, SIDEWALK, inner, border_radius=2)

    def _draw_shadows(self, surface: pygame.Surface) -> None:
        layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        for wall in self.solid_walls:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            pygame.draw.rect(layer, (0, 0, 0, 42), rect.move(9, 11), border_radius=4)
            pygame.draw.rect(layer, (0, 0, 0, 30), rect.move(4, 5), border_radius=4)
        for wall in self.wood_walls:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            pygame.draw.rect(layer, (0, 0, 0, 34), rect.move(5, 6), border_radius=2)
        surface.blit(layer, (0, 0))

    def _draw_light_pools(self, surface: pygame.Surface) -> None:
        layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        for x, y in self.decor["lamps"]:
            for radius, alpha in ((46, 14), (31, 20), (18, 26)):
                pygame.draw.circle(layer, (255, 204, 126, alpha),
                                   (int(x), int(y)), radius)
        surface.blit(layer, (0, 0))

    # ------------------------------------------------------------------
    # Стены и крыши
    # ------------------------------------------------------------------
    def _draw_city_walls(self, surface: pygame.Surface) -> None:
        for wall in self.city_walls:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            pygame.draw.rect(surface, (132, 121, 100), rect)
            # Кладка: горизонтальные швы и смещённые вертикальные стыки.
            if rect.w >= rect.h:
                for y in range(rect.y + 7, rect.bottom, 10):
                    pygame.draw.line(surface, (112, 102, 84),
                                     (rect.x, y), (rect.right, y), 1)
                row = 0
                for y in range(rect.y, rect.bottom, 10):
                    offset = 0 if row % 2 else 9
                    for x in range(rect.x + offset, rect.right, 18):
                        pygame.draw.line(surface, (112, 102, 84),
                                         (x, y), (x, min(y + 10, rect.bottom)), 1)
                    row += 1
                pygame.draw.line(surface, (160, 147, 122),
                                 (rect.x, rect.y + 1), (rect.right, rect.y + 1), 2)
                pygame.draw.line(surface, (96, 87, 72),
                                 (rect.x, rect.bottom - 2), (rect.right, rect.bottom - 2), 2)
            else:
                for x in range(rect.x + 7, rect.right, 10):
                    pygame.draw.line(surface, (112, 102, 84),
                                     (x, rect.y), (x, rect.bottom), 1)
                col = 0
                for x in range(rect.x, rect.right, 10):
                    offset = 0 if col % 2 else 9
                    for y in range(rect.y + offset, rect.bottom, 18):
                        pygame.draw.line(surface, (112, 102, 84),
                                         (x, y), (min(x + 10, rect.right), y), 1)
                    col += 1
                pygame.draw.line(surface, (160, 147, 122),
                                 (rect.x + 1, rect.y), (rect.x + 1, rect.bottom), 2)
                pygame.draw.line(surface, (96, 87, 72),
                                 (rect.right - 2, rect.y), (rect.right - 2, rect.bottom), 2)
            # Зубцы со стороны города.
            rnd = _rng(rect.x, rect.y, rect.w, rect.h, 1)
            if rect.w >= rect.h and rect.h <= TILE + 1:
                inner_y = rect.bottom - 3
                for x in range(rect.x + 6, rect.right - 6, 26):
                    pygame.draw.rect(surface, (154, 141, 116),
                                     (x, inner_y - 5, 9, 7))
            elif rect.h > rect.w and rect.w <= TILE + 1:
                inner_x = rect.right - 3
                for y in range(rect.y + 6, rect.bottom - 6, 26):
                    pygame.draw.rect(surface, (154, 141, 116),
                                     (inner_x - 5, y, 7, 9))
            # Плющ.
            for _ in range(2):
                ix = rect.x + rnd.randint(6, max(7, rect.w - 8))
                iy = rect.y + rnd.randint(6, max(7, rect.h - 8))
                for _ in range(4):
                    pygame.draw.circle(surface, GREEN_DARK,
                                       (ix + rnd.randint(-4, 4),
                                        iy + rnd.randint(-4, 4)),
                                       rnd.randint(2, 4))
                    pygame.draw.circle(surface, GREEN,
                                       (ix + rnd.randint(-3, 3),
                                        iy + rnd.randint(-3, 3)), 2)

    def _draw_buildings(self, surface: pygame.Surface) -> None:
        for wall in self.buildings:
            self._draw_building(surface, wall)

    def _draw_building(self, surface: pygame.Surface, wall: Wall) -> None:
        rect = pygame.Rect(round(wall.x), round(wall.y),
                           round(wall.w), round(wall.h))
        rnd = _rng(rect.x, rect.y, rect.w, rect.h, 2)
        # Каменный цоколь квартала: он виден по краям крыш.
        pygame.draw.rect(surface, STONE_DARK, rect, border_radius=3)
        pygame.draw.rect(surface, STONE_WALL, rect.inflate(-4, -4),
                         border_radius=2)
        inner = rect.inflate(-8, -8)
        if inner.w < 18 or inner.h < 18:
            inner = rect.inflate(-3, -3)
        if inner.w < 6 or inner.h < 6:
            pygame.draw.rect(surface, STONE_WALL, rect, border_radius=2)
            return

        # Квартал разбивается на отдельные домики, как в старом городе:
        # у каждого своя крыша, скат, труба и немного своего цвета.
        cols = max(1, int(round(inner.w / 92)))
        rows = max(1, int(round(inner.h / 78)))
        cell_w = inner.w / cols
        cell_h = inner.h / rows
        for gy in range(rows):
            for gx in range(cols):
                house = pygame.Rect(
                    round(inner.x + gx * cell_w),
                    round(inner.y + gy * cell_h),
                    max(6, round(cell_w)),
                    max(6, round(cell_h)),
                ).inflate(-4, -4)
                if house.w < 10 or house.h < 10:
                    continue
                self._draw_house(surface, house, rnd)

    def _draw_house(self, surface: pygame.Surface, house: pygame.Rect,
                    rnd: random.Random) -> None:
        base = ROOF_COLORS[rnd.randrange(len(ROOF_COLORS))]
        # Терраса вместо ската: светлый камень, низкий парапет, зелень.
        if rnd.random() < 0.10 and house.w > 26 and house.h > 26:
            pygame.draw.rect(surface, _shade(base, 0.6), house,
                             border_radius=2)
            pygame.draw.rect(surface, SIDEWALK, house.inflate(-4, -4),
                             border_radius=2)
            pygame.draw.rect(surface, SIDEWALK_EDGE,
                             house.inflate(-4, -4), 2, border_radius=2)
            for _ in range(3):
                px = rnd.randint(house.x + 8, max(house.x + 9, house.right - 8))
                py = rnd.randint(house.y + 8, max(house.y + 9, house.bottom - 8))
                pygame.draw.circle(surface, GREEN_DARK, (px + 1, py + 1), 4)
                pygame.draw.circle(surface, GREEN, (px, py), 4)
                pygame.draw.circle(surface, FLOWER, (px + 1, py - 1), 1)
            return

        # Скат: тёмный свес, затем черепица.
        pygame.draw.rect(surface, _shade(base, 0.5), house, border_radius=2)
        roof = house.inflate(-3, -3)
        pygame.draw.rect(surface, base, roof, border_radius=2)
        surface.set_clip(roof)
        tile_dark = _shade(base, 0.78)
        tile_light = _shade(base, 1.12)
        for y in range(roof.y + 4, roof.bottom, 6):
            pygame.draw.line(surface, tile_dark, (roof.x, y), (roof.right, y), 1)
            pygame.draw.line(surface, tile_light,
                             (roof.x, y + 1), (roof.right, y + 1), 1)
        offset = 0
        for y in range(roof.y, roof.bottom, 6):
            for x in range(roof.x + offset, roof.right, 11):
                pygame.draw.line(surface, _shade(base, 0.86),
                                 (x, y), (x, min(y + 6, roof.bottom)), 1)
            offset = 5 - offset
        surface.set_clip(None)

        # Конёк вдоль длинной стороны и блики на скатах.
        if roof.w >= roof.h:
            ridge_y = roof.centery
            pygame.draw.line(surface, _shade(base, 1.22),
                             (roof.x + 3, ridge_y), (roof.right - 4, ridge_y), 2)
            pygame.draw.line(surface, _shade(base, 0.62),
                             (roof.x + 3, roof.bottom - 2),
                             (roof.right - 4, roof.bottom - 2), 1)
        else:
            ridge_x = roof.centerx
            pygame.draw.line(surface, _shade(base, 1.22),
                             (ridge_x, roof.y + 3), (ridge_x, roof.bottom - 4), 2)
            pygame.draw.line(surface, _shade(base, 0.62),
                             (roof.right - 2, roof.y + 3),
                             (roof.right - 2, roof.bottom - 4), 1)
        pygame.draw.rect(surface, _shade(base, 0.55), roof, 1, border_radius=2)

        self._draw_roof_details(surface, roof, rnd)

    def _draw_roof_details(self, surface: pygame.Surface,
                           roof: pygame.Rect, rnd: random.Random) -> None:
        if roof.w < 22 or roof.h < 22:
            return
        kinds = ["chimney", "chimney", "vent", "skylight"]
        if roof.w > 60 and roof.h > 50:
            kinds += ["antenna", "laundry", "chimney"]
        count = 1 + rnd.randint(0, 1) + (1 if roof.w > 54 else 0)
        for _ in range(count):
            kind = kinds[rnd.randrange(len(kinds))]
            margin = 9
            x = rnd.randint(roof.x + margin,
                            max(roof.x + margin, roof.right - margin))
            y = rnd.randint(roof.y + margin,
                            max(roof.y + margin, roof.bottom - margin))
            if kind == "chimney":
                pygame.draw.rect(surface, (0, 0, 0), (x + 2, y + 2, 8, 10))
                pygame.draw.rect(surface, (140, 72, 52), (x, y, 8, 10))
                pygame.draw.rect(surface, (98, 48, 38), (x - 1, y - 2, 10, 4))
                pygame.draw.rect(surface, (216, 198, 166), (x + 2, y + 3, 2, 2))
            elif kind == "skylight":
                pygame.draw.rect(surface, (48, 44, 40), (x, y, 12, 8))
                pygame.draw.rect(surface, (96, 138, 152), (x + 2, y + 2, 8, 4))
                pygame.draw.line(surface, (180, 212, 218),
                                 (x + 3, y + 3), (x + 7, y + 3), 1)
            elif kind == "vent":
                pygame.draw.rect(surface, (98, 94, 88), (x, y, 9, 6))
                pygame.draw.rect(surface, (60, 58, 54), (x, y, 9, 6), 1)
                for dx in (2, 5):
                    pygame.draw.line(surface, (60, 58, 54),
                                     (x + dx, y + 1), (x + dx, y + 4), 1)
            elif kind == "antenna":
                pygame.draw.circle(surface, (52, 50, 48), (x, y), 3)
                pygame.draw.line(surface, (182, 178, 168),
                                 (x - 6, y - 1), (x + 6, y - 1), 1)
                pygame.draw.line(surface, (182, 178, 168),
                                 (x, y - 5), (x, y + 5), 1)
            elif kind == "laundry":
                x1 = min(max(roof.x + 6, x - 17), roof.right - 40)
                y1 = min(max(roof.y + 6, y), roof.bottom - 6)
                x2 = x1 + 30
                pygame.draw.line(surface, (66, 62, 56), (x1, y1), (x2, y1), 1)
                for i, color in enumerate(((230, 222, 200), (178, 96, 86),
                                           (112, 140, 162))):
                    pygame.draw.rect(surface, color,
                                     (x1 + 4 + i * 9, y1 + 1, 6, 6))

    # ------------------------------------------------------------------
    # Дерево и мелкие объекты
    # ------------------------------------------------------------------
    def _draw_wood(self, surface: pygame.Surface) -> None:
        for wall in self.wood_walls:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            rnd = _rng(rect.x, rect.y, rect.w, rect.h, 3)
            pygame.draw.rect(surface, WOOD_DARK, rect, border_radius=1)
            inner = rect.inflate(-4, -4)
            if inner.w <= 0 or inner.h <= 0:
                continue
            pygame.draw.rect(surface, WOOD, inner, border_radius=1)
            if rect.w >= rect.h:
                for y in range(inner.y + 3, inner.bottom, 5):
                    pygame.draw.line(surface, WOOD_LIGHT,
                                     (inner.x + 1, y), (inner.right - 1, y), 1)
                    pygame.draw.line(surface, WOOD_DARK,
                                     (inner.x + 1, y + 2), (inner.right - 1, y + 2), 1)
                for x in range(inner.x + 4, inner.right, 26):
                    pygame.draw.rect(surface, WOOD_DARK, (x, rect.y, 4, rect.h))
            else:
                for x in range(inner.x + 3, inner.right, 5):
                    pygame.draw.line(surface, WOOD_LIGHT,
                                     (x, inner.y + 1), (x, inner.bottom - 1), 1)
                    pygame.draw.line(surface, WOOD_DARK,
                                     (x + 2, inner.y + 1), (x + 2, inner.bottom - 1), 1)
                for y in range(inner.y + 4, inner.bottom, 26):
                    pygame.draw.rect(surface, WOOD_DARK, (rect.x, y, rect.w, 4))
            # Плющ на ограде.
            for _ in range(2):
                ix = rect.x + rnd.randint(5, max(6, rect.w - 6))
                iy = rect.y + rnd.randint(3, max(4, rect.h - 4))
                for _ in range(3):
                    pygame.draw.circle(surface, GREEN_DARK,
                                       (ix + rnd.randint(-3, 3),
                                        iy + rnd.randint(-3, 3)), 2)
                pygame.draw.circle(surface, GREEN_LIGHT,
                                   (ix, iy), 1)

    def _prop_kind(self, rect: pygame.Rect) -> str:
        rnd = _rng(rect.x, rect.y, rect.w, rect.h, 4)
        if rect.w >= 56 and rect.h >= 56:
            return rnd.choice(("stall", "car", "fountain", "barrels"))
        if max(rect.w, rect.h) >= 80:
            return rnd.choice(("bench", "planter", "scooter", "crates"))
        return rnd.choice(("crates", "planter", "barrels", "bench"))

    def _draw_props(self, surface: pygame.Surface) -> None:
        for wall in self.props:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            # Тёмная брусчатая подушка: объект стоит на земле, а не в пустоте.
            pygame.draw.rect(surface, (77, 71, 62), rect.inflate(2, 2),
                             border_radius=3)
            pygame.draw.rect(surface, (55, 51, 45), rect.inflate(2, 2), 1,
                             border_radius=3)
            for i in range(0, rect.w, 16):
                pygame.draw.line(surface, (66, 61, 53),
                                 (rect.x + i, rect.y + 2),
                                 (rect.x + i, rect.bottom - 2), 1)
            kind = self._prop_kind(rect)
            if kind == "car":
                self._draw_car(surface, rect)
            elif kind == "stall":
                self._draw_stall(surface, rect)
            elif kind == "fountain":
                self._draw_fountain(surface, rect)
            elif kind == "barrels":
                self._draw_barrels(surface, rect)
            elif kind == "bench":
                self._draw_bench(surface, rect)
            elif kind == "scooter":
                self._draw_scooter(surface, rect)
            elif kind == "planter":
                self._draw_planter(surface, rect)
            else:
                self._draw_crates(surface, rect)

    def _draw_car(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        rnd = _rng(rect.x, rect.y, 41)
        body = rnd.choice(((178, 64, 54), (222, 194, 142), (74, 122, 132),
                           (196, 152, 54), (110, 118, 130)))
        pygame.draw.ellipse(surface, (24, 21, 19),
                            (rect.x + 5, rect.y + rect.h - 13,
                             rect.w - 8, 10))
        pygame.draw.rect(surface, body, rect.inflate(-8, -10), border_radius=7)
        pygame.draw.rect(surface, _shade(body, 1.2),
                         rect.inflate(-8, -10), 2, border_radius=7)
        inside = rect.inflate(-18, -22)
        pygame.draw.rect(surface, (58, 72, 78), inside, border_radius=4)
        pygame.draw.rect(surface, (106, 138, 146),
                         (inside.x, inside.y, inside.w, max(3, inside.h // 4)))
        pygame.draw.rect(surface, _shade(body, 0.72),
                         (inside.x, inside.bottom - max(3, inside.h // 4),
                          inside.w, max(3, inside.h // 4)))
        for cx, cy in ((rect.x + 3, rect.y + 8), (rect.right - 9, rect.y + 8),
                       (rect.x + 3, rect.bottom - 14), (rect.right - 9, rect.bottom - 14)):
            pygame.draw.rect(surface, (30, 28, 27), (cx, cy, 7, 9), border_radius=2)

    def _draw_stall(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        pygame.draw.ellipse(surface, (24, 21, 19),
                            (rect.x + 4, rect.y + rect.h - 14,
                             rect.w - 8, 11))
        pygame.draw.rect(surface, WOOD_DARK, rect.inflate(-4, -4))
        # Полосатый навес.
        canopy = rect.inflate(-2, -10)
        stripe = max(6, canopy.w // 6)
        for i in range(0, canopy.w, stripe):
            color = (206, 190, 160) if (i // stripe) % 2 == 0 else (170, 72, 60)
            pygame.draw.rect(surface, color,
                             (canopy.x + i, canopy.y, min(stripe, canopy.w - i), canopy.h))
        pygame.draw.rect(surface, (86, 62, 42), canopy, 2)
        pygame.draw.line(surface, (236, 220, 190),
                         (canopy.x, canopy.bottom - 2),
                         (canopy.right, canopy.bottom - 2), 2)
        for cx in (rect.x + 3, rect.right - 7):
            pygame.draw.rect(surface, WOOD_DARK, (cx, rect.y + 3, 4, rect.h - 6))

    def _draw_fountain(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        center = rect.center
        radius = max(12, min(rect.w, rect.h) // 2 - 4)
        pygame.draw.circle(surface, (0, 0, 0), (center[0] + 3, center[1] + 4),
                           radius + 2)
        pygame.draw.circle(surface, (150, 137, 112), center, radius)
        pygame.draw.circle(surface, (110, 100, 84), center, radius, 3)
        pygame.draw.circle(surface, WATER, center, radius - 5)
        pygame.draw.circle(surface, WATER_LIGHT, center, radius - 8, 1)
        pygame.draw.circle(surface, (144, 132, 106), center, 7)
        pygame.draw.circle(surface, (198, 188, 164), center, 4)
        for angle in (0.0, math.pi / 2, math.pi, 3 * math.pi / 2):
            x = center[0] + math.cos(angle) * (radius - 7)
            y = center[1] + math.sin(angle) * (radius - 7)
            pygame.draw.circle(surface, (190, 220, 220), (int(x), int(y)), 2)

    def _draw_barrels(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        rnd = _rng(rect.x, rect.y, 43)
        for i in range(3):
            radius = rnd.randint(7, 10)
            x = rect.x + rnd.randint(radius + 2, max(radius + 3, rect.w - radius - 2))
            y = rect.y + rnd.randint(radius + 2, max(radius + 3, rect.h - radius - 2))
            pygame.draw.circle(surface, (40, 30, 22), (x + 2, y + 3), radius)
            pygame.draw.circle(surface, WOOD, (x, y), radius)
            pygame.draw.circle(surface, WOOD_DARK, (x, y), radius, 2)
            pygame.draw.circle(surface, WOOD_LIGHT, (x, y), radius - 4, 1)

    def _draw_bench(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        pygame.draw.rect(surface, (40, 33, 25),
                         (rect.x + 3, rect.y + rect.h - 6, rect.w - 6, 4))
        pygame.draw.rect(surface, WOOD, rect.inflate(-4, -8), border_radius=2)
        for i in range(3):
            y = rect.y + 5 + i * max(2, (rect.h - 10) // 3)
            pygame.draw.line(surface, WOOD_DARK,
                             (rect.x + 4, y), (rect.right - 4, y), 1)
        pygame.draw.rect(surface, WOOD_DARK, (rect.x + 4, rect.y + 3, 4, rect.h - 6))
        pygame.draw.rect(surface, WOOD_DARK, (rect.right - 8, rect.y + 3, 4, rect.h - 6))

    def _draw_scooter(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        body = _rng(rect.x, rect.y, 47).choice(((190, 74, 58), (86, 128, 126),
                                                (210, 190, 142)))
        pygame.draw.ellipse(surface, (30, 28, 26), rect.inflate(-4, -7))
        for cx in (rect.x + 8, rect.right - 15):
            pygame.draw.circle(surface, (26, 25, 24), (cx, rect.centery), 7)
            pygame.draw.circle(surface, (86, 84, 80), (cx, rect.centery), 3)
        pygame.draw.ellipse(surface, body, (rect.x + 9, rect.y + 7,
                                            rect.w - 18, rect.h - 14))
        pygame.draw.line(surface, (50, 48, 46),
                         (rect.right - 17, rect.y + 5),
                         (rect.right - 10, rect.y + 11), 2)

    def _draw_planter(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        pygame.draw.rect(surface, (142, 128, 102), rect.inflate(-2, -4),
                         border_radius=2)
        pygame.draw.rect(surface, (176, 162, 134), rect.inflate(-5, -7),
                         border_radius=2)
        rnd = _rng(rect.x, rect.y, 53)
        for _ in range(5):
            x = rnd.randint(rect.x + 5, max(rect.x + 6, rect.right - 6))
            y = rnd.randint(rect.y + 6, max(rect.y + 7, rect.bottom - 5))
            pygame.draw.circle(surface, GREEN_DARK, (x + 1, y + 1), 3)
            pygame.draw.circle(surface, GREEN, (x, y), 3)
            if rnd.random() < 0.45:
                pygame.draw.circle(surface, FLOWER, (x + 1, y - 1), 1)

    def _draw_crates(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        pygame.draw.rect(surface, (40, 30, 22), rect.inflate(-3, -3))
        pygame.draw.rect(surface, WOOD, rect.inflate(-6, -6))
        pygame.draw.rect(surface, WOOD_DARK, rect.inflate(-6, -6), 2)
        pygame.draw.line(surface, WOOD_LIGHT,
                         (rect.x + 7, rect.y + 7),
                         (rect.right - 7, rect.bottom - 7), 1)
        pygame.draw.line(surface, WOOD_LIGHT,
                         (rect.right - 7, rect.y + 7),
                         (rect.x + 7, rect.bottom - 7), 1)

    # ------------------------------------------------------------------
    # Спавны
    # ------------------------------------------------------------------
    def _draw_spawn_marks(self, surface: pygame.Surface) -> None:
        cx, cy = MAP_W / 2, MAP_H / 2
        for side, spawns in (("attack", self.map.attack_spawns),
                             ("defense", self.map.defense_spawns)):
            color = (196, 128, 62) if side == "attack" else (72, 132, 196)
            for x, y in spawns:
                pygame.draw.circle(surface, (48, 42, 34), (int(x), int(y)), 11)
                pygame.draw.circle(surface, _shade(color, 0.8),
                                   (int(x), int(y)), 11, 2)
                angle = math.atan2(cy - y, cx - x)
                tip = (x + math.cos(angle) * 7, y + math.sin(angle) * 7)
                left = (x + math.cos(angle + 2.3) * 5,
                        y + math.sin(angle + 2.3) * 5)
                right = (x + math.cos(angle - 2.3) * 5,
                         y + math.sin(angle - 2.3) * 5)
                pygame.draw.polygon(surface, color, (tip, left, right))
            x0, y0 = spawns[-1]
            label = "T" if side == "attack" else "CT"
            self._text_on_map(surface, label, (x0 + 16, y0 - 8), color)

    def _text_on_map(self, surface: pygame.Surface, text: str,
                     pos: Tuple[float, float], color: Color,
                     font=None) -> None:
        font = font or self.fonts.small_bold
        shadow = font.render(text, True, (16, 14, 12))
        image = font.render(text, True, color)
        surface.blit(shadow, (int(pos[0]) + 1, int(pos[1]) + 1))
        surface.blit(image, (int(pos[0]), int(pos[1])))

    # ------------------------------------------------------------------
    # Декор: деревья, фонари, кафе
    # ------------------------------------------------------------------
    def _plan_decor(self) -> dict:
        trees: List[Tuple[float, float, str]] = []
        lamps: List[Tuple[float, float]] = []
        tables: List[Tuple[float, float, int]] = []
        planters: List[Tuple[float, float]] = []
        occupied: List[Tuple[float, float]] = []

        def free(x: float, y: float, gap: float = 32.0) -> bool:
            if not self.map.walkable_circle(x, y, 9):
                return False
            if self._near_site(x, y, 16):
                return False
            for sx, sy in self.all_spawns:
                if math.hypot(x - sx, y - sy) < 58:
                    return False
            for ox, oy in occupied:
                if math.hypot(x - ox, y - oy) < gap:
                    return False
            return True

        rnd = random.Random(20240517)
        candidates: List[Tuple[float, float, str, int]] = []
        for wall in self.buildings + self.city_walls:
            rect = pygame.Rect(round(wall.x), round(wall.y),
                               round(wall.w), round(wall.h))
            sides = (
                (rect.x, rect.y - 15, rect.w, 0),
                (rect.x, rect.bottom + 15, rect.w, 1),
                (rect.x - 15, rect.y, 0, rect.h),
                (rect.right + 15, rect.y, 0, rect.h),
            )
            for ox, oy, length, axis in sides:
                if length <= 0:
                    continue
                steps = max(1, int(length // 54))
                for step in range(steps):
                    if axis in (0, 1):
                        x = ox + (step + 0.5) * length / steps
                        y = oy
                    else:
                        x = ox
                        y = oy + (step + 0.5) * length / steps
                    x += rnd.uniform(-4, 4)
                    y += rnd.uniform(-4, 4)
                    if not (8 <= x <= MAP_W - 8 and 8 <= y <= MAP_H - 8):
                        continue
                    h = _hash(int(x), int(y), 61)
                    kind = "tree" if h % 100 < 38 else (
                        "lamp" if h % 100 < 62 else (
                            "table" if h % 100 < 72 else "planter"))
                    candidates.append((x, y, kind, h))
        rnd.shuffle(candidates)
        for x, y, kind, h in candidates:
            if kind == "tree" and len(trees) < 28 and free(x, y, 38):
                variant = ("cypress", "olive", "flower")[h % 3]
                trees.append((x, y, variant))
                occupied.append((x, y))
            elif kind == "lamp" and len(lamps) < 18 and free(x, y, 34):
                lamps.append((x, y))
                occupied.append((x, y))
            elif kind == "table" and len(tables) < 4 and free(x, y, 48):
                if self.map.walkable_circle(x, y, 19):
                    tables.append((x, y, h % 3))
                    occupied.append((x, y))
            elif kind == "planter" and len(planters) < 22 and free(x, y, 30):
                planters.append((x, y))
                occupied.append((x, y))
        return {"trees": trees, "lamps": lamps, "tables": tables,
                "planters": planters}

    def _draw_decor(self, surface: pygame.Surface) -> None:
        for x, y in self.decor["planters"]:
            pygame.draw.ellipse(surface, (28, 24, 20), (x - 6, y + 1, 16, 7))
            pygame.draw.rect(surface, (146, 132, 106), (x - 8, y - 6, 16, 11),
                             border_radius=2)
            pygame.draw.rect(surface, (180, 166, 138), (x - 6, y - 4, 12, 7),
                             border_radius=2)
            for index in range(4):
                rnd = _rng(int(x), int(y), index)
                px = x + rnd.randint(-5, 5)
                py = y + rnd.randint(-4, 2)
                pygame.draw.circle(surface, GREEN_DARK, (px + 1, py + 1), 3)
                pygame.draw.circle(surface, GREEN, (px, py), 3)
                if rnd.random() < 0.5:
                    pygame.draw.circle(surface, FLOWER, (px + 1, py - 1), 1)

        for x, y in self.decor["lamps"]:
            pygame.draw.circle(surface, (28, 24, 20), (int(x) + 1, int(y) + 2), 5)
            pygame.draw.circle(surface, (52, 48, 42), (int(x), int(y)), 5)
            pygame.draw.circle(surface, (88, 82, 72), (int(x), int(y)), 5, 1)
            pygame.draw.circle(surface, (255, 216, 140), (int(x), int(y)), 2)
            pygame.draw.circle(surface, (255, 244, 206), (int(x), int(y)), 1)

        for x, y, variant in self.decor["trees"]:
            self._draw_tree(surface, x, y, variant)

        for x, y, variant in self.decor["tables"]:
            self._draw_cafe(surface, x, y, variant)

    def _draw_tree(self, surface: pygame.Surface, x: float, y: float,
                   variant: str) -> None:
        rnd = _rng(int(x), int(y), 67)
        pygame.draw.ellipse(surface, (24, 22, 18),
                            (int(x) - 10, int(y) + 4, 24, 10))
        pygame.draw.circle(surface, (82, 62, 40), (int(x), int(y)), 4)
        pygame.draw.circle(surface, (104, 80, 52), (int(x) - 1, int(y) - 1), 3)
        if variant == "cypress":
            w, h = 15, 23
            pygame.draw.ellipse(surface, GREEN_DARK,
                                (int(x) - w // 2, int(y) - h // 2, w, h))
            pygame.draw.ellipse(surface, GREEN,
                                (int(x) - w // 2 + 2, int(y) - h // 2 + 2,
                                 w - 4, h - 4))
            pygame.draw.ellipse(surface, GREEN_LIGHT,
                                (int(x) - w // 2 + 4, int(y) - h // 2 + 4,
                                 w - 8, h - 9))
        elif variant == "flower":
            pygame.draw.circle(surface, GREEN_DARK, (int(x), int(y)), 13)
            pygame.draw.circle(surface, GREEN, (int(x), int(y)), 11)
            for _ in range(8):
                px = int(x) + rnd.randint(-9, 9)
                py = int(y) + rnd.randint(-9, 9)
                pygame.draw.circle(surface, FLOWER, (px, py), 2)
                pygame.draw.circle(surface, (240, 170, 170), (px, py - 1), 1)
            pygame.draw.circle(surface, GREEN_LIGHT, (int(x) - 3, int(y) - 4), 2)
        else:
            pygame.draw.circle(surface, GREEN_DARK, (int(x), int(y)), 14)
            pygame.draw.circle(surface, GREEN, (int(x) + 2, int(y) - 1), 11)
            pygame.draw.circle(surface, GREEN_LIGHT,
                               (int(x) - 3, int(y) - 4), 5)
            for _ in range(5):
                px = int(x) + rnd.randint(-8, 8)
                py = int(y) + rnd.randint(-8, 8)
                pygame.draw.circle(surface, _shade(GREEN_LIGHT, 1.1), (px, py), 1)

    def _draw_cafe(self, surface: pygame.Surface, x: float, y: float,
                   variant: int) -> None:
        palette = ((184, 78, 64), (64, 104, 138), (86, 118, 72))
        accent = palette[variant % len(palette)]
        ix, iy = int(x), int(y)
        pygame.draw.ellipse(surface, (24, 21, 18), (ix - 12, iy + 4, 28, 12))
        # Зонт: чередующиеся сектора.
        radius = 16
        for i in range(8):
            a0 = i * math.tau / 8
            a1 = (i + 1) * math.tau / 8
            points = [(ix, iy),
                      (ix + math.cos(a0) * radius, iy + math.sin(a0) * radius),
                      (ix + math.cos(a1) * radius, iy + math.sin(a1) * radius)]
            pygame.draw.polygon(surface, CREAM if i % 2 == 0 else accent, points)
        pygame.draw.circle(surface, _shade(accent, 0.7), (ix, iy), radius, 1)
        pygame.draw.circle(surface, (62, 56, 48), (ix, iy), 3)
        pygame.draw.circle(surface, WOOD, (ix, iy), 7)
        pygame.draw.circle(surface, WOOD_DARK, (ix, iy), 7, 1)
        for angle in (0.4, 2.5, 4.4):
            px = ix + math.cos(angle) * 13
            py = iy + math.sin(angle) * 13
            pygame.draw.circle(surface, (70, 64, 56), (int(px), int(py)), 4)
            pygame.draw.circle(surface, accent, (int(px), int(py)), 3)

    # ------------------------------------------------------------------
    # Виньетка
    # ------------------------------------------------------------------
    def _draw_vignette(self, surface: pygame.Surface) -> None:
        small = pygame.Surface((64, 64), pygame.SRCALPHA)
        for y in range(64):
            for x in range(64):
                dx = (x - 31.5) / 31.5
                dy = (y - 31.5) / 31.5
                distance = math.hypot(dx, dy)
                alpha = int(max(0.0, distance - 0.5) * 110)
                if alpha > 0:
                    small.set_at((x, y), (8, 7, 10, min(90, alpha)))
        vignette = pygame.transform.smoothscale(small, (MAP_W, MAP_H))
        surface.blit(vignette, (0, 0))


def paint_city(game_map: GameMap, fonts) -> pygame.Surface:
    """Собирает статическую поверхность города для текущей карты."""
    return CityPainter(game_map, fonts).paint()
