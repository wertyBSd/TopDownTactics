"""Отрисовка матча в pygame.

Движок не знает про pygame: рендерер читает публичные поля ``Match``
и рисует карту, ботов, эффекты и HUD. Вся статика карты кэшируется
в отдельную поверхность, поэтому каждый кадр перерисовывается только
динамика.
"""

from __future__ import annotations

import math
import re
import warnings
from typing import Dict, List, Optional, Sequence, Tuple

import pygame

from engine import config
from engine.geometry import v_dist
from engine.map import COLS, ROWS, TILE
from engine.round import REASON_LABELS
from . import city, i18n

# ---------------------------------------------------------------------------
# Размеры окна
# ---------------------------------------------------------------------------
MAP_W = COLS * TILE          # 1280
MAP_H = ROWS * TILE          # 768
PANEL_W = 320
SCREEN_W = MAP_W + PANEL_W   # 1600
SCREEN_H = 800

# ---------------------------------------------------------------------------
# Палитра
# ---------------------------------------------------------------------------
BG = (14, 15, 20)
VOID = (9, 10, 14)
PANEL_BG = (20, 22, 29)
PANEL_LINE = (42, 46, 58)
TEXT = (228, 231, 238)
TEXT_DIM = (148, 154, 168)
TEXT_FAINT = (104, 110, 124)
WHITE = (255, 255, 255)

SIDE_COLORS = {
    config.ATTACK: (232, 146, 62),     # T
    config.DEFENSE: (86, 156, 232),    # CT
}
SIDE_DARK = {
    config.ATTACK: (120, 68, 24),
    config.DEFENSE: (38, 76, 122),
}
SITE_COLOR = (235, 128, 58)
BOMB_COLOR = (226, 74, 62)
GOOD = (122, 204, 122)
WARN = (232, 190, 80)
BAD = (226, 96, 84)


# ---------------------------------------------------------------------------
# Шрифты и текст
# ---------------------------------------------------------------------------
class Fonts:
    def __init__(self, language: str = "en") -> None:
        pygame.font.init()
        self.names = {
            "zh": "microsoftyaheiui,microsoftyahei,notosanscjksc,notosanscjk,wenquanyizenhei,pingfangsc,simsun",
            "ja": "yugothicui,yugothic,meiryo,notosanscjkjp,notosanscjk,hiraginosans,msgothic",
        }.get(language, "segoeui,arial,dejavusans,liberationsans,freesans")
        if language in ("zh", "ja") and pygame.font.match_font(self.names) is None:
            warnings.warn(f"No suitable font installed for {language}; some text may be unreadable",
                          RuntimeWarning)
        self.mono_names = (self.names if language in ("zh", "ja") else
                           "consolas,couriernew,dejavusansmono,liberationmono")
        self.title = self._font(64, bold=True)
        self.h1 = self._font(36, bold=True)
        self.h2 = self._font(26, bold=True)
        self.body = self._font(19)
        self.body_bold = self._font(19, bold=True)
        self.small = self._font(15)
        self.small_bold = self._font(15, bold=True)
        self.tiny = self._font(12)
        self.tiny_bold = self._font(12, bold=True)
        self.huge = self._font(54, bold=True)
        self.mono = self._mono(15)
        self.mono_bold = self._mono(15, bold=True)
        self.mono_small = self._mono(12)
        self.mono_small_bold = self._mono(12, bold=True)

    def _font(self, size: int, bold: bool = False) -> pygame.font.Font:
        try:
            return pygame.font.SysFont(self.names, size, bold=bold)
        except Exception:
            return pygame.font.Font(None, size)

    def _mono(self, size: int, bold: bool = False) -> pygame.font.Font:
        try:
            return pygame.font.SysFont(self.mono_names, size, bold=bold)
        except Exception:
            return pygame.font.Font(None, size)


def draw_text(
    surface: pygame.Surface,
    font: pygame.font.Font,
    text: str,
    pos: Tuple[float, float],
    color=WHITE,
    align: str = "left",
    shadow: bool = False,
    alpha: int = 255,
) -> pygame.Rect:
    image = font.render(str(text), True, color)
    if alpha < 255:
        image.set_alpha(max(0, min(255, alpha)))
    rect = image.get_rect()
    if align == "center":
        rect.midtop = (int(pos[0]), int(pos[1]))
    elif align == "right":
        rect.topright = (int(pos[0]), int(pos[1]))
    elif align == "midleft":
        rect.midleft = (int(pos[0]), int(pos[1]))
    elif align == "midright":
        rect.midright = (int(pos[0]), int(pos[1]))
    else:
        rect.topleft = (int(pos[0]), int(pos[1]))
    if shadow:
        dark = font.render(str(text), True, (0, 0, 0))
        if alpha < 255:
            dark.set_alpha(alpha // 2)
        surface.blit(dark, (rect.x + 1, rect.y + 2))
    surface.blit(image, rect)
    return rect


def ellipsize(font: pygame.font.Font, text: str, max_width: int) -> str:
    if font.size(text)[0] <= max_width:
        return text
    cut = text
    while cut and font.size(cut + "…")[0] > max_width:
        cut = cut[:-1]
    return cut + "…"


def wrap_text(font: pygame.font.Font, text: str, max_width: int) -> List[str]:
    """Wrap Latin words and unspaced CJK text to a pixel width."""
    lines = []
    remaining = text.strip()
    while remaining:
        end = 0
        for index in range(1, len(remaining) + 1):
            if font.size(remaining[:index])[0] > max_width:
                break
            end = index
        if end == len(remaining):
            lines.append(remaining)
            break
        end = max(1, end)
        boundary = remaining.rfind(" ", 0, end + 1)
        if boundary > 0:
            end = boundary
        lines.append(remaining[:end].rstrip())
        remaining = remaining[end:].lstrip()
    return lines


def localize_event(language: str, event: dict) -> str:
    """Translate engine-generated events without changing bot observations or traces."""
    kind, text = event["type"], event["text"]
    simple = {
        "sides": "event_sides", "go": "event_go", "bot_timeout": "bot_timeout",
        "bomb_dropped": "event_bomb_dropped", "exploded": "event_exploded",
    }
    if kind in simple:
        return i18n.translate(language, simple[kind])
    if kind == "round":
        found = re.fullmatch(r"Раунд (\d+): закупка", text)
        if found:
            return i18n.translate(language, "event_round", number=found[1])
    elif kind == "round_end":
        found = re.fullmatch(r"Раунд (\d+): (.+) — (.+) \(бонус проигравшим \$(\d+)\)", text)
        if found:
            reasons = {label: key for key, label in REASON_LABELS.items()}
            reason_key = reasons.get(found[3])
            reason = i18n.translate(language, f"reason_{reason_key}") if reason_key else found[3]
            return i18n.translate(language, "event_round_end", number=found[1],
                                  name=found[2], reason=reason, bonus=found[4])
    elif kind == "bomb_pickup" and text.endswith(" подобрал бомбу"):
        return i18n.translate(language, "event_bomb_pickup", name=text[:-len(" подобрал бомбу")])
    elif kind == "planted":
        found = re.fullmatch(r"Бомба заложена на точке (\S+)(.*)", text)
        if found:
            return i18n.translate(language, "event_planted", site=found[1], actor=found[2])
    elif kind == "defused" and text.startswith("Бомба разминирована"):
        actor = text[len("Бомба разминирована"):]
        return i18n.translate(language, "event_defused", actor=actor)
    return text


def localize_failure(language: str, reason: str) -> str:
    """Translate engine-generated failure messages, preserving bot errors."""
    player = re.match(r"^игрок (\d+): ", reason)
    if player:
        prefix = i18n.translate(language, "failure_player", number=player[1]) + ": "
        detail = reason[player.end():]
    else:
        prefix = ""
        detail = reason
        named = re.fullmatch(r"([^:]+: )(таймаут|превышен лимит(?: \d+ мс)? в \w+\(\))", detail)
        if named:
            prefix, detail = named[1], named[2]
    if detail == "таймаут":
        detail = i18n.translate(language, "failure_timeout")
    elif detail == "класс бота не найден":
        detail = i18n.translate(language, "failure_no_class")
    elif detail == "AttributeError: в файле нет класса Bot с методом update()":
        detail = i18n.translate(language, "failure_no_update_class")
    else:
        timeout = re.fullmatch(r"превышен лимит(?: (\d+) мс)? в (\w+)\(\)", detail)
        constructor = re.fullmatch(r"конструктор не ответил за ([\d.]+) с", detail)
        if timeout:
            key = "failure_method_timeout_ms" if timeout[1] else "failure_method_timeout"
            detail = i18n.translate(language, key, ms=timeout[1], method=timeout[2])
        elif constructor:
            detail = i18n.translate(language, "failure_constructor_timeout", seconds=constructor[1])
    return prefix + detail


def _scale(color, factor: float) -> Tuple[int, int, int]:
    return tuple(max(0, min(255, int(channel * factor))) for channel in color[:3])


# ---------------------------------------------------------------------------
# Трассировка луча по тайлам (для конусов обзора)
# ---------------------------------------------------------------------------
def ray_end(game_map, x: float, y: float, angle: float, distance: float) -> Tuple[float, float]:
    """Точка, где луч упирается в стену (или конец дистанции)."""
    dx = math.cos(angle) * distance
    dy = math.sin(angle) * distance
    c = int(x // TILE)
    r = int(y // TILE)
    if not game_map.tile_transparent(c, r):
        return (x, y)

    step_c = 1 if dx > 0 else -1
    step_r = 1 if dy > 0 else -1
    inf = float("inf")
    t_max_x = (((c + (1 if dx > 0 else 0)) * TILE - x) / dx) if abs(dx) > 1e-9 else inf
    t_max_y = (((r + (1 if dy > 0 else 0)) * TILE - y) / dy) if abs(dy) > 1e-9 else inf
    t_delta_x = abs(TILE / dx) if abs(dx) > 1e-9 else inf
    t_delta_y = abs(TILE / dy) if abs(dy) > 1e-9 else inf
    t = 0.0
    for _ in range(COLS + ROWS + 2):
        if t_max_x < t_max_y:
            t = t_max_x
            c += step_c
            t_max_x += t_delta_x
        else:
            t = t_max_y
            r += step_r
            t_max_y += t_delta_y
        if t > 1.0:
            break
        if not (0 <= c < COLS and 0 <= r < ROWS):
            break
        if not game_map.tile_transparent(c, r):
            return (x + dx * min(1.0, t), y + dy * min(1.0, t))
    return (x + dx, y + dy)


# ---------------------------------------------------------------------------
# Рендерер
# ---------------------------------------------------------------------------
class Renderer:
    def __init__(self, language: str = "en") -> None:
        self.language = language
        self.fonts = Fonts(language)
        self._language_fonts = {language: self.fonts}
        self._map_surface: Optional[pygame.Surface] = None
        self._map_id = None
        self._cone_layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        self._fx_layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        self._world = pygame.Surface((MAP_W, MAP_H))
        self.camera_zoom = 1.0
        self.camera_x = MAP_W / 2.0
        self.camera_y = MAP_H / 2.0
        self.min_zoom = 0.55
        self.max_zoom = 2.6

    def tr(self, key: str, **values: object) -> str:
        return i18n.translate(self.language, key, **values)

    def set_language(self, language: str) -> None:
        if language not in self._language_fonts:
            self._language_fonts[language] = Fonts(language)
        self.language = language
        self.fonts = self._language_fonts[language]

    def language_font(self, language: str) -> pygame.font.Font:
        if language not in self._language_fonts:
            self._language_fonts[language] = Fonts(language)
        return self._language_fonts[language].small

    # ------------------------------------------------------------------
    # Камера
    # ------------------------------------------------------------------
    def reset_camera(self) -> None:
        self.camera_zoom = 1.0
        self.camera_x = MAP_W / 2.0
        self.camera_y = MAP_H / 2.0

    def _clamp_camera(self) -> None:
        zoom = self.camera_zoom
        visible_w = MAP_W / zoom
        visible_h = MAP_H / zoom
        if visible_w >= MAP_W:
            self.camera_x = MAP_W / 2.0
        else:
            half = visible_w / 2.0
            self.camera_x = max(half, min(MAP_W - half, self.camera_x))
        if visible_h >= MAP_H:
            self.camera_y = MAP_H / 2.0
        else:
            half = visible_h / 2.0
            self.camera_y = max(half, min(MAP_H - half, self.camera_y))

    def world_to_screen(self, x: float, y: float) -> Tuple[float, float]:
        zoom = self.camera_zoom
        if zoom < 1.0:
            width = MAP_W * zoom
            height = MAP_H * zoom
            offset_x = (MAP_W - width) / 2.0
            offset_y = (MAP_H - height) / 2.0
            return (offset_x + x * zoom, offset_y + y * zoom)
        self._clamp_camera()
        visible_w = MAP_W / zoom
        visible_h = MAP_H / zoom
        left = self.camera_x - visible_w / 2.0
        top = self.camera_y - visible_h / 2.0
        return ((x - left) * zoom, (y - top) * zoom)

    def screen_to_world(self, x: float, y: float,
                       zoom: Optional[float] = None) -> Tuple[float, float]:
        zoom = self.camera_zoom if zoom is None else zoom
        if zoom < 1.0:
            width = MAP_W * zoom
            height = MAP_H * zoom
            offset_x = (MAP_W - width) / 2.0
            offset_y = (MAP_H - height) / 2.0
            return ((x - offset_x) / zoom, (y - offset_y) / zoom)
        self._clamp_camera()
        visible_w = MAP_W / zoom
        visible_h = MAP_H / zoom
        left = self.camera_x - visible_w / 2.0
        top = self.camera_y - visible_h / 2.0
        return (left + x / zoom, top + y / zoom)

    def zoom_at(self, factor: float,
                screen_pos: Optional[Tuple[float, float]] = None) -> None:
        old = self.camera_zoom
        new = max(self.min_zoom, min(self.max_zoom, old * factor))
        if abs(new - old) < 1e-4:
            return
        if screen_pos is not None and new >= 1.0:
            world_x, world_y = self.screen_to_world(screen_pos[0], screen_pos[1], old)
            self.camera_zoom = new
            self.camera_x = world_x - screen_pos[0] / new + MAP_W / (2.0 * new)
            self.camera_y = world_y - screen_pos[1] / new + MAP_H / (2.0 * new)
        else:
            self.camera_zoom = new
        self._clamp_camera()

    def pan(self, dx: float, dy: float) -> None:
        self.camera_x += dx
        self.camera_y += dy
        self._clamp_camera()

    # ------------------------------------------------------------------
    # Статическая карта
    # ------------------------------------------------------------------
    def _ensure_map(self, game_map) -> pygame.Surface:
        if self._map_surface is not None and self._map_id == id(game_map):
            return self._map_surface
        self._map_surface = city.paint_city(game_map, self.fonts)
        self._draw_elevation(self._map_surface, game_map)
        self._map_id = id(game_map)
        return self._map_surface

    def _draw_elevation(self, surface: pygame.Surface, game_map) -> None:
        tile = game_map.tile_size
        layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        rows, cols = len(game_map.levels), len(game_map.levels[0])
        for r, row in enumerate(game_map.levels):
            for c, level in enumerate(row):
                if level != 1 or game_map.tiles[r][c] != 0:
                    continue
                x, y = c * tile, r * tile
                pygame.draw.rect(layer, (120, 166, 199, 65), (x, y, tile, tile))
                for dc, dr, start, end in (
                    (0, -1, (x, y), (x + tile, y)),
                    (0, 1, (x, y + tile - 1), (x + tile, y + tile - 1)),
                    (-1, 0, (x, y), (x, y + tile)),
                    (1, 0, (x + tile - 1, y), (x + tile - 1, y + tile)),
                ):
                    nc, nr = c + dc, r + dr
                    if not (0 <= nr < rows and 0 <= nc < cols and
                            game_map.levels[nr][nc] == 1 and game_map.tiles[nr][nc] == 0):
                        pygame.draw.line(layer, (187, 220, 236, 210), start, end, 2)
        surface.blit(layer, (0, 0))
        for ladder in game_map.ladders:
            low = ((ladder.lower[0] + 0.5) * tile, (ladder.lower[1] + 0.5) * tile)
            high = ((ladder.upper[0] + 0.5) * tile, (ladder.upper[1] + 0.5) * tile)
            dx, dy = (high[0] - low[0]) / tile, (high[1] - low[1]) / tile
            px, py = -dy * 5, dx * 5
            color = (248, 211, 121)
            pygame.draw.line(surface, color, (low[0] + px, low[1] + py),
                             (high[0] + px, high[1] + py), 2)
            pygame.draw.line(surface, color, (low[0] - px, low[1] - py),
                             (high[0] - px, high[1] - py), 2)
            for fraction in (0.25, 0.5, 0.75):
                x, y = low[0] + dx * tile * fraction, low[1] + dy * tile * fraction
                pygame.draw.line(surface, color, (x + px, y + py), (x - px, y - py), 2)
        for site in game_map.sites:
            if site.level == 1:
                draw_text(surface, self.fonts.tiny_bold, "1",
                          (site.x + 14, site.y + 10), (255, 232, 150), shadow=True)

    # ------------------------------------------------------------------
    # Эффекты и боты
    # ------------------------------------------------------------------
    def _draw_cone(self, layer: pygame.Surface, match, player) -> None:
        if not player.alive:
            return
        base = SIDE_COLORS[player.side]
        color = (*base, 26)
        distance = player.view_range
        half = player.view_fov / 2.0
        rays = 13
        points = [(player.x, player.y)]
        for i in range(rays + 1):
            angle = player.angle - half + (2.0 * half) * i / rays
            points.append(ray_end(match.map, player.x, player.y, angle, distance))
        pygame.draw.polygon(layer, color, points)

    def _draw_doors(self, surface: pygame.Surface, match) -> None:
        for door in match.map.doors:
            rect = pygame.Rect(*door.rect)
            if door.kind == "window":
                if door.state == "closed":
                    pygame.draw.rect(surface, (94, 166, 185), rect)
                    pygame.draw.rect(surface, (187, 225, 233), rect, 2)
                elif door.state == "open":
                    pygame.draw.rect(surface, (94, 166, 185), rect, 2)
                else:
                    pygame.draw.line(surface, (94, 166, 185), rect.topleft, rect.bottomright, 2)
                continue
            if door.state == "closed":
                pygame.draw.rect(surface, (126, 78, 42), rect)
                pygame.draw.rect(surface, (218, 175, 105), rect, 2)
            elif door.state == "open":
                pygame.draw.rect(surface, (162, 124, 76), rect, 2)
            else:
                pygame.draw.line(surface, (124, 82, 50), rect.topleft, rect.bottomright, 2)
        for cover in match.map.covers:
            rect = pygame.Rect(*cover.rect)
            color = {"wood": (151, 105, 61), "plaster": (196, 187, 162),
                     "barrel": (143, 63, 48), "gas": (105, 146, 97),
                     "alarm": (216, 173, 52), "support": (159, 151, 138)}[cover.material]
            if cover.broken:
                pygame.draw.line(surface, color, rect.topleft, rect.bottomright, 2)
                pygame.draw.line(surface, color, rect.topright, rect.bottomleft, 2)
            else:
                pygame.draw.rect(surface, color, rect)
                pygame.draw.rect(surface, (80, 72, 58), rect, 2)
        tile = match.map.tile_size
        for c, r in match.map.rubble_cells:
            rect = pygame.Rect(c * tile, r * tile, tile, tile)
            pygame.draw.rect(surface, (104, 100, 96), rect)
            pygame.draw.line(surface, (165, 157, 145), rect.topleft, rect.bottomright, 2)
            pygame.draw.line(surface, (165, 157, 145), rect.topright, rect.bottomleft, 2)

    def _draw_active_sites(self, surface: pygame.Surface, match) -> None:
        if match.site_policy != "random":
            return
        active = {site.name for site in match.active_sites}
        for site in match.map.sites:
            color = GOOD if site.name in active else TEXT_DIM
            pygame.draw.circle(surface, color, (int(site.x), int(site.y)),
                               int(site.radius), 2)

    def _draw_hostage(self, surface: pygame.Surface, match) -> None:
        hostage = match.hostage
        if hostage is None:
            return
        zone = tuple(int(value) for value in match.map.defense_spawns[0])
        pygame.draw.circle(surface, GOOD, zone, int(config.HOSTAGE_RESCUE_RADIUS), 2)
        if not hostage.rescued:
            offset = 12 if hostage.carrier is not None else 0
            pos = (int(hostage.x + offset), int(hostage.y + offset))
            pygame.draw.circle(surface, (245, 215, 120), pos, 7)
            pygame.draw.circle(surface, (60, 50, 30), pos, 7, 1)
            if hostage.level == 1:
                draw_text(surface, self.fonts.tiny_bold, "1", (pos[0] + 8, pos[1] - 8),
                          (255, 232, 150), shadow=True)

    def _draw_bomb(self, surface: pygame.Surface, match) -> None:
        bomb = match.bomb
        if bomb.state == "carried":
            return
        x, y = int(bomb.x), int(bomb.y)
        if bomb.state == "planted":
            blink = 0.55 + 0.45 * math.sin(match.time_total * 9.0)
            color = _scale(BOMB_COLOR, 0.7 + 0.3 * blink)
            diamond = [(x, y - 10), (x + 10, y), (x, y + 10), (x - 10, y)]
            pygame.draw.polygon(surface, color, diamond)
            pygame.draw.polygon(surface, (255, 205, 195), diamond, 1)
            progress = bomb.defuse_progress / config.DEFUSE_TIME
            if progress > 0.01:
                pygame.draw.arc(surface, GOOD,
                                pygame.Rect(x - 18, y - 18, 36, 36),
                                -math.pi / 2, -math.pi / 2 + progress * 2 * math.pi, 3)
            draw_text(surface, self.fonts.tiny_bold, f"{max(0, bomb.timer):.1f}",
                      (x, y - 28), (255, 200, 190), align="center", shadow=True)
        elif bomb.state == "dropped":
            pulse = 0.5 + 0.5 * math.sin(match.time_total * 5.0)
            pygame.draw.circle(surface, (255, 180, 170), (x, y), 8 + int(pulse * 3), 1)
            pygame.draw.rect(surface, BOMB_COLOR, (x - 5, y - 5, 10, 10))
            draw_text(surface, self.fonts.tiny_bold, "C4", (x, y - 22),
                      (255, 190, 180), align="center", shadow=True)
        if bomb.state in ("planted", "dropped") and bomb.level == 1:
            draw_text(surface, self.fonts.tiny_bold, "1", (x + 10, y - 12),
                      (255, 232, 150), shadow=True)

    def _draw_vip(self, surface: pygame.Surface, match) -> None:
        vip = match.player_by_id(match.vip_id)
        if vip is None:
            return
        zone = tuple(int(value) for value in match.map.sites[0].pos)
        pygame.draw.circle(surface, GOOD, zone, int(config.VIP_EXTRACT_RADIUS), 2)
        if vip.alive:
            pygame.draw.circle(surface, (245, 215, 120),
                               (int(vip.x), int(vip.y)), int(config.PLAYER_RADIUS) + 5, 2)

    def _draw_dropped_weapons(self, surface: pygame.Surface, match) -> None:
        for item in match.dropped_weapons:
            x, y = int(item.x), int(item.y)
            pygame.draw.line(surface, TEXT_DIM, (x - 8, y), (x + 8, y), 3)
            label = item.weapon_key.upper() + (" [1]" if item.level == 1 else "")
            draw_text(surface, self.fonts.tiny, label,
                      (x, y + 3), TEXT_DIM, align="center", shadow=True)

    def _draw_players(self, surface: pygame.Surface, match) -> None:
        elevated_map = any(1 in row for row in match.map.levels)
        for player in sorted(match.players, key=lambda item: item.level):
            x, y = int(player.x), int(player.y)
            color = SIDE_COLORS[player.side]
            radius = int(config.PLAYER_RADIUS)
            if player.level == 1 and any(
                    other.alive and other.level == 0 and
                    math.hypot(player.x - other.x, player.y - other.y) < 2 * radius
                    for other in match.players):
                x += 16
                y -= 16
                pygame.draw.line(surface, color, player.pos, (x, y), 1)
            if not player.alive:
                # След от упавшего бойца.
                pygame.draw.ellipse(surface, (48, 28, 26),
                                    (x - 9, y - 5, 18, 11))
                pygame.draw.ellipse(surface, (34, 20, 19),
                                    (x - 4, y - 2, 9, 6))
                continue

            angle = player.angle
            ux, uy = math.cos(angle), math.sin(angle)
            px, py = -uy, ux
            pygame.draw.ellipse(surface, (22, 19, 16), (x - 10, y - 2, 22, 14))
            pygame.draw.circle(surface, (12, 12, 14), (x, y), radius + 3)
            pygame.draw.circle(surface, _scale(color, 0.62), (x, y), radius)
            pygame.draw.circle(surface, color, (x, y), radius - 2)
            pygame.draw.circle(surface, _scale(color, 1.18), (x, y), radius - 2, 1)
            # Бронежилет.
            pygame.draw.circle(surface, _scale(color, 0.5), (x, y), radius - 5, 2)
            # Голова в каске.
            pygame.draw.circle(surface, (30, 27, 24), (x, y), 6)
            pygame.draw.circle(surface, _scale(color, 1.12), (x, y), 5)
            pygame.draw.circle(surface, _scale(color, 1.6), (x - 1, y - 1), 2)
            if player.has_helmet:
                pygame.draw.circle(surface, (205, 215, 225), (x, y), 6, 1)

            # Оружие в руках.
            start = 4.0
            length = 17.0 if player.has_weapon else 9.0
            width = 3.0
            points = [
                (x + ux * start + px * width, y + uy * start + py * width),
                (x + ux * length + px * width, y + uy * length + py * width),
                (x + ux * length - px * width, y + uy * length - py * width),
                (x + ux * start - px * width, y + uy * start - py * width),
            ]
            pygame.draw.polygon(surface, (34, 32, 30), points)
            tip = (x + ux * length, y + uy * length)
            pygame.draw.circle(surface, (108, 103, 94),
                               (int(tip[0]), int(tip[1])), 2)
            pygame.draw.circle(surface, (224, 218, 202),
                               (int(x + ux * 5 + px * 4),
                                int(y + uy * 5 + py * 4)), 2)
            pygame.draw.circle(surface, (224, 218, 202),
                               (int(x + ux * 5 - px * 4),
                                int(y + uy * 5 - py * 4)), 2)

            if player.has_bomb:
                bx = int(x - ux * 7)
                by = int(y - uy * 7)
                pygame.draw.rect(surface, (238, 206, 82),
                                 (bx - 4, by - 4, 9, 9), border_radius=2)
                pygame.draw.rect(surface, (78, 60, 20),
                                 (bx - 4, by - 4, 9, 9), 1, border_radius=2)
                pygame.draw.line(surface, (78, 60, 20),
                                 (bx - 2, by), (bx + 3, by), 1)

            if player.blind > 0:
                pygame.draw.circle(surface, (255, 255, 255), (x, y),
                                   radius + 6, 2)

            # Прогресс закладки / разминирования / перезарядки.
            if player.is_planting:
                progress = player.plant_progress / config.PLANT_TIME
                pygame.draw.arc(surface, WARN,
                                (x - 17, y - 17, 34, 34),
                                -math.pi / 2,
                                -math.pi / 2 + progress * math.tau, 3)
            elif player.is_defusing:
                progress = player.defuse_progress / config.DEFUSE_TIME
                pygame.draw.arc(surface, GOOD,
                                (x - 17, y - 17, 34, 34),
                                -math.pi / 2,
                                -math.pi / 2 + progress * math.tau, 3)
            elif player.reloading:
                progress = 1.0 - player.reload_timer / max(0.05, player.weapon.reload)
                pygame.draw.arc(surface, (120, 160, 220),
                                (x - 15, y - 15, 30, 30),
                                -math.pi / 2,
                                -math.pi / 2 + max(0.0, progress) * math.tau, 2)

            # HP и броня.
            bar_w = 38
            bx = x - bar_w // 2
            by = y - radius - 22
            pygame.draw.rect(surface, (10, 11, 14), (bx - 1, by - 1, bar_w + 2, 6),
                             border_radius=2)
            ratio = max(0.0, min(1.0, player.hp / config.PLAYER_HP))
            hp_color = GOOD if ratio > 0.55 else WARN if ratio > 0.25 else BAD
            pygame.draw.rect(surface, hp_color, (bx, by, int(bar_w * ratio), 4),
                             border_radius=1)
            if player.armor > 0:
                pygame.draw.rect(surface, (120, 160, 220),
                                 (bx, by + 5, int(bar_w * player.armor / 100), 2))

            name = ellipsize(self.fonts.tiny_bold, player.name, 116)
            draw_text(surface, self.fonts.tiny_bold, name,
                      (x, by - 16), (238, 232, 220), align="center", shadow=True)
            draw_text(surface, self.fonts.tiny,
                      player.weapon.name if player.has_weapon else self.tr("knife"),
                      (x, y + radius + 4), (194, 186, 172), align="center",
                      shadow=True)
            if elevated_map:
                draw_text(surface, self.fonts.tiny_bold, str(player.level),
                          (x + radius + 5, y - radius - 5), (255, 232, 150), shadow=True)

    def _draw_effects(self, surface: pygame.Surface, match) -> None:
        for tracer in match.tracers:
            alpha = max(0.0, min(1.0, tracer["ttl"] / tracer["max"]))
            color = SIDE_COLORS.get(tracer["side"], WHITE)
            if tracer["hit"]:
                color = _scale(color, 0.6 + 0.6 * alpha)
            else:
                color = _scale(color, 0.45 + 0.55 * alpha)
            pygame.draw.line(surface, _scale(color, 0.75),
                             (tracer["x1"], tracer["y1"]),
                             (tracer["x2"], tracer["y2"]), 3 if tracer["hit"] else 2)
            pygame.draw.line(surface, _scale((255, 248, 222), 0.35 + 0.65 * alpha),
                             (tracer["x1"], tracer["y1"]),
                             (tracer["x2"], tracer["y2"]), 1)
            if alpha > 0.55:
                mx, my = int(tracer["x1"]), int(tracer["y1"])
                radius = 4 + int(5 * alpha)
                pygame.draw.circle(surface, (255, 190, 84), (mx, my), radius)
                pygame.draw.circle(surface, (255, 246, 206), (mx, my),
                                   max(2, radius // 2))

        for impact in match.impacts:
            alpha = max(0.0, min(1.0, impact["ttl"] / 0.35))
            radius = 3 if impact["kind"] == "blood" else 2
            color = (220, 70, 60) if impact["kind"] == "blood" else (240, 214, 140)
            x, y = int(impact["x"]), int(impact["y"])
            pygame.draw.circle(surface, _scale(color, 0.5 + 0.5 * alpha),
                               (x, y), radius)
            if impact["kind"] != "blood" and alpha > 0.45:
                for dx, dy in ((-3, -3), (3, -3), (-3, 3), (3, 3)):
                    pygame.draw.line(surface, (255, 234, 174), (x, y),
                                     (x + dx, y + dy), 1)

        layer = self._fx_layer
        layer.fill((0, 0, 0, 0))
        for blast in match.blasts:
            alpha = max(0.0, min(1.0, blast["ttl"] / blast["max"]))
            t = 1.0 - alpha
            radius = int(blast["r"] * (0.35 + 0.65 * t))
            if blast["kind"] == "he":
                color = (255, 150, 70, int(150 * alpha))
            elif blast["kind"] == "flash":
                color = (255, 255, 220, int(190 * alpha))
            elif blast["kind"] == "smoke":
                color = (170, 175, 185, int(120 * alpha))
            else:
                color = (255, 110, 60, int(180 * alpha))
            pygame.draw.circle(layer, color, (int(blast["x"]), int(blast["y"])), radius)
            pygame.draw.circle(layer, (*color[:3], int(60 * alpha)),
                               (int(blast["x"]), int(blast["y"])), radius, 4)

        for smoke in match.smokes:
            remaining = max(0.0, smoke.until - match.time_total)
            alpha = 118 if remaining > 1.5 else int(118 * (remaining / 1.5))
            pygame.draw.circle(layer, (176, 180, 190, alpha),
                               (int(smoke.x), int(smoke.y)), int(smoke.radius))
            pygame.draw.circle(layer, (210, 214, 222, max(0, alpha - 60)),
                               (int(smoke.x), int(smoke.y)), int(smoke.radius), 3)

        for fire in match.fires:
            pygame.draw.circle(layer, (255, 115, 25, 115),
                               (int(fire.x), int(fire.y)), int(fire.radius))
            pygame.draw.circle(layer, (255, 190, 50, 180),
                               (int(fire.x), int(fire.y)), int(fire.radius), 3)

        for grenade in match.grenades:
            gx, gy = grenade.pos
            color = {"he": (90, 150, 80), "smoke": (180, 184, 192),
                     "flash": (250, 245, 210), "decoy": (210, 165, 90),
                     "molotov": (230, 115, 40), "incendiary": (230, 115, 40)}.get(grenade.kind, WHITE)
            pygame.draw.circle(surface, (10, 12, 16), (int(gx), int(gy)), 5)
            pygame.draw.circle(surface, color, (int(gx), int(gy)), 4)
        for decoy in match.decoys:
            pos = (int(decoy.x), int(decoy.y))
            pygame.draw.circle(surface, (10, 12, 16), pos, 5)
            pygame.draw.circle(surface, (210, 165, 90), pos, 3)
        surface.blit(layer, (0, 0))

    # ------------------------------------------------------------------
    # HUD
    # ------------------------------------------------------------------
    def _draw_topbar(self, surface: pygame.Surface, match) -> None:
        bar_h = 66
        bar = pygame.Surface((MAP_W, bar_h), pygame.SRCALPHA)
        bar.fill((8, 8, 11, 192))
        surface.blit(bar, (0, 0))
        pygame.draw.line(surface, (62, 54, 45), (0, bar_h - 1),
                         (MAP_W, bar_h - 1), 1)
        team0, team1 = match.teams
        color0 = SIDE_COLORS[team0.side]
        color1 = SIDE_COLORS[team1.side]
        pygame.draw.rect(surface, color0, (0, 0, 4, bar_h))
        pygame.draw.rect(surface, color1, (MAP_W - 4, 0, 4, bar_h))

        name0 = ellipsize(self.fonts.h2, team0.name, 300)
        name1 = ellipsize(self.fonts.h2, team1.name, 300)
        draw_text(surface, self.fonts.h2, name0, (24, 8), color0, shadow=True)
        draw_text(surface, self.fonts.small, self.tr(f"side_{team0.side}"),
                  (24, 40), TEXT_DIM)
        draw_text(surface, self.fonts.h2, name1, (MAP_W - 24, 8), color1,
                  align="right", shadow=True)
        draw_text(surface, self.fonts.small, self.tr(f"side_{team1.side}"),
                  (MAP_W - 24, 40), TEXT_DIM, align="right")

        panel = pygame.Rect(MAP_W // 2 - 150, 4, 300, 58)
        pygame.draw.rect(surface, (14, 14, 18), panel, border_radius=8)
        pygame.draw.rect(surface, (70, 62, 52), panel, 1, border_radius=8)

        draw_text(surface, self.fonts.h1, str(team0.score),
                  (panel.x - 16, 12), color0, align="right", shadow=True)
        draw_text(surface, self.fonts.h1, str(team1.score),
                  (panel.right + 16, 12), color1, align="left", shadow=True)

        state = match.round_state
        if state.phase == "buy":
            phase = self.tr("buy", time=f"{state.buy_left:0.1f}")
        elif state.phase == "live":
            phase = f"{int(state.time_left // 60)}:{int(state.time_left % 60):02d}"
        else:
            phase = self.tr("round_end")
        draw_text(surface, self.fonts.small_bold,
                  self.tr("round_number", number=state.number, total=config.MATCH_MAX_ROUNDS),
                  (panel.centerx, 7), TEXT_DIM, align="center")
        draw_text(surface, self.fonts.h2, phase, (panel.centerx, 22), TEXT,
                  align="center")
        draw_text(surface, self.fonts.tiny, self.tr("map_label"),
                  (panel.centerx, 50), (176, 156, 128), align="center")

        alive_t = len([p for p in match.players
                       if p.side == config.ATTACK and p.alive])
        alive_ct = len([p for p in match.players
                        if p.side == config.DEFENSE and p.alive])
        draw_text(surface, self.fonts.small_bold, self.tr("alive", count=alive_t),
                  (panel.x - 64, 26), SIDE_COLORS[config.ATTACK], align="right")
        draw_text(surface, self.fonts.small_bold, self.tr("alive", count=alive_ct),
                  (panel.right + 64, 26), SIDE_COLORS[config.DEFENSE])

    def _draw_killfeed(self, surface: pygame.Surface, match) -> None:
        x = MAP_W - 14
        y = 74
        for entry in reversed(match.killfeed[-6:]):
            alpha = max(0.0, min(1.0, entry["ttl"] / 6.0))
            alpha = int(120 + 135 * alpha)
            killer_color = SIDE_COLORS.get(entry["killer_side"], TEXT_DIM)
            victim_color = SIDE_COLORS.get(entry["victim_side"], TEXT_DIM)
            victim = ellipsize(self.fonts.small_bold, entry["victim"], 150)
            rect = draw_text(surface, self.fonts.small_bold, victim, (x, y),
                             victim_color, align="right", shadow=True, alpha=alpha)
            weapon = {"Нож": self.tr("knife"), "Огонь": self.tr("fire")}.get(
                entry["weapon"], entry["weapon"])
            draw_text(surface, self.fonts.small, weapon,
                      (rect.left - 8, y + 1), TEXT_DIM, align="right",
                      shadow=True, alpha=alpha)
            weapon_rect = self.fonts.small.render(weapon, True, TEXT_DIM)
            killer = ellipsize(self.fonts.small_bold, entry["killer"], 130)
            draw_text(surface, self.fonts.small_bold, killer,
                      (rect.left - 8 - weapon_rect.get_width() - 18, y),
                      killer_color, align="right", shadow=True, alpha=alpha)
            y += 20

    def _draw_messages(self, surface: pygame.Surface, match) -> None:
        # Командный чат — снизу слева.
        y = MAP_H - 30
        for message in list(match.chat)[-4:]:
            age = match.time_total - message["t"]
            if age > 6.0:
                continue
            alpha = int(255 * max(0.0, min(1.0, (6.0 - age) / 2.0)))
            color = SIDE_COLORS.get(message.get("side"), TEXT)
            draw_text(surface, self.fonts.small_bold, f"{message['sender']}:",
                      (16, y), color, shadow=True, alpha=alpha)
            sender_w = self.fonts.small_bold.size(f"{message['sender']}: ")[0]
            draw_text(surface, self.fonts.small, message["text"],
                      (16 + sender_w, y + 1), TEXT, shadow=True, alpha=alpha)
            y -= 20

        # События — снизу по центру.
        events = [e for e in match.events if e["type"] not in ("kill",)
                  and match.time_total - e["t"] <= 4.0]
        y = MAP_H - 54
        for event in reversed(events[-3:]):
            age = match.time_total - event["t"]
            alpha = int(255 * max(0.0, min(1.0, (4.0 - age) / 1.5)))
            draw_text(surface, self.fonts.body_bold, localize_event(self.language, event),
                      (MAP_W // 2, y), TEXT, align="center", shadow=True, alpha=alpha)
            y -= 24

    def _draw_sidebar(
        self,
        surface: pygame.Surface,
        match,
        speed_label: str,
        paused: bool,
        standings: Optional[Sequence] = None,
        progress: Optional[Tuple[int, int]] = None,
        protocol_path: Optional[str] = None,
        zoom: int = 100,
    ) -> None:
        panel = pygame.Rect(MAP_W, 0, PANEL_W, SCREEN_H)
        pygame.draw.rect(surface, PANEL_BG, panel)
        pygame.draw.line(surface, PANEL_LINE, (MAP_W, 0), (MAP_W, SCREEN_H), 2)

        x = MAP_W + 16
        width = PANEL_W - 32
        y = 12
        draw_text(surface, self.fonts.small_bold, self.tr("roster"), (x, y), TEXT_DIM)
        seed = f"seed {match.seed}"
        draw_text(surface, self.fonts.tiny, seed, (x + width, y + 1), TEXT_FAINT,
                  align="right")
        y += 24

        ordered = sorted(match.teams, key=lambda team: 0 if team.side == config.ATTACK else 1)
        for team in ordered:
            color = SIDE_COLORS[team.side]
            pygame.draw.rect(surface, SIDE_DARK[team.side], (x, y, width, 24))
            draw_text(surface, self.fonts.small_bold,
                      self.tr(f"side_{team.side}"), (x + 6, y + 4), color)
            draw_text(surface, self.fonts.small_bold, team.name,
                      (x + width - 6, y + 4), TEXT, align="right")
            y += 28
            for player in team.players:
                row_h = 38
                if not player.alive:
                    name_color = TEXT_FAINT
                else:
                    name_color = TEXT
                name = ellipsize(self.fonts.small_bold, player.name, 168)
                draw_text(surface, self.fonts.small_bold, name, (x + 2, y), name_color)
                if player.has_bomb:
                    draw_text(surface, self.fonts.tiny_bold, "C4",
                              (x + width - 2, y), (245, 215, 90), align="right")

                hp_text = f"{player.hp} HP"
                money = f"${player.money}"
                draw_text(surface, self.fonts.tiny, hp_text, (x + 2, y + 17),
                          TEXT_DIM)
                draw_text(surface, self.fonts.tiny,
                          f"{player.weapon.name if player.has_weapon else self.tr('knife')} · {player.ammo}",
                          (x + 60, y + 17), TEXT_DIM)
                draw_text(surface, self.fonts.tiny, money,
                          (x + width - 2, y + 17), (150, 200, 140), align="right")

                bar_w = width - 4
                pygame.draw.rect(surface, (12, 13, 17), (x + 2, y + 31, bar_w, 4))
                ratio = max(0.0, min(1.0, player.hp / config.PLAYER_HP))
                hp_color = GOOD if ratio > 0.55 else WARN if ratio > 0.25 else BAD
                if player.alive:
                    pygame.draw.rect(surface, hp_color,
                                     (x + 2, y + 31, int(bar_w * ratio), 4))
                if player.armor > 0:
                    pygame.draw.rect(surface, (110, 150, 210),
                                     (x + 2, y + 35, int(bar_w * player.armor / 100), 2))
                y += row_h
            y += 6

        # Подсказки всегда прижаты к низу панели.
        hints = [self.tr("speed_zoom", speed=speed_label, zoom=zoom)]
        if paused:
            hints.append(self.tr("pause"))
        hints += [self.tr(key) for key in ("speed_hint", "zoom_hint", "camera_hint", "pause_hint")]
        if standings is not None:
            hints.append(self.tr("protocol_hint"))
        else:
            hints.append(self.tr("menu_back_hint"))
        hint_top = SCREEN_H - 12 - len(hints) * 17
        hy = hint_top
        for line in hints:
            color = WARN if line == self.tr("pause") else TEXT_FAINT
            draw_text(surface, self.fonts.tiny, line, (x, hy), color)
            hy += 17

        divider = hint_top - 10
        if standings is not None:
            rows = list(standings[:8])
            table_h = 22 + 18 * len(rows) + 6
            table_top = divider - 8 - table_h
            pygame.draw.line(surface, PANEL_LINE, (x, table_top - 8),
                             (x + width, table_top - 8), 1)
            draw_text(surface, self.fonts.small_bold, self.tr("tournament").upper(), (x, table_top), TEXT_DIM)
            if progress is not None:
                draw_text(surface, self.fonts.tiny,
                          self.tr("match_progress", current=progress[0], total=progress[1]),
                          (x + width, table_top + 2), TEXT_FAINT, align="right")
            header = self.tr("table_header")
            draw_text(surface, self.fonts.mono_small_bold, header,
                      (x, table_top + 20), TEXT_FAINT)
            ty = table_top + 36
            for position, row in enumerate(rows, start=1):
                color = (240, 210, 120) if position == 1 else TEXT_DIM
                name = row.name[:10]
                line = (f"{position:>2} {name:<10.10} {row.played:>2} {row.wins:>2} "
                        f"{row.draws:>2} {row.losses:>2} {row.round_diff:>+3} "
                        f"{row.points:>2}")
                draw_text(surface, self.fonts.mono_small, line, (x, ty), color)
                ty += 18
        else:
            # В одиночном матче свободное место занимает история раундов.
            history_top = y + 4
            history_bottom = divider - 8
            if history_bottom - history_top >= 54:
                pygame.draw.line(surface, PANEL_LINE, (x, history_top - 6),
                                 (x + width, history_top - 6), 1)
                draw_text(surface, self.fonts.small_bold, self.tr("history"),
                          (x, history_top), TEXT_DIM)
                row_h = 17
                max_rows = int((history_bottom - history_top - 24) / row_h)
                ty = history_top + 22
                for result in list(reversed(match.round_results))[:max_rows]:
                    if result.winner_team is None:
                        continue
                    team = match.teams[result.winner_team]
                    color = SIDE_COLORS.get(team.side, TEXT_DIM)
                    name = ellipsize(self.fonts.tiny_bold, team.name, 120)
                    reason = self.tr(f"reason_{result.reason}") if result.reason in REASON_LABELS else result.reason
                    draw_text(surface, self.fonts.tiny, f"R{result.number}",
                              (x + 2, ty), TEXT_FAINT)
                    draw_text(surface, self.fonts.tiny_bold, name, (x + 28, ty),
                              color)
                    draw_text(surface, self.fonts.tiny, reason,
                              (x + width - 2, ty), TEXT_FAINT, align="right")
                    ty += row_h

    # ------------------------------------------------------------------
    # Мир и камера
    # ------------------------------------------------------------------
    def _present_world(self, surface: pygame.Surface) -> None:
        surface.fill(VOID, (0, 0, MAP_W, MAP_H))
        zoom = self.camera_zoom
        if zoom < 0.995:
            width = max(1, int(MAP_W * zoom))
            height = max(1, int(MAP_H * zoom))
            image = pygame.transform.smoothscale(self._world, (width, height))
            x = (MAP_W - width) // 2
            y = (MAP_H - height) // 2
            pygame.draw.rect(surface, (34, 30, 28),
                             (x - 4, y - 4, width + 8, height + 8), 2)
            surface.blit(image, (x, y))
        elif zoom < 1.005:
            surface.blit(self._world, (0, 0))
        else:
            self._clamp_camera()
            visible_w = MAP_W / zoom
            visible_h = MAP_H / zoom
            left = self.camera_x - visible_w / 2.0
            top = self.camera_y - visible_h / 2.0
            source = pygame.Rect(int(round(left)), int(round(top)),
                                 max(2, int(round(visible_w))),
                                 max(2, int(round(visible_h))))
            source.clamp_ip(pygame.Rect(0, 0, MAP_W, MAP_H))
            chunk = self._world.subsurface(source)
            image = pygame.transform.smoothscale(chunk, (MAP_W, MAP_H))
            surface.blit(image, (0, 0))

    # ------------------------------------------------------------------
    # Публичные методы
    # ------------------------------------------------------------------
    def draw_match(
        self,
        surface: pygame.Surface,
        match,
        speed_label: str = "1×",
        paused: bool = False,
        standings: Optional[Sequence] = None,
        progress: Optional[Tuple[int, int]] = None,
        protocol_path: Optional[str] = None,
        finished_overlay: bool = True,
    ) -> None:
        surface.fill(BG)
        self._world.blit(self._ensure_map(match.map), (0, 0))
        self._draw_active_sites(self._world, match)
        self._draw_doors(self._world, match)

        self._cone_layer.fill((0, 0, 0, 0))
        # Конусы союзников ярче, врагов — бледнее.
        for player in match.players:
            if player.alive:
                self._draw_cone(self._cone_layer, match, player)
        self._world.blit(self._cone_layer, (0, 0))

        self._draw_bomb(self._world, match)
        self._draw_hostage(self._world, match)
        self._draw_dropped_weapons(self._world, match)
        self._draw_players(self._world, match)
        self._draw_vip(self._world, match)
        self._draw_effects(self._world, match)
        self._present_world(surface)
        self._draw_topbar(surface, match)
        self._draw_killfeed(surface, match)
        self._draw_messages(surface, match)
        self._draw_sidebar(surface, match, speed_label, paused,
                           standings=standings, progress=progress,
                           protocol_path=protocol_path,
                           zoom=round(self.camera_zoom * 100))

        if paused:
            self._banner(surface, self.tr("pause"), self.tr("continue"), WARN)
        elif match.finished and finished_overlay:
            if match.is_draw:
                title = self.tr("draw")
                subtitle = f"{match.teams[0].score} : {match.teams[1].score}"
                color = TEXT
            elif match.winner is None:
                title = self.tr("double_forfeit")
                subtitle = "; ".join(f"{name}: {localize_failure(self.language, reasons[0])}"
                                     for name, reasons in match.forfeits.items())
                color = BAD
            else:
                winner = match.teams[match.winner]
                title = self.tr("victory", name=winner.name)
                subtitle = ("; ".join(f"{name}: {localize_failure(self.language, reasons[0])}"
                                      for name, reasons in match.forfeits.items())
                            if match.forfeits else
                            f"{match.teams[0].score} : {match.teams[1].score}")
                color = SIDE_COLORS[winner.side]
            subtitle = ellipsize(self.fonts.h1, subtitle, 600)
            self._banner(surface, title, subtitle, color,
                         hint=self.tr("restart_hint"))

    def _banner(self, surface: pygame.Surface, title: str, subtitle: str,
                color, hint: str = "") -> None:
        layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        layer.fill((6, 7, 10, 120))
        surface.blit(layer, (0, 0))
        card = pygame.Rect(MAP_W // 2 - 320, MAP_H // 2 - 110, 640, 220)
        pygame.draw.rect(surface, (18, 20, 27), card)
        pygame.draw.rect(surface, color, card, 2)
        title_font = self.fonts.huge if self.fonts.huge.size(title)[0] <= card.w - 32 else self.fonts.h1
        title = ellipsize(title_font, title, card.w - 32)
        draw_text(surface, title_font, title, (card.centerx, card.y + 42),
                  color, align="center", shadow=True)
        draw_text(surface, self.fonts.h1, subtitle, (card.centerx, card.y + 112),
                  TEXT, align="center")
        if hint:
            draw_text(surface, self.fonts.small, hint, (card.centerx, card.y + 170),
                      TEXT_DIM, align="center")

    def draw_tournament_final(self, surface: pygame.Surface, tournament) -> None:
        surface.fill(BG)
        card = pygame.Rect(SCREEN_W // 2 - 470, 40, 940, 720)
        pygame.draw.rect(surface, (18, 20, 27), card)
        pygame.draw.rect(surface, (200, 170, 90), card, 2)
        draw_text(surface, self.fonts.h1, self.tr("tournament_finished"),
                  (card.centerx, card.y + 18), (240, 214, 140), align="center", shadow=True)
        champion = tournament.winner()
        if champion is not None:
            draw_text(surface, self.fonts.huge, champion.name,
                      (card.centerx, card.y + 64), (245, 222, 150), align="center",
                      shadow=True)
        draw_text(surface, self.fonts.body,
                  self.tr("tournament_points"),
                  (card.centerx, card.y + 140), TEXT_DIM, align="center")

        x = card.x + 44
        y = card.y + 190
        header = self.tr("final_header")
        draw_text(surface, self.fonts.mono_bold, header, (x, y), TEXT_FAINT)
        y += 30
        rows = tournament.sorted_standings()
        row_h = 30 if len(rows) <= 8 else 24
        for position, row in enumerate(rows, start=1):
            color = (245, 222, 150) if position == 1 else TEXT
            line = (f"{position:>2}  {row.name:<22.22} {row.played:>3} {row.wins:>3} "
                    f"{row.draws:>3} {row.losses:>3} {row.rounds_won:>4}:{row.rounds_lost:<4} "
                    f"{row.round_diff:>+5} {row.points:>5}")
            if position == 1:
                pygame.draw.rect(surface, (46, 42, 28),
                                 (x - 8, y - 4, card.w - 76, row_h - 2))
            draw_text(surface, self.fonts.mono, line, (x, y), color)
            y += row_h

        y += 22
        pygame.draw.line(surface, (52, 58, 74), (x, y - 8),
                         (x + card.w - 76, y - 8), 1)
        draw_text(surface, self.fonts.small_bold, self.tr("matches"), (x, y), TEXT_DIM)
        y += 22
        footer = card.bottom - 86
        played = [f for f in tournament.fixtures if f.result is not None]
        max_rows = max(0, int((footer - y) / 18))
        for fixture in played[:max_rows]:
            result = fixture.result
            if result.draw:
                outcome = self.tr("outcome_draw")
            elif result.winner is None:
                outcome = self.tr("outcome_double")
            else:
                outcome = self.tr("outcome_win", name=result.team_names[result.winner])
                if result.forfeits:
                    outcome += self.tr("outcome_forfeit")
            line = (f"{fixture.team_a.name} {result.score[0]}:{result.score[1]} "
                    f"{fixture.team_b.name} — {outcome}")
            draw_text(surface, self.fonts.mono_small, line, (x, y), TEXT_DIM)
            y += 18
        if len(played) > max_rows:
            draw_text(surface, self.fonts.mono_small,
                      self.tr("more_matches", count=len(played) - max_rows),
                      (x, y), TEXT_FAINT)

        hint_y = card.bottom - 30
        if tournament.protocol_path:
            draw_text(surface, self.fonts.tiny,
                      self.tr("protocol", path=tournament.protocol_path),
                      (card.centerx, hint_y - 24), TEXT_FAINT, align="center")
        draw_text(surface, self.fonts.small,
                  self.tr("final_hint"),
                  (card.centerx, hint_y), TEXT_DIM, align="center")
