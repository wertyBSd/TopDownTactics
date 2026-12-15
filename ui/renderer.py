"""Отрисовка матча в pygame.

Движок не знает про pygame: рендерер читает публичные поля ``Match``
и рисует карту, ботов, эффекты и HUD. Вся статика карты кэшируется
в отдельную поверхность, поэтому каждый кадр перерисовывается только
динамика.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import pygame

from engine import config
from engine.geometry import v_dist
from engine.map import COLS, ROWS, TILE
from engine.round import REASON_LABELS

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
FLOOR_A = (33, 36, 44)
FLOOR_B = (36, 39, 48)
WALL = (64, 68, 82)
WALL_EDGE = (90, 96, 114)
WOOD = (118, 88, 56)
WOOD_EDGE = (158, 122, 76)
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
    def __init__(self) -> None:
        pygame.font.init()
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

    @staticmethod
    def _font(size: int, bold: bool = False) -> pygame.font.Font:
        names = "segoeui,arial,dejavusans,liberationsans,freesans"
        try:
            return pygame.font.SysFont(names, size, bold=bold)
        except Exception:
            return pygame.font.Font(None, size)

    @staticmethod
    def _mono(size: int, bold: bool = False) -> pygame.font.Font:
        names = "consolas,couriernew,dejavusansmono,liberationmono"
        try:
            return pygame.font.SysFont(names, size, bold=bold)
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
    if not (0 <= c < COLS and 0 <= r < ROWS) or game_map.tiles[r][c] != 0:
        return (x, y)

    step_c = 1 if dx > 0 else -1
    step_r = 1 if dy > 0 else -1
    inf = float("inf")
    t_max_x = (((c + 1) * TILE - x) / dx) if abs(dx) > 1e-9 else inf
    t_max_y = (((r + 1) * TILE - y) / dy) if abs(dy) > 1e-9 else inf
    t_delta_x = abs(TILE / dx) if abs(dx) > 1e-9 else inf
    t_delta_y = abs(TILE / dy) if abs(dy) > 1e-9 else inf
    t = 0.0
    tiles = game_map.tiles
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
        if tiles[r][c] != 0:
            return (x + dx * min(1.0, t), y + dy * min(1.0, t))
    return (x + dx, y + dy)


# ---------------------------------------------------------------------------
# Рендерер
# ---------------------------------------------------------------------------
class Renderer:
    def __init__(self) -> None:
        self.fonts = Fonts()
        self._map_surface: Optional[pygame.Surface] = None
        self._map_id = None
        self._cone_layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        self._fx_layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)

    # ------------------------------------------------------------------
    # Статическая карта
    # ------------------------------------------------------------------
    def _ensure_map(self, game_map) -> pygame.Surface:
        if self._map_surface is not None and self._map_id == id(game_map):
            return self._map_surface
        surface = pygame.Surface((MAP_W, MAP_H))
        surface.fill(VOID)
        for r in range(ROWS):
            for c in range(COLS):
                if game_map.tiles[r][c] == 0:
                    color = FLOOR_A if (r + c) % 2 == 0 else FLOOR_B
                    pygame.draw.rect(surface, color, (c * TILE, r * TILE, TILE, TILE))
        for wall in game_map.walls:
            rect = pygame.Rect(int(wall.x), int(wall.y), int(wall.w), int(wall.h))
            if wall.penetrable:
                pygame.draw.rect(surface, WOOD, rect)
                pygame.draw.rect(surface, WOOD_EDGE, rect, 2)
                for offset in range(8, int(wall.h), 12):
                    pygame.draw.line(surface, _scale(WOOD_EDGE, 0.75),
                                     (rect.x + 3, rect.y + offset),
                                     (rect.right - 3, rect.y + offset), 1)
            else:
                pygame.draw.rect(surface, WALL, rect)
                pygame.draw.rect(surface, WALL_EDGE, rect, 2)

        # Пленты и точки спавна рисуем на альфа-слое поверх пола.
        overlay = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        for site in game_map.sites:
            cx, cy = int(site.x), int(site.y)
            radius = int(site.radius)
            pygame.draw.circle(overlay, (235, 128, 58, 26), (cx, cy), radius)
            pygame.draw.circle(overlay, (235, 150, 80, 140), (cx, cy), radius, 2)
            pygame.draw.circle(overlay, (235, 150, 80, 80), (cx, cy), radius - 8, 1)
            letter = self.fonts.huge.render(site.name, True, (240, 170, 100))
            letter.set_alpha(80)
            rect = letter.get_rect(center=(cx, cy))
            overlay.blit(letter, rect)
        for side, spawns in ((config.ATTACK, game_map.attack_spawns),
                             (config.DEFENSE, game_map.defense_spawns)):
            color = SIDE_COLORS[side]
            for x, y in spawns:
                pygame.draw.circle(overlay, (*color, 90), (int(x), int(y)), 10, 2)
                pygame.draw.line(overlay, (*color, 90),
                                 (int(x) - 6, int(y) + 6), (int(x), int(y) + 1), 2)
                pygame.draw.line(overlay, (*color, 90),
                                 (int(x) + 6, int(y) + 6), (int(x), int(y) + 1), 2)
            label = self.fonts.small_bold.render(
                "T" if side == config.ATTACK else "CT", True, color)
            label.set_alpha(110)
            x0, y0 = spawns[-1]
            overlay.blit(label, (int(x0) + 12, int(y0) - 10))

        surface.blit(overlay, (0, 0))
        self._map_surface = surface
        self._map_id = id(game_map)
        return surface

    # ------------------------------------------------------------------
    # Эффекты и боты
    # ------------------------------------------------------------------
    def _draw_cone(self, layer: pygame.Surface, match, player) -> None:
        if not player.alive:
            return
        base = SIDE_COLORS[player.side]
        color = (*base, 26)
        distance = config.VIEW_RANGE
        half = config.VIEW_FOV / 2.0
        rays = 13
        points = [(player.x, player.y)]
        for i in range(rays + 1):
            angle = player.angle - half + (2.0 * half) * i / rays
            points.append(ray_end(match.map, player.x, player.y, angle, distance))
        pygame.draw.polygon(layer, color, points)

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

    def _draw_players(self, surface: pygame.Surface, match) -> None:
        for player in match.players:
            if not player.alive:
                continue
            x, y = int(player.x), int(player.y)
            color = SIDE_COLORS[player.side]
            radius = int(config.PLAYER_RADIUS)
            pygame.draw.circle(surface, (8, 9, 12), (x, y), radius + 3)
            pygame.draw.circle(surface, color, (x, y), radius)
            pygame.draw.circle(surface, _scale(color, 1.35), (x, y), radius, 2)
            end = (x + math.cos(player.angle) * (radius + 9),
                   y + math.sin(player.angle) * (radius + 9))
            pygame.draw.line(surface, WHITE, (x, y), end, 2)

            if player.has_bomb:
                pygame.draw.rect(surface, (245, 215, 90), (x - 4, y - 4, 8, 8))
                pygame.draw.rect(surface, (60, 48, 10), (x - 4, y - 4, 8, 8), 1)

            if player.blind > 0:
                pygame.draw.circle(surface, (255, 255, 255), (x, y), radius + 6, 2)

            # HP и броня.
            bar_w = 34
            bx = x - bar_w // 2
            by = y - radius - 20
            pygame.draw.rect(surface, (10, 11, 14), (bx - 1, by - 1, bar_w + 2, 6))
            ratio = max(0.0, min(1.0, player.hp / config.PLAYER_HP))
            hp_color = GOOD if ratio > 0.55 else WARN if ratio > 0.25 else BAD
            pygame.draw.rect(surface, hp_color, (bx, by, int(bar_w * ratio), 4))
            if player.armor > 0:
                pygame.draw.rect(surface, (120, 160, 220), (bx, by + 5, bar_w, 2))

            name = ellipsize(self.fonts.tiny_bold, player.name, 110)
            draw_text(surface, self.fonts.tiny_bold, name,
                      (x, by - 16), (225, 228, 236), align="center", shadow=True)
            draw_text(surface, self.fonts.tiny, player.weapon.name,
                      (x, y + radius + 4), TEXT_DIM, align="center", shadow=True)

    def _draw_effects(self, surface: pygame.Surface, match) -> None:
        for tracer in match.tracers:
            alpha = max(0.0, min(1.0, tracer["ttl"] / tracer["max"]))
            color = SIDE_COLORS.get(tracer["side"], WHITE)
            if tracer["hit"]:
                color = _scale(color, 0.6 + 0.6 * alpha)
            else:
                color = _scale(color, 0.45 + 0.55 * alpha)
            pygame.draw.line(surface, color,
                             (tracer["x1"], tracer["y1"]),
                             (tracer["x2"], tracer["y2"]), 2 if tracer["hit"] else 1)

        for impact in match.impacts:
            alpha = max(0.0, min(1.0, impact["ttl"] / 0.35))
            radius = 3 if impact["kind"] == "blood" else 2
            color = (220, 70, 60) if impact["kind"] == "blood" else (240, 214, 140)
            pygame.draw.circle(surface, _scale(color, 0.5 + 0.5 * alpha),
                               (int(impact["x"]), int(impact["y"])), radius)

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

        for grenade in match.grenades:
            gx, gy = grenade.pos
            color = {"he": (90, 150, 80), "smoke": (180, 184, 192),
                     "flash": (250, 245, 210)}.get(grenade.kind, WHITE)
            pygame.draw.circle(surface, (10, 12, 16), (int(gx), int(gy)), 5)
            pygame.draw.circle(surface, color, (int(gx), int(gy)), 4)
        surface.blit(layer, (0, 0))

    # ------------------------------------------------------------------
    # HUD
    # ------------------------------------------------------------------
    def _draw_topbar(self, surface: pygame.Surface, match) -> None:
        bar = pygame.Surface((MAP_W, 56), pygame.SRCALPHA)
        bar.fill((8, 9, 13, 175))
        surface.blit(bar, (0, 0))
        team0, team1 = match.teams
        color0 = SIDE_COLORS[team0.side]
        color1 = SIDE_COLORS[team1.side]

        draw_text(surface, self.fonts.h2, team0.name, (24, 14), color0, shadow=True)
        draw_text(surface, self.fonts.small, config.SIDE_LABELS[team0.side],
                  (24, 44), TEXT_DIM)
        draw_text(surface, self.fonts.h1, str(team0.score), (MAP_W // 2 - 74, 12),
                  color0, align="right", shadow=True)

        draw_text(surface, self.fonts.h1, str(team1.score), (MAP_W // 2 + 74, 12),
                  color1, align="left", shadow=True)
        draw_text(surface, self.fonts.h2, team1.name, (MAP_W - 24, 14), color1,
                  align="right", shadow=True)
        draw_text(surface, self.fonts.small, config.SIDE_LABELS[team1.side],
                  (MAP_W - 24, 44), TEXT_DIM, align="right")

        state = match.round_state
        if state.phase == "buy":
            phase = f"ЗАКУПКА {state.buy_left:0.1f}"
        elif state.phase == "live":
            phase = f"{int(state.time_left // 60)}:{int(state.time_left % 60):02d}"
        else:
            phase = "КОНЕЦ РАУНДА"
        draw_text(surface, self.fonts.small_bold, f"РАУНД {state.number} / {config.MATCH_MAX_ROUNDS}",
                  (MAP_W // 2, 12), TEXT_DIM, align="center")
        draw_text(surface, self.fonts.h2, phase, (MAP_W // 2, 30), TEXT, align="center")

        # Счётчик живых.
        alive_t = len([p for p in match.players if p.side == config.ATTACK and p.alive])
        alive_ct = len([p for p in match.players if p.side == config.DEFENSE and p.alive])
        draw_text(surface, self.fonts.small_bold, f"живых {alive_t}",
                  (MAP_W // 2 - 150, 20), SIDE_COLORS[config.ATTACK], align="right")
        draw_text(surface, self.fonts.small_bold, f"живых {alive_ct}",
                  (MAP_W // 2 + 150, 20), SIDE_COLORS[config.DEFENSE])

    def _draw_killfeed(self, surface: pygame.Surface, match) -> None:
        x = MAP_W - 14
        y = 64
        for entry in reversed(match.killfeed[-6:]):
            alpha = max(0.0, min(1.0, entry["ttl"] / 6.0))
            alpha = int(120 + 135 * alpha)
            killer_color = SIDE_COLORS.get(entry["killer_side"], TEXT_DIM)
            victim_color = SIDE_COLORS.get(entry["victim_side"], TEXT_DIM)
            victim = ellipsize(self.fonts.small_bold, entry["victim"], 150)
            rect = draw_text(surface, self.fonts.small_bold, victim, (x, y),
                             victim_color, align="right", shadow=True, alpha=alpha)
            draw_text(surface, self.fonts.small, entry["weapon"],
                      (rect.left - 8, y + 1), TEXT_DIM, align="right",
                      shadow=True, alpha=alpha)
            weapon_rect = self.fonts.small.render(entry["weapon"], True, TEXT_DIM)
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
            draw_text(surface, self.fonts.body_bold, event["text"],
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
    ) -> None:
        panel = pygame.Rect(MAP_W, 0, PANEL_W, SCREEN_H)
        pygame.draw.rect(surface, PANEL_BG, panel)
        pygame.draw.line(surface, PANEL_LINE, (MAP_W, 0), (MAP_W, SCREEN_H), 2)

        x = MAP_W + 16
        width = PANEL_W - 32
        y = 12
        draw_text(surface, self.fonts.small_bold, "СОСТАВ", (x, y), TEXT_DIM)
        seed = f"seed {match.seed}"
        draw_text(surface, self.fonts.tiny, seed, (x + width, y + 1), TEXT_FAINT,
                  align="right")
        y += 24

        ordered = sorted(match.teams, key=lambda team: 0 if team.side == config.ATTACK else 1)
        for team in ordered:
            color = SIDE_COLORS[team.side]
            pygame.draw.rect(surface, SIDE_DARK[team.side], (x, y, width, 24))
            draw_text(surface, self.fonts.small_bold,
                      config.SIDE_LABELS[team.side], (x + 6, y + 4), color)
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
                          f"{player.weapon.name} · {player.ammo}",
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
        hints = [f"Скорость: {speed_label}"]
        if paused:
            hints.append("ПАУЗА")
        hints += ["1/2/5 — скорость · 0 — мгновенно",
                  "ПРОБЕЛ — пауза · ESC — меню"]
        if standings is not None:
            hints.append("P — сохранить протокол")
        hint_top = SCREEN_H - 12 - len(hints) * 17
        hy = hint_top
        for line in hints:
            color = WARN if line == "ПАУЗА" else TEXT_FAINT
            draw_text(surface, self.fonts.tiny, line, (x, hy), color)
            hy += 17

        divider = hint_top - 10
        if standings is not None:
            rows = list(standings[:8])
            table_h = 22 + 18 * len(rows) + 6
            table_top = divider - 8 - table_h
            pygame.draw.line(surface, PANEL_LINE, (x, table_top - 8),
                             (x + width, table_top - 8), 1)
            draw_text(surface, self.fonts.small_bold, "ТУРНИР", (x, table_top), TEXT_DIM)
            if progress is not None:
                draw_text(surface, self.fonts.tiny,
                          f"матч {progress[0]}/{progress[1]}",
                          (x + width, table_top + 2), TEXT_FAINT, align="right")
            header = (f"{'#':>2} {'Команда':<10} {'И':>2} {'В':>2} {'Н':>2} "
                      f"{'П':>2} {'+/-':>3} {'О':>2}")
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
                draw_text(surface, self.fonts.small_bold, "ИСТОРИЯ РАУНДОВ",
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
                    reason = REASON_LABELS.get(result.reason, result.reason)
                    draw_text(surface, self.fonts.tiny, f"R{result.number}",
                              (x + 2, ty), TEXT_FAINT)
                    draw_text(surface, self.fonts.tiny_bold, name, (x + 28, ty),
                              color)
                    draw_text(surface, self.fonts.tiny, reason,
                              (x + width - 2, ty), TEXT_FAINT, align="right")
                    ty += row_h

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
        surface.blit(self._ensure_map(match.map), (0, 0))

        self._cone_layer.fill((0, 0, 0, 0))
        # Конусы союзников ярче, врагов — бледнее.
        for player in match.players:
            if player.alive:
                self._draw_cone(self._cone_layer, match, player)
        surface.blit(self._cone_layer, (0, 0))

        self._draw_bomb(surface, match)
        self._draw_players(surface, match)
        self._draw_effects(surface, match)
        self._draw_topbar(surface, match)
        self._draw_killfeed(surface, match)
        self._draw_messages(surface, match)
        self._draw_sidebar(surface, match, speed_label, paused,
                           standings=standings, progress=progress,
                           protocol_path=protocol_path)

        if paused:
            self._banner(surface, "ПАУЗА", "ПРОБЕЛ — продолжить", WARN)
        elif match.finished and finished_overlay:
            if match.is_draw:
                title = "НИЧЬЯ"
                subtitle = f"{match.teams[0].score} : {match.teams[1].score}"
                color = TEXT
            else:
                winner = match.teams[match.winner] if match.winner is not None else match.teams[0]
                title = f"ПОБЕДА: {winner.name}"
                subtitle = f"{match.teams[0].score} : {match.teams[1].score}"
                color = SIDE_COLORS[winner.side]
            self._banner(surface, title, subtitle, color,
                         hint="R — новый матч · ESC — в меню")

    def _banner(self, surface: pygame.Surface, title: str, subtitle: str,
                color, hint: str = "") -> None:
        layer = pygame.Surface((MAP_W, MAP_H), pygame.SRCALPHA)
        layer.fill((6, 7, 10, 120))
        surface.blit(layer, (0, 0))
        card = pygame.Rect(MAP_W // 2 - 320, MAP_H // 2 - 110, 640, 220)
        pygame.draw.rect(surface, (18, 20, 27), card)
        pygame.draw.rect(surface, color, card, 2)
        draw_text(surface, self.fonts.huge, title, (card.centerx, card.y + 42),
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
        draw_text(surface, self.fonts.h1, "ТУРНИР ЗАВЕРШЁН",
                  (card.centerx, card.y + 18), (240, 214, 140), align="center", shadow=True)
        champion = tournament.winner()
        if champion is not None:
            draw_text(surface, self.fonts.huge, champion.name,
                      (card.centerx, card.y + 64), (245, 222, 150), align="center",
                      shadow=True)
        draw_text(surface, self.fonts.body,
                  "победа — 3 · ничья — 1 · поражение — 0   |   "
                  "тай-брейк: очки → разница раундов → раунды",
                  (card.centerx, card.y + 140), TEXT_DIM, align="center")

        x = card.x + 44
        y = card.y + 190
        header = (f"{'#':>2}  {'Команда':<22} {'И':>3} {'В':>3} {'Н':>3} {'П':>3} "
                  f"{'Раунды':>9} {'+/-':>5} {'Очки':>5}")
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
        draw_text(surface, self.fonts.small_bold, "МАТЧИ", (x, y), TEXT_DIM)
        y += 22
        footer = card.bottom - 86
        played = [f for f in tournament.fixtures if f.result is not None]
        max_rows = max(0, int((footer - y) / 18))
        for fixture in played[:max_rows]:
            result = fixture.result
            outcome = "ничья" if result.draw else f"победа {result.team_names[result.winner]}"
            line = (f"{fixture.team_a.name} {result.score[0]}:{result.score[1]} "
                    f"{fixture.team_b.name} — {outcome}")
            draw_text(surface, self.fonts.mono_small, line, (x, y), TEXT_DIM)
            y += 18
        if len(played) > max_rows:
            draw_text(surface, self.fonts.mono_small,
                      f"…ещё {len(played) - max_rows} матчей — в протоколе",
                      (x, y), TEXT_FAINT)

        hint_y = card.bottom - 30
        if tournament.protocol_path:
            draw_text(surface, self.fonts.tiny,
                      f"Протокол: {tournament.protocol_path}",
                      (card.centerx, hint_y - 24), TEXT_FAINT, align="center")
        draw_text(surface, self.fonts.small,
                  "P — сохранить протокол · ENTER — новый турнир · ESC — в меню",
                  (card.centerx, hint_y), TEXT_DIM, align="center")
