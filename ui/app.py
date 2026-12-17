"""Pygame-приложение: меню, выбор команд, матч и турнир.

Симуляция живёт в ``engine``, здесь только ввод и отрисовка. Матч всегда
шагает фиксированными тиками, поэтому скорость 1×/2×/5× и «мгновенно»
не меняют результат — только темп показа.
"""

from __future__ import annotations

import random
import time
import warnings
from typing import Callable, List, Optional, Sequence, Tuple

import pygame
from pygame._sdl2.video import Window

from engine import config
from engine.loader import TeamSpec, discover_bots
from engine.match import Match
from engine.sandbox import BotTimeout
from engine.scenarios import Scenario
from engine.tournament import Tournament
from engine.trace import DecisionLogWriter, TraceWriter
from ui import flags, i18n, renderer
from ui.renderer import (
    BAD,
    GOOD,
    MAP_H,
    MAP_W,
    SCREEN_H,
    SCREEN_W,
    SIDE_COLORS,
    TEXT,
    TEXT_DIM,
    TEXT_FAINT,
    WARN,
    WHITE,
    Renderer,
    draw_text,
    ellipsize,
)

SPLASH_HOLD_MS = 2000
SPLASH_FADE_MS = 750
ASSETS_DIR = config.ROOT_DIR / "ui" / "assets"
BOT_GRID_COLUMNS = 2
BOT_GRID_ROWS = 7


class App:
    def __init__(self, honest_info: bool = True, mode: str = "bomb",
                 site_policy: str = "all", team_separation: bool = False,
                 map_pool: Optional[Sequence[Scenario]] = None) -> None:
        pygame.init()
        self.language = i18n.load_language()
        self.match_logging, self.log_tournaments = i18n.load_logging_settings()
        pygame.display.set_caption(self.tr("caption"))
        self.canvas = pygame.Surface((SCREEN_W, SCREEN_H))
        self.display = pygame.display.set_mode((SCREEN_W, SCREEN_H),
                                               pygame.RESIZABLE)
        Window.from_display_module().maximize()
        self.screen = self.canvas
        self.clock = pygame.time.Clock()
        self.renderer = Renderer(self.language)
        self.honest_info = bool(honest_info)
        self.mode = mode
        self.site_policy = site_policy
        self.team_separation = bool(team_separation)
        self.map_pool = list(map_pool) if map_pool is not None else None
        self.running = True
        self.fullscreen = False
        self.window_size = (SCREEN_W, SCREEN_H)
        self._present_scale = 1.0
        self._present_offset = (0, 0)
        self._panning = False
        self._pan_last = (0.0, 0.0)
        self.screen_name = "menu"
        self._buttons: List[Tuple[pygame.Rect, Callable[[], None]]] = []
        self._language_menu_open = False

        self.bots: List[TeamSpec] = []
        self.failed: List[TeamSpec] = []
        self.team_size = config.DEFAULT_TEAM_SIZE
        self.match_selection: List[TeamSpec] = []
        self.tournament_selection: List[TeamSpec] = []
        self.tournament_specs: List[TeamSpec] = []
        self._bot_grid_row = 0
        self.reload_bots()
        self.notice = ""
        self.notice_until = 0.0

        self.match: Optional[Match] = None
        self.tournament: Optional[Tournament] = None
        self.speed = 1
        self.paused = False
        self._accumulator = 0.0
        self._background = self._build_background()
        self._menu_background = self._load_menu_background()
        self._splash_started: Optional[int] = None
        self._splash_logo = self._load_splash_logo()
        if self._splash_logo is not None:
            self.screen_name = "splash"

    def tr(self, key: str, **values: object) -> str:
        return i18n.translate(self.language, key, **values)

    # ------------------------------------------------------------------
    def _load_splash_logo(self) -> Optional[pygame.Surface]:
        path = ASSETS_DIR / "logo.png"
        try:
            image = pygame.image.load(str(path)).convert_alpha()
        except (OSError, pygame.error) as exc:
            warnings.warn(f"Не удалось загрузить логотип {path}: {exc}", RuntimeWarning)
            return None
        width, height = image.get_size()
        scale = min(SCREEN_W * 0.82 / width, SCREEN_H * 0.82 / height)
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        return pygame.transform.scale(image, size)

    def reload_bots(self) -> None:
        specs = discover_bots()
        self.bots = list(specs)
        self._bot_grid_row = 0
        self.failed = [s for s in specs if not s.ok]
        self.tournament_selection = list(self.bots)
        if len(self.match_selection) < 2:
            self.match_selection = list(self.bots[:2])

    # ------------------------------------------------------------------
    # Вспомогательные элементы
    # ------------------------------------------------------------------
    def _build_background(self) -> pygame.Surface:
        surface = pygame.Surface((SCREEN_W, SCREEN_H))
        for y in range(SCREEN_H):
            t = y / SCREEN_H
            color = (int(12 + 10 * t), int(13 + 12 * t), int(18 + 16 * t))
            pygame.draw.line(surface, color, (0, y), (SCREEN_W, y))
        grid = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        for x in range(0, SCREEN_W, 64):
            pygame.draw.line(grid, (70, 90, 130, 10), (x, 0), (x, SCREEN_H))
        for y in range(0, SCREEN_H, 64):
            pygame.draw.line(grid, (70, 90, 130, 10), (0, y), (SCREEN_W, y))
        surface.blit(grid, (0, 0))
        return surface

    def _load_menu_background(self) -> Optional[pygame.Surface]:
        path = ASSETS_DIR / "menu_background.jpg"
        try:
            image = pygame.image.load(str(path)).convert()
        except (OSError, pygame.error) as exc:
            warnings.warn(f"Не удалось загрузить фон меню {path}: {exc}", RuntimeWarning)
            return None
        width, height = image.get_size()
        scale = max(SCREEN_W / width, SCREEN_H / height)
        size = (max(SCREEN_W, round(width * scale)), max(SCREEN_H, round(height * scale)))
        image = pygame.transform.smoothscale(image, size)
        background = pygame.Surface((SCREEN_W, SCREEN_H))
        background.blit(image, image.get_rect(center=(SCREEN_W // 2, SCREEN_H // 2)))
        return background

    def _toast(self, text: str) -> None:
        self.notice = text
        self.notice_until = time.time() + 3.0

    def _draw_toast(self) -> None:
        if self.notice and time.time() < self.notice_until:
            pygame.draw.rect(self.screen, (30, 33, 42),
                             (SCREEN_W // 2 - 260, 12, 520, 34), border_radius=8)
            draw_text(self.screen, self.renderer.fonts.small_bold, self.notice,
                      (SCREEN_W // 2, 20), WARN, align="center")

    def _button(self, rect: pygame.Rect, label: str,
                action: Callable[[], None], enabled: bool = True,
                color: Tuple[int, int, int] = (58, 64, 82),
                font: Optional[pygame.font.Font] = None) -> None:
        hover = enabled and rect.collidepoint(pygame.mouse.get_pos())
        base = color
        if not enabled:
            base = (36, 38, 46)
        elif hover:
            base = renderer._scale(color, 1.3)
        pygame.draw.rect(self.screen, base, rect, border_radius=10)
        border = renderer._scale(base, 1.5) if enabled else (48, 50, 58)
        pygame.draw.rect(self.screen, border, rect, 2, border_radius=10)
        used_font = font or self.renderer.fonts.h2
        text_height = used_font.size(label)[1]
        draw_text(self.screen, used_font, label,
                  (rect.centerx, rect.centery - text_height // 2),
                  TEXT if enabled else TEXT_FAINT, align="center")
        if enabled:
            self._buttons.append((rect, action))

    def _card(self, rect: pygame.Rect, spec: TeamSpec, marker: str = "",
              side: Optional[str] = None, enabled: bool = True) -> None:
        selected = bool(marker)
        hover = enabled and rect.collidepoint(pygame.mouse.get_pos())
        bg = (34, 38, 48) if not selected else (
            tuple(int(c * 0.35) for c in SIDE_COLORS[side]) if side else (44, 48, 60))
        if hover:
            bg = renderer._scale(bg, 1.2)
        pygame.draw.rect(self.screen, bg, rect, border_radius=8)
        border = SIDE_COLORS[side] if selected and side else (
            (62, 68, 84) if enabled else (40, 42, 50))
        pygame.draw.rect(self.screen, border, rect, 2, border_radius=8)
        name = ellipsize(self.renderer.fonts.body_bold, spec.name, rect.w - 150)
        draw_text(self.screen, self.renderer.fonts.body_bold, name,
                  (rect.x + 14, rect.y + 12), TEXT if enabled else TEXT_FAINT)
        if spec.load_error:
            status, color = self.tr("load_error"), BAD
        else:
            status, color = self.tr("ready"), GOOD
        draw_text(self.screen, self.renderer.fonts.tiny, status,
                  (rect.right - 14, rect.y + 16), color, align="right")
        if marker:
            tag = pygame.Rect(rect.right - 66, rect.y + 8, 52, rect.h - 16)
            pygame.draw.rect(self.screen, SIDE_COLORS[side], tag, border_radius=6)
            draw_text(self.screen, self.renderer.fonts.small_bold, marker,
                      (tag.centerx, tag.y + 6), (18, 20, 26), align="center")

    def _checkbox_row(self, rect: pygame.Rect, spec: TeamSpec, checked: bool) -> None:
        hover = rect.collidepoint(pygame.mouse.get_pos())
        bg = (38, 43, 55) if checked else ((30, 33, 41) if not hover else (36, 40, 50))
        pygame.draw.rect(self.screen, bg, rect, border_radius=8)
        pygame.draw.rect(self.screen, (70, 78, 96), rect, 1, border_radius=8)
        box = pygame.Rect(rect.x + 10, rect.y + rect.h // 2 - 10, 20, 20)
        pygame.draw.rect(self.screen, (20, 22, 28), box, border_radius=4)
        pygame.draw.rect(self.screen, GOOD if checked else (80, 86, 100), box, 2,
                         border_radius=4)
        if checked:
            pygame.draw.line(self.screen, GOOD, (box.x + 5, box.centery),
                             (box.centerx, box.bottom - 6), 2)
            pygame.draw.line(self.screen, GOOD, (box.centerx, box.bottom - 6),
                             (box.right - 4, box.y + 5), 2)
        name = ellipsize(self.renderer.fonts.body_bold, spec.name, rect.w - 120)
        draw_text(self.screen, self.renderer.fonts.body_bold, name,
                  (rect.x + 42, rect.y + 10), TEXT)
        draw_text(self.screen, self.renderer.fonts.tiny,
                  self.tr("ready" if spec.ok else "error"),
                  (rect.right - 12, rect.y + 14), GOOD if spec.ok else BAD,
                  align="right")

    # ------------------------------------------------------------------
    # Общие заголовки
    # ------------------------------------------------------------------
    def _screen_header(self, title: str, subtitle: str) -> None:
        draw_text(self.screen, self.renderer.fonts.h1, title, (60, 30), TEXT,
                  shadow=True)
        draw_text(self.screen, self.renderer.fonts.body, subtitle, (62, 82), TEXT_DIM)

    def _select_language(self, language: str) -> None:
        try:
            i18n.save_language(language)
        except OSError as exc:
            self._toast(self.tr("save_error", error=exc))
            self._language_menu_open = False
            return
        self.renderer.set_language(language)
        self.language = language
        pygame.display.set_caption(self.tr("caption"))
        self._language_menu_open = False
        self._buttons = []

    def _draw_language_selector(self) -> None:
        button = pygame.Rect(SCREEN_W - 94, 20, 64, 40)
        if self._language_menu_open:
            self._buttons.append((pygame.Rect(0, 0, SCREEN_W, SCREEN_H),
                                  lambda: setattr(self, "_language_menu_open", False)))
        pygame.draw.rect(self.screen, (25, 28, 37), button, border_radius=6)
        flags.draw_flag(self.screen, pygame.Rect(button.x + 8, button.y + 10, 32, 20),
                        self.language)
        draw_text(self.screen, self.renderer.fonts.small, "▼", (button.right - 10, button.y + 9),
                  TEXT, align="right")
        self._buttons.append((button, lambda: setattr(
            self, "_language_menu_open", not self._language_menu_open)))
        if not self._language_menu_open:
            return
        for index, (code, name) in enumerate(i18n.LANGUAGES.items()):
            row = pygame.Rect(SCREEN_W - 212, button.bottom + 5 + index * 36, 182, 36)
            pygame.draw.rect(self.screen, (35, 40, 51) if code == self.language else (22, 25, 33),
                             row)
            pygame.draw.rect(self.screen, (72, 78, 93), row, 1)
            flags.draw_flag(self.screen, pygame.Rect(row.x + 8, row.y + 8, 32, 20), code)
            draw_text(self.screen, self.renderer.language_font(code), name,
                      (row.x + 50, row.y + 9), TEXT)
            self._buttons.append((row, lambda selected=code: self._select_language(selected)))

    # ------------------------------------------------------------------
    # Меню
    # ------------------------------------------------------------------
    def draw_menu(self) -> None:
        self.screen.blit(self._menu_background if self._menu_background is not None
                         else self._background, (0, 0))
        draw_text(self.screen, self.renderer.fonts.title, "TOP-DOWN TACTICS",
                  (SCREEN_W // 2, 84), WHITE, align="center", shadow=True)
        draw_text(self.screen, self.renderer.fonts.h2,
                  self.tr("tagline"),
                  (SCREEN_W // 2, 162), SIDE_COLORS[config.ATTACK], align="center")
        draw_text(self.screen, self.renderer.fonts.small_bold,
                  self.tr("setting"),
                  (SCREEN_W // 2, 192), TEXT, align="center")
        info_mode = self.tr("honest" if self.honest_info else "legacy")
        draw_text(self.screen, self.renderer.fonts.small,
                  self.tr("info_line", info=info_mode, mode=self.tr(f"mode_{self.mode}"),
                          sites=self.tr(f"sites_{self.site_policy}")),
                  (SCREEN_W // 2, 220), TEXT, align="center")

        x, w, h = 190, 460, 66
        self._button(pygame.Rect(x, 270, w, h), self.tr("match"),
                     self._goto_match_setup, enabled=len(self.bots) >= 2,
                     color=(52, 78, 58))
        self._button(pygame.Rect(x, 352, w, h), self.tr("tournament_menu"),
                     self._goto_tournament_setup, enabled=len(self.bots) >= 2,
                     color=(58, 64, 96))
        self._button(pygame.Rect(x, 434, w, h), self.tr("settings"),
                     self._goto_settings, color=(58, 64, 82))
        self._button(pygame.Rect(x, 516, w, h), self.tr("exit"), self._quit,
                     color=(76, 48, 48))

        card = pygame.Rect(730, 250, 690, 360)
        pygame.draw.rect(self.screen, (22, 25, 33), card, border_radius=14)
        pygame.draw.rect(self.screen, (52, 58, 74), card, 2, border_radius=14)
        draw_text(self.screen, self.renderer.fonts.h2, self.tr("how"),
                  (card.x + 28, card.y + 22), WARN)
        bullets = [self.tr(key) for key in
                   ("help_bot", "help_info", "help_error", "help_rounds", "help_ticks")]
        y = card.y + 70
        for i, paragraph in enumerate(bullets):
            for line in renderer.wrap_text(self.renderer.fonts.body, paragraph, card.w - 56):
                draw_text(self.screen, self.renderer.fonts.body, line,
                          (card.x + 28, y), TEXT if i % 2 == 0 else TEXT_DIM)
                y += 27

        status_y = 650
        loaded = len(self.bots) - len(self.failed)
        draw_text(self.screen, self.renderer.fonts.small_bold,
                  self.tr("loaded", count=loaded),
                  (SCREEN_W // 2, status_y), GOOD if loaded >= 2 else BAD,
                  align="center")
        if self.failed:
            names = ", ".join(spec.name for spec in self.failed)
            draw_text(self.screen, self.renderer.fonts.tiny,
                      self.tr("failed", names=names), (SCREEN_W // 2, status_y + 24),
                      BAD, align="center")
        if len(self.bots) < 2:
            draw_text(self.screen, self.renderer.fonts.body,
                      self.tr("need_bots"),
                      (SCREEN_W // 2, status_y + 52), WARN, align="center")
        draw_text(self.screen, self.renderer.fonts.small,
                  self.tr("menu_hint"),
                  (SCREEN_W // 2, SCREEN_H - 26), TEXT_DIM, align="center")
        self._draw_language_selector()
        self._draw_toast()

    def draw_settings(self) -> None:
        self.screen.blit(self._background, (0, 0))
        self._screen_header(self.tr("settings"), self.tr("settings_subtitle"))
        panel = pygame.Rect(300, 180, 1000, 420)
        pygame.draw.rect(self.screen, (22, 25, 33), panel, border_radius=14)
        pygame.draw.rect(self.screen, (52, 58, 74), panel, 2, border_radius=14)
        mode_label = self.tr(f"logging_{self.match_logging}")
        self._button(
            pygame.Rect(350, 235, 900, 72),
            self.tr("logging_mode", mode=mode_label),
            self._cycle_match_logging,
            color=(52, 70, 90),
        )
        tournament_state = self.tr("enabled" if self.log_tournaments else "disabled")
        self._button(
            pygame.Rect(350, 335, 900, 72),
            self.tr("logging_tournaments", state=tournament_state),
            self._toggle_tournament_logging,
            color=(52, 70, 90),
        )
        for index, line in enumerate(renderer.wrap_text(
                self.renderer.fonts.body, self.tr("logging_description"), 880)):
            draw_text(self.screen, self.renderer.fonts.body, line,
                      (360, 445 + index * 28), TEXT_DIM)
        draw_text(self.screen, self.renderer.fonts.small,
                  self.tr("logging_folder", path=str(config.REPORTS_DIR)),
                  (360, 535), TEXT)
        self._button(pygame.Rect(350, 630, 220, 58), self.tr("back"),
                     self._back_to_menu, color=(58, 64, 82))
        self._draw_toast()

    def _goto_settings(self) -> None:
        self.screen_name = "settings"
        self._buttons = []

    def _save_logging_settings(self, mode: str, log_tournaments: bool) -> None:
        try:
            i18n.save_logging_settings(mode, log_tournaments)
        except (OSError, ValueError) as exc:
            self._toast(self.tr("save_error", error=exc))
            return
        self.match_logging = mode
        self.log_tournaments = log_tournaments
        self._buttons = []

    def _cycle_match_logging(self) -> None:
        modes = i18n.LOGGING_MODES
        current = getattr(self, "match_logging", "off")
        next_mode = modes[(modes.index(current) + 1) % len(modes)]
        self._save_logging_settings(next_mode, getattr(self, "log_tournaments", True))

    def _toggle_tournament_logging(self) -> None:
        self._save_logging_settings(
            getattr(self, "match_logging", "off"),
            not getattr(self, "log_tournaments", True),
        )

    def _goto_match_setup(self) -> None:
        self.screen_name = "match_setup"
        self.match_selection = list(self.bots[:2])
        self._bot_grid_row = 0
        self._buttons = []

    def _goto_tournament_setup(self) -> None:
        self.screen_name = "tournament_setup"
        self.tournament_selection = list(self.bots)
        self._bot_grid_row = 0
        self._buttons = []

    def _quit(self) -> None:
        self.running = False

    # ------------------------------------------------------------------
    # Выбор команд для матча
    # ------------------------------------------------------------------
    def draw_match_setup(self) -> None:
        self.screen.blit(self._background, (0, 0))
        self._screen_header(
            self.tr("match"),
            self.tr("match_intro"),
        )

        for i, (slot_x, label, side) in enumerate((
            (60, self.tr("team_attack"), config.ATTACK),
            (840, self.tr("team_defense"), config.DEFENSE),
        )):
            box = pygame.Rect(slot_x, 122, 700, 96)
            pygame.draw.rect(self.screen, (24, 27, 35), box, border_radius=10)
            pygame.draw.rect(self.screen, SIDE_COLORS[side], box, 2, border_radius=10)
            draw_text(self.screen, self.renderer.fonts.small_bold, label,
                      (box.x + 18, box.y + 12), SIDE_COLORS[side])
            if i < len(self.match_selection):
                spec = self.match_selection[i]
                draw_text(self.screen, self.renderer.fonts.h2, spec.name,
                          (box.x + 18, box.y + 40), TEXT)
                draw_text(self.screen, self.renderer.fonts.tiny,
                          self.tr("replace"),
                          (box.right - 18, box.y + 50), TEXT_FAINT, align="right")
            else:
                draw_text(self.screen, self.renderer.fonts.h2, self.tr("not_selected"),
                          (box.x + 18, box.y + 40), TEXT_FAINT)

        self._draw_bot_grid(self.match_selection, mode="match")

        draw_text(self.screen, self.renderer.fonts.tiny,
                  self.tr("selection_hint"),
                  (60, 226), TEXT_FAINT)

        size_label = self.tr("team_size_switch", count=self.team_size,
                             other=5 if self.team_size == 3 else 3)
        self._button(pygame.Rect(60, 738, 330, 46), size_label,
                     self._toggle_team_size,
                     font=self.renderer.fonts.small_bold, color=(48, 54, 68))
        self._button(pygame.Rect(1010, 738, 250, 46), self.tr("start_match"),
                     self._start_match_from_selection,
                     enabled=len(self.match_selection) == 2,
                     font=self.renderer.fonts.h2, color=(50, 86, 60))
        self._button(pygame.Rect(1280, 738, 260, 46), self.tr("back"),
                     self._back_to_menu, font=self.renderer.fonts.h2,
                     color=(64, 56, 56))
        self._draw_failed_note()
        self._draw_toast()

    # ------------------------------------------------------------------
    # Выбор участников турнира
    # ------------------------------------------------------------------
    def draw_tournament_setup(self) -> None:
        self.screen.blit(self._background, (0, 0))
        selected = len(self.tournament_selection)
        matches = selected * (selected - 1) // 2
        self._screen_header(
            self.tr("tournament"),
            self.tr("tournament_intro", count=matches),
        )

        self._draw_bot_grid(self.tournament_selection, mode="tournament")

        draw_text(self.screen, self.renderer.fonts.tiny,
                  self.tr("points"),
                  (60, 205), TEXT_FAINT)

        self._button(pygame.Rect(60, 738, 300, 46),
                     self.tr("team_size", count=self.team_size),
                     self._toggle_team_size,
                     font=self.renderer.fonts.small_bold, color=(48, 54, 68))
        self._button(pygame.Rect(380, 738, 150, 46), self.tr("all"),
                     lambda: self._select_all_tournament(True),
                     font=self.renderer.fonts.small_bold, color=(46, 58, 52))
        self._button(pygame.Rect(546, 738, 160, 46), self.tr("none"),
                     lambda: self._select_all_tournament(False),
                     font=self.renderer.fonts.small_bold, color=(58, 50, 50))
        self._button(pygame.Rect(1010, 738, 250, 46), self.tr("start_tournament"),
                     self._start_tournament,
                     enabled=selected >= 2,
                     font=self.renderer.fonts.h2, color=(50, 86, 60))
        self._button(pygame.Rect(1280, 738, 260, 46), self.tr("back"),
                     self._back_to_menu, font=self.renderer.fonts.h2,
                     color=(64, 56, 56))
        self._draw_failed_note()
        self._draw_toast()

    # ------------------------------------------------------------------
    def _draw_bot_grid(self, selection: Sequence[TeamSpec], mode: str) -> None:
        card_w = 700
        card_h = 48
        gap_x = 80
        gap_y = 9
        start_x = 60
        start_y = 250
        self._bot_grid_row = min(self._bot_grid_row, self._max_bot_grid_row())
        first = self._bot_grid_row * BOT_GRID_COLUMNS
        limit = BOT_GRID_COLUMNS * BOT_GRID_ROWS
        visible = self.bots[first:first + limit]
        for i, spec in enumerate(visible):
            col = i % BOT_GRID_COLUMNS
            row = i // BOT_GRID_COLUMNS
            rect = pygame.Rect(start_x + col * (card_w + gap_x),
                               start_y + row * (card_h + gap_y), card_w, card_h)
            if mode == "match":
                if spec in selection:
                    index = selection.index(spec)
                    side = config.ATTACK if index == 0 else config.DEFENSE
                    marker = "T" if index == 0 else "CT"
                else:
                    side, marker = None, ""
                self._card(rect, spec, marker=marker, side=side)
                self._buttons.append((rect, lambda s=spec: self._toggle_match_pick(s)))
            else:
                checked = spec in selection
                self._checkbox_row(rect, spec, checked)
                self._buttons.append(
                    (rect, lambda s=spec: self._toggle_tournament_pick(s)))
        if self._max_bot_grid_row():
            draw_text(self.screen, self.renderer.fonts.tiny,
                      self.tr("bot_grid_range", start=first + 1,
                              end=first + len(visible), total=len(self.bots)),
                      (start_x, 658), TEXT_FAINT)
            self._button(pygame.Rect(1100, 650, 200, 36), self.tr("bot_grid_previous"),
                         lambda: self._scroll_bot_grid(-BOT_GRID_ROWS),
                         enabled=self._bot_grid_row > 0,
                         font=self.renderer.fonts.small_bold)
            self._button(pygame.Rect(1310, 650, 230, 36), self.tr("bot_grid_next"),
                         lambda: self._scroll_bot_grid(BOT_GRID_ROWS),
                         enabled=self._bot_grid_row < self._max_bot_grid_row(),
                         font=self.renderer.fonts.small_bold)

    def _max_bot_grid_row(self) -> int:
        total_rows = (len(self.bots) + BOT_GRID_COLUMNS - 1) // BOT_GRID_COLUMNS
        return max(0, total_rows - BOT_GRID_ROWS)

    def _scroll_bot_grid(self, rows: int) -> None:
        row = max(0, min(self._max_bot_grid_row(), self._bot_grid_row + rows))
        if row != self._bot_grid_row:
            self._bot_grid_row = row
            self._buttons = []

    def _draw_failed_note(self) -> None:
        if not self.failed:
            return
        names = ", ".join(spec.name for spec in self.failed)
        draw_text(self.screen, self.renderer.fonts.tiny,
                  self.tr("failed_note", names=names),
                  (60, 700), BAD)

    def _toggle_match_pick(self, spec: TeamSpec) -> None:
        if spec in self.match_selection:
            self.match_selection.remove(spec)
        else:
            self.match_selection = (self.match_selection + [spec])[-2:]
        self._buttons = []

    def _toggle_tournament_pick(self, spec: TeamSpec) -> None:
        if spec in self.tournament_selection:
            self.tournament_selection.remove(spec)
        else:
            self.tournament_selection.append(spec)
        self._buttons = []

    def _select_all_tournament(self, state: bool) -> None:
        self.tournament_selection = list(self.bots) if state else []
        self._buttons = []

    def _toggle_team_size(self) -> None:
        self.team_size = 5 if self.team_size == 3 else 3
        self._toast(self.tr("team_size", count=self.team_size))
        self._buttons = []

    def _back_to_menu(self) -> None:
        self.screen_name = "menu"
        self._buttons = []

    # ------------------------------------------------------------------
    # Запуск матча и турнира
    # ------------------------------------------------------------------
    def _start_match_from_selection(self) -> None:
        if len(self.match_selection) != 2:
            self._toast(self.tr("select_two"))
            return
        team_a, team_b = self.match_selection
        if team_a.name == team_b.name:
            self._toast(self.tr("distinct_teams"))
            return
        self._start_match(team_a, team_b)

    def _start_match(self, team_a: TeamSpec, team_b: TeamSpec,
                     seed: Optional[int] = None) -> None:
        match_seed = seed if seed is not None else random.randrange(1, 10 ** 9)
        try:
            trace = self._open_match_log(team_a, team_b, match_seed)
        except OSError as exc:
            self._toast(self.tr("save_error", error=exc))
            return
        try:
            match = Match(team_a, team_b, team_size=self.team_size,
                          seed=match_seed, honest_info=self.honest_info, mode=self.mode,
                          site_policy=self.site_policy, team_separation=self.team_separation,
                          trace=trace)
        except Exception:
            if trace is not None:
                trace.close()
            raise
        if self.match is not None:
            self._finalize_match_log(self.match)
            self.match.close()
        self.match = match
        self.tournament = None
        self.screen_name = "match"
        self.speed = 1
        self.paused = False
        self._accumulator = 0.0
        self._buttons = []
        self.renderer.reset_camera()

    def _start_tournament(self) -> None:
        if len(self.tournament_selection) < 2:
            self._toast(self.tr("tournament_min"))
            return
        if self.tournament is not None:
            self.tournament.close()
        if self.match is not None:
            self._finalize_match_log(self.match)
            self.match.close()
            self.match = None
        self.tournament_specs = list(self.tournament_selection)
        self.tournament = Tournament(self.tournament_specs,
                                     team_size=self.team_size,
                                     honest_info=self.honest_info, mode=self.mode,
                                     site_policy=self.site_policy,
                                     team_separation=self.team_separation,
                                     map_pool=self.map_pool,
                                     trace_factory=(
                                         self._open_match_log
                                         if (getattr(self, "match_logging", "off") != "off"
                                             and getattr(self, "log_tournaments", True))
                                         else None
                                     ))
        self.screen_name = "tournament"
        self.speed = 1
        self.paused = False
        self._accumulator = 0.0
        self._buttons = []
        self.renderer.reset_camera()

    def _open_match_log(self, team_a: TeamSpec, team_b: TeamSpec,
                        seed: int) -> Optional[TraceWriter]:
        mode = getattr(self, "match_logging", "off")
        if mode == "off":
            return None
        config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        suffix = 0
        while True:
            path = config.REPORTS_DIR / (
                f"match_{stamp}_{seed}_{mode}_{suffix}.jsonl"
            )
            try:
                stream = path.open("x", encoding="utf-8")
                break
            except FileExistsError:
                suffix += 1
        writer = (DecisionLogWriter(stream, close_stream=True)
                  if mode == "decisions" else TraceWriter(stream, close_stream=True))
        writer.path = path
        self._toast(self.tr("logging_started", path=path.name))
        return writer

    # ------------------------------------------------------------------
    # Продвижение симуляции
    # ------------------------------------------------------------------
    def _speed_label(self) -> str:
        if self.speed == "instant":
            return self.tr("instant")
        return f"{self.speed}×"

    def _finalize_match_log(self, match: Match) -> None:
        if (match.trace is None or not match.finished
                or getattr(match, "_trace_result_written", False)):
            return
        path = getattr(match.trace, "path", None)
        try:
            match.write_trace_result()
        except (OSError, ValueError) as exc:
            self._toast(self.tr("save_error", error=exc))
            return
        if path is not None:
            self._toast(self.tr("logging_saved", path=path.name))

    def _advance_match(self, real_dt: float) -> None:
        match = self.match
        if match is None:
            return
        if match.finished:
            self._finalize_match_log(match)
            return
        if self.paused:
            return
        try:
            if self.speed == "instant":
                deadline = time.perf_counter() + 0.035
                while not match.finished and time.perf_counter() < deadline:
                    match.tick()
            else:
                self._accumulator += max(0.0, real_dt) * float(self.speed)
                ticks = int(self._accumulator / config.TICK_DT)
                if ticks <= 0:
                    return
                ticks = min(ticks, config.MAX_TICKS_PER_FRAME)
                self._accumulator -= ticks * config.TICK_DT
                for _ in range(ticks):
                    if match.finished:
                        break
                    match.tick()
            if match.finished:
                self._finalize_match_log(match)
        except BotTimeout:  # бот не должен ронять интерфейс
            self._toast(self.tr("bot_timeout"))

    def _advance_tournament(self, real_dt: float) -> None:
        tournament = self.tournament
        if tournament is None or self.paused:
            return
        try:
            tournament.update(real_dt, self.speed)
        except BotTimeout:
            self._toast(self.tr("bot_timeout"))
        except OSError as exc:
            self._toast(self.tr("save_error", error=exc))
            self._close_run()
            self.screen_name = "menu"

    # ------------------------------------------------------------------
    # Экран матча и турнира
    # ------------------------------------------------------------------
    def draw_match(self) -> None:
        self.renderer.draw_match(
            self.screen, self.match, speed_label=self._speed_label(),
            paused=self.paused,
        )
        self._draw_toast()

    def draw_tournament(self) -> None:
        tournament = self.tournament
        if tournament is None:
            self._back_to_menu()
            return
        if tournament.finished:
            self.renderer.draw_tournament_final(self.screen, tournament)
            self._draw_toast()
            return
        match = tournament.match
        if match is None:
            self.screen.blit(self._background, (0, 0))
            draw_text(self.screen, self.renderer.fonts.h1,
                      self.tr("preparing"),
                      (SCREEN_W // 2, SCREEN_H // 2 - 20), TEXT, align="center")
            self._draw_toast()
            return
        progress = (min(tournament.index + 1, tournament.total_matches),
                    tournament.total_matches)
        self.renderer.draw_match(
            self.screen, match, speed_label=self._speed_label(),
            paused=self.paused,
            standings=tournament.sorted_standings(),
            progress=progress,
            protocol_path=str(tournament.protocol_path) if tournament.protocol_path else None,
        )
        self._draw_toast()

    # ------------------------------------------------------------------
    # Ввод, окно, масштабирование холста, камера
    # ------------------------------------------------------------------
    def _to_canvas(self, pos: Tuple[int, int]) -> Tuple[int, int]:
        scale = self._present_scale or 1.0
        offset_x, offset_y = self._present_offset
        return (int((pos[0] - offset_x) / scale),
                int((pos[1] - offset_y) / scale))

    def _in_map(self, pos: Tuple[int, int]) -> bool:
        return 0 <= pos[0] < MAP_W and 0 <= pos[1] < MAP_H

    def _toggle_fullscreen(self) -> None:
        self.fullscreen = not self.fullscreen
        if self.fullscreen:
            self.window_size = self.display.get_size()
            info = pygame.display.Info()
            self.display = pygame.display.set_mode(
                (max(SCREEN_W, info.current_w), max(SCREEN_H, info.current_h)),
                pygame.FULLSCREEN)
        else:
            self.display = pygame.display.set_mode(self.window_size,
                                                   pygame.RESIZABLE)

    def _present(self) -> None:
        """Рисует логический холст 1600×800 в окно с сохранением пропорций."""
        win_w, win_h = self.display.get_size()
        scale = min(win_w / SCREEN_W, win_h / SCREEN_H)
        width = max(1, int(SCREEN_W * scale))
        height = max(1, int(SCREEN_H * scale))
        x = (win_w - width) // 2
        y = (win_h - height) // 2
        self._present_scale = scale
        self._present_offset = (x, y)
        if x > 0 or y > 0:
            self.display.fill((0, 0, 0))
        if abs(scale - 1.0) < 1e-3 and (width, height) == (SCREEN_W, SCREEN_H):
            self.display.blit(self.canvas, (x, y))
        else:
            scaled = pygame.transform.smoothscale(self.canvas, (width, height))
            self.display.blit(scaled, (x, y))

    def _zoom(self, factor: float,
              screen_pos: Optional[Tuple[int, int]] = None) -> None:
        if self.screen_name not in ("match", "tournament"):
            return
        self.renderer.zoom_at(factor, screen_pos)

    def _pan_with_keys(self, dt: float) -> None:
        if self.screen_name not in ("match", "tournament"):
            return
        keys = pygame.key.get_pressed()
        dx = (1 if keys[pygame.K_RIGHT] or keys[pygame.K_d] else 0) - \
             (1 if keys[pygame.K_LEFT] or keys[pygame.K_a] else 0)
        dy = (1 if keys[pygame.K_DOWN] or keys[pygame.K_s] else 0) - \
             (1 if keys[pygame.K_UP] or keys[pygame.K_w] else 0)
        if dx == 0 and dy == 0:
            return
        speed = 780.0 / max(0.3, self.renderer.camera_zoom)
        self.renderer.pan(dx * speed * dt, dy * speed * dt)

    def handle_events(self) -> None:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
                return
            if event.type == pygame.VIDEORESIZE and not self.fullscreen:
                self.window_size = (max(800, event.w), max(450, event.h))
                self.display = pygame.display.set_mode(self.window_size,
                                                       pygame.RESIZABLE)
            elif event.type == pygame.KEYDOWN:
                mods = pygame.key.get_mods()
                if event.key in (pygame.K_F11, pygame.K_f) or (
                        event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
                        and mods & pygame.KMOD_ALT):
                    self._toggle_fullscreen()
                    continue
                self._handle_key(event.key)
            elif event.type == pygame.MOUSEWHEEL:
                if self.screen_name in ("match", "tournament"):
                    pos = self._to_canvas(pygame.mouse.get_pos())
                    if self._in_map(pos):
                        factor = 1.12 ** event.y
                        self._zoom(factor, pos)
                elif self.screen_name in ("match_setup", "tournament_setup"):
                    self._scroll_bot_grid(-event.y)
            elif event.type == pygame.MOUSEBUTTONDOWN:
                pos = self._to_canvas(event.pos)
                if event.button == 1:
                    for rect, action in reversed(self._buttons):
                        if rect.collidepoint(pos):
                            action()
                            break
                elif event.button in (2, 3) and self._in_map(pos) \
                        and self.screen_name in ("match", "tournament"):
                    self._panning = True
                    self._pan_last = (float(event.pos[0]), float(event.pos[1]))
            elif event.type == pygame.MOUSEBUTTONUP:
                if event.button in (2, 3):
                    self._panning = False
            elif event.type == pygame.MOUSEMOTION and self._panning:
                scale = self._present_scale or 1.0
                dx = (event.pos[0] - self._pan_last[0]) / scale
                dy = (event.pos[1] - self._pan_last[1]) / scale
                self._pan_last = (float(event.pos[0]), float(event.pos[1]))
                zoom = max(0.3, self.renderer.camera_zoom)
                self.renderer.pan(-dx / zoom, -dy / zoom)

    def _handle_key(self, key: int) -> None:
        name = self.screen_name
        if key == pygame.K_ESCAPE:
            if name in ("match", "tournament"):
                self._close_run()
                self.screen_name = "menu"
            elif name in ("match_setup", "tournament_setup"):
                self.screen_name = "menu"
            elif name == "settings":
                self._back_to_menu()
            else:
                self.running = False
            return

        if name == "menu":
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                if len(self.bots) >= 2:
                    self._goto_match_setup()
            elif key == pygame.K_t:
                if len(self.bots) >= 2:
                    self._goto_tournament_setup()
            elif key == pygame.K_s:
                self._goto_settings()
            return

        if name in ("match_setup", "tournament_setup"):
            if key == pygame.K_PAGEDOWN:
                self._scroll_bot_grid(BOT_GRID_ROWS)
                return
            if key == pygame.K_PAGEUP:
                self._scroll_bot_grid(-BOT_GRID_ROWS)
                return
            if key == pygame.K_HOME:
                self._scroll_bot_grid(-len(self.bots))
                return
            if key == pygame.K_END:
                self._scroll_bot_grid(len(self.bots))
                return

        if name == "match_setup":
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._start_match_from_selection()
            elif key == pygame.K_s:
                self._toggle_team_size()
            elif key == pygame.K_m:
                if len(self.bots) >= 2:
                    self.match_selection = random.sample(self.bots, 2)
            return

        if name == "tournament_setup":
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._start_tournament()
            elif key == pygame.K_s:
                self._toggle_team_size()
            return

        if name in ("match", "tournament"):
            if key == pygame.K_SPACE:
                self.paused = not self.paused
            elif key == pygame.K_1:
                self.speed = 1
            elif key == pygame.K_2:
                self.speed = 2
            elif key == pygame.K_5:
                self.speed = 5
            elif key == pygame.K_0:
                self.speed = "instant"
            elif key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                self._zoom(1.15)
            elif key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                self._zoom(1 / 1.15)
            elif key in (pygame.K_c, pygame.K_HOME):
                self.renderer.reset_camera()
            elif key == pygame.K_r and name == "match" and self.match is not None:
                specs = (self.match.teams[0].spec, self.match.teams[1].spec)
                self._start_match(specs[0], specs[1])
            elif key == pygame.K_p and name == "tournament" and self.tournament is not None:
                try:
                    path = self.tournament.save_protocol()
                    self._toast(self.tr("protocol", path=path.name))
                except OSError as exc:
                    self._toast(self.tr("save_error", error=exc))
            elif key in (pygame.K_RETURN, pygame.K_KP_ENTER) and name == "tournament":
                if self.tournament is not None and self.tournament.finished:
                    self.tournament_selection = list(self.tournament_specs)
                    self._start_tournament()

    def _close_run(self) -> None:
        if self.match is not None:
            self._finalize_match_log(self.match)
            self.match.close()
            self.match = None
        if self.tournament is not None:
            self.tournament.close()
            self.tournament = None
        self.paused = False
        self._accumulator = 0.0

    # ------------------------------------------------------------------
    def update(self, real_dt: float) -> None:
        if self.screen_name == "splash":
            if (self._splash_started is not None and
                    pygame.time.get_ticks() - self._splash_started >= SPLASH_HOLD_MS + SPLASH_FADE_MS):
                self.screen_name = "menu"
        elif self.screen_name == "match":
            self._pan_with_keys(real_dt)
            self._advance_match(real_dt)
        elif self.screen_name == "tournament":
            self._pan_with_keys(real_dt)
            self._advance_tournament(real_dt)

    def draw(self) -> None:
        self._buttons = []
        if self.screen_name == "splash":
            assert self._splash_logo is not None
            if self._splash_started is None:
                self._splash_started = pygame.time.get_ticks()
            elapsed = pygame.time.get_ticks() - self._splash_started
            opacity = max(0, min(255, round(255 * (SPLASH_HOLD_MS + SPLASH_FADE_MS - elapsed)
                                                   / SPLASH_FADE_MS)))
            self.screen.fill((0, 0, 0))
            self._splash_logo.set_alpha(opacity)
            self.screen.blit(self._splash_logo, self._splash_logo.get_rect(
                center=(SCREEN_W // 2, SCREEN_H // 2)))
        elif self.screen_name == "menu":
            self.draw_menu()
        elif self.screen_name == "match_setup":
            self.draw_match_setup()
        elif self.screen_name == "tournament_setup":
            self.draw_tournament_setup()
        elif self.screen_name == "settings":
            self.draw_settings()
        elif self.screen_name == "match":
            self.draw_match()
        elif self.screen_name == "tournament":
            self.draw_tournament()
        else:
            self.screen_name = "menu"
            self.draw_menu()

    def run(self) -> None:
        try:
            while self.running:
                real_dt = min(self.clock.tick(60) / 1000.0, 0.1)
                self.handle_events()
                self.update(real_dt)
                self.draw()
                self._present()
                pygame.display.flip()
        finally:
            self._close_run()
            pygame.quit()


def run_gui(honest_info: bool = True, mode: str = "bomb", site_policy: str = "all",
            team_separation: bool = False,
            map_pool: Optional[Sequence[Scenario]] = None) -> None:
    App(honest_info=honest_info, mode=mode, site_policy=site_policy,
        team_separation=team_separation, map_pool=map_pool).run()
