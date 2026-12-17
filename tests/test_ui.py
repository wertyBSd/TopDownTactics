import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pygame

from ui.app import App, SPLASH_FADE_MS, SPLASH_HOLD_MS
from ui.renderer import MAP_H, MAP_W, SCREEN_H, SCREEN_W, Renderer, ray_end
from engine.loader import TeamSpec
from engine.map import Cover, GameMap, Ladder
from engine.match import Match
from tests.helpers import make_match, make_spec


class MapInputTests(unittest.TestCase):
    def setUp(self):
        self.app = App.__new__(App)
        self.app.team_separation = False
        self.app.map_pool = None
        self.app._present_scale = 1.0
        self.app._present_offset = (0, 0)

    def test_startup_maximizes_resizable_window_without_fullscreen(self):
        with patch("pygame.init"), patch("pygame.display.set_caption"), \
             patch("pygame.display.set_mode") as set_mode, \
             patch("ui.app.Window") as window, patch("pygame.time.Clock"), \
             patch("ui.app.Renderer"), patch.object(App, "reload_bots"), \
             patch.object(App, "_build_background"), \
             patch.object(App, "_load_menu_background", return_value=None), \
             patch.object(App, "_load_splash_logo", return_value=None):
            app = App()
        set_mode.assert_called_once_with((SCREEN_W, SCREEN_H), pygame.RESIZABLE)
        window.from_display_module.return_value.maximize.assert_called_once_with()
        self.assertFalse(app.fullscreen)

    def test_splash_holds_fades_and_opens_menu(self):
        app = self.app
        app.screen_name = "splash"
        app.screen = pygame.Surface((SCREEN_W, SCREEN_H))
        app._splash_logo = pygame.Surface((10, 10))
        app._splash_logo.fill((255, 255, 255))
        app._splash_started = None
        with patch("pygame.time.get_ticks", return_value=100):
            app.draw()
        center = (SCREEN_W // 2, SCREEN_H // 2)
        self.assertEqual(app.screen.get_at(center)[:3], (255, 255, 255))
        with patch("pygame.time.get_ticks", return_value=100 + SPLASH_HOLD_MS + SPLASH_FADE_MS // 2):
            app.update(0)
            app.draw()
        self.assertEqual(app.screen_name, "splash")
        self.assertTrue(120 <= app.screen.get_at(center).r <= 135)
        with patch("pygame.time.get_ticks", return_value=100 + SPLASH_HOLD_MS + SPLASH_FADE_MS):
            app.update(0)
        self.assertEqual(app.screen_name, "menu")

    def test_missing_splash_logo_warns_and_is_skipped(self):
        with patch("pygame.image.load", side_effect=FileNotFoundError("missing")):
            with self.assertWarnsRegex(RuntimeWarning, "Не удалось загрузить логотип"):
                self.assertIsNone(self.app._load_splash_logo())

    def test_menu_background_is_center_cropped_without_distortion(self):
        image = pygame.Surface((4, 6))
        image.fill((0, 255, 0))
        pygame.draw.rect(image, (255, 0, 0), (0, 0, 4, 1))
        pygame.draw.rect(image, (0, 0, 255), (0, 5, 4, 1))
        loaded = Mock()
        loaded.convert.return_value = image
        with patch("pygame.image.load", return_value=loaded):
            background = self.app._load_menu_background()
        self.assertEqual(background.get_size(), (SCREEN_W, SCREEN_H))
        self.assertEqual(background.get_at((SCREEN_W // 2, 0))[:3], (0, 255, 0))
        self.assertEqual(background.get_at((SCREEN_W // 2, SCREEN_H - 1))[:3], (0, 255, 0))

    def test_missing_menu_background_warns(self):
        with patch("pygame.image.load", side_effect=FileNotFoundError("missing")):
            with self.assertWarnsRegex(RuntimeWarning, "Не удалось загрузить фон меню"):
                self.assertIsNone(self.app._load_menu_background())

    def test_map_boundaries(self):
        for pos, expected in (
            ((0, 0), True),
            ((MAP_W - 1, MAP_H - 1), True),
            ((-1, 0), False),
            ((0, -1), False),
            ((MAP_W, 0), False),
            ((0, MAP_H), False),
        ):
            with self.subTest(pos=pos):
                self.assertEqual(self.app._in_map(pos), expected)

    def test_mouse_wheel_zooms_only_over_map(self):
        event = pygame.event.Event(pygame.MOUSEWHEEL, y=1)
        for screen_name in ("match", "tournament"):
            self.app.screen_name = screen_name
            for pos, should_zoom in (((10, 10), True), ((10, MAP_H), False)):
                with self.subTest(screen=screen_name, pos=pos):
                    with patch("pygame.event.get", return_value=[event]), \
                         patch("pygame.mouse.get_pos", return_value=pos), \
                         patch.object(self.app, "_zoom") as zoom:
                        self.app.handle_events()
                        if should_zoom:
                            zoom.assert_called_once_with(1.12, pos)
                        else:
                            zoom.assert_not_called()

    def test_setup_wheel_and_page_keys_reach_and_select_hidden_teams(self):
        app = self.app
        app.bots = [make_spec(f"bot_{i:02}") for i in range(39)]
        app.tournament_selection = [app.bots[0]]
        app.match_selection = [app.bots[0]]
        app._buttons = []
        app._bot_grid_row = 0
        app.renderer = Mock()
        app.screen = pygame.Surface((SCREEN_W, SCREEN_H))
        app.language = "en"
        app.screen_name = "tournament_setup"

        with patch("pygame.event.get", return_value=[
                pygame.event.Event(pygame.MOUSEWHEEL, y=-1)]):
            app.handle_events()
        self.assertEqual(app._bot_grid_row, 1)
        app._handle_key(pygame.K_END)
        with patch.object(app, "_checkbox_row") as draw_row, \
                patch.object(app, "_button"), patch("ui.app.draw_text"):
            app._draw_bot_grid(app.tournament_selection, mode="tournament")
        drawn = [call.args[1] for call in draw_row.call_args_list]
        self.assertIn(app.bots[-1], drawn)
        app._buttons[drawn.index(app.bots[-1])][1]()
        self.assertIn(app.bots[0], app.tournament_selection)
        self.assertIn(app.bots[-1], app.tournament_selection)

        app._handle_key(pygame.K_HOME)
        self.assertEqual(app._bot_grid_row, 0)
        app._handle_key(pygame.K_PAGEDOWN)
        self.assertGreater(app._bot_grid_row, 0)
        app._handle_key(pygame.K_PAGEUP)
        self.assertEqual(app._bot_grid_row, 0)
        app.screen_name = "match_setup"
        app._handle_key(pygame.K_END)
        self.assertGreater(app._bot_grid_row, 0)
        with patch.object(app, "_card") as draw_card, \
                patch.object(app, "_button"), patch("ui.app.draw_text"):
            app._draw_bot_grid(app.match_selection, mode="match")
        self.assertIn(app.bots[-1], [call.args[1] for call in draw_card.call_args_list])

    def test_setup_scroll_clamps_to_available_rows(self):
        self.app.bots = [make_spec(f"bot_{i:02}") for i in range(15)]
        self.app._bot_grid_row = 0
        self.app._buttons = []
        self.app.screen_name = "tournament_setup"
        self.app._handle_key(pygame.K_PAGEDOWN)
        self.assertEqual(self.app._bot_grid_row, 1)
        self.app._handle_key(pygame.K_PAGEDOWN)
        self.assertEqual(self.app._bot_grid_row, 1)
        self.app._handle_key(pygame.K_PAGEUP)
        self.assertEqual(self.app._bot_grid_row, 0)

    def test_setup_navigation_buttons_select_last_team_at_scaled_window_size(self):
        pygame.font.init()
        font = pygame.font.Font(None, 20)
        app = self.app
        app.bots = [make_spec(f"bot_{i:02}") for i in range(39)]
        app.tournament_selection = []
        app.screen_name = "tournament_setup"
        app.language = "ru"
        app.screen = pygame.Surface((SCREEN_W, SCREEN_H))
        app.renderer = SimpleNamespace(fonts=SimpleNamespace(
            body_bold=font, small_bold=font, tiny=font))
        app._bot_grid_row = 0
        app._buttons = []
        app._present_scale = 0.5
        app._present_offset = (10, 20)

        def click(canvas_pos):
            pos = (int(canvas_pos[0] * 0.5 + 10), int(canvas_pos[1] * 0.5 + 20))
            event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos)
            with patch("pygame.event.get", return_value=[event]):
                app.handle_events()

        with patch("pygame.mouse.get_pos", return_value=(0, 0)):
            app._draw_bot_grid(app.tournament_selection, mode="tournament")
            click((1425, 668))
            self.assertEqual(app._bot_grid_row, 7)
            app._draw_bot_grid(app.tournament_selection, mode="tournament")
            click((1425, 668))
            self.assertEqual(app._bot_grid_row, 13)
            app._draw_bot_grid(app.tournament_selection, mode="tournament")
            click((410, 616))
            self.assertIn(app.bots[-1], app.tournament_selection)
            app._draw_bot_grid(app.tournament_selection, mode="tournament")
            click((1205, 668))
            self.assertEqual(app._bot_grid_row, 6)
            self.assertIn(app.bots[-1], app.tournament_selection)

    def test_match_and_tournament_receive_information_mode(self):
        self.app.honest_info = False
        self.app.mode = "hostage"
        self.app.site_policy = "all"
        self.app.team_size = 3
        self.app.match = None
        self.app.tournament = None
        self.app.renderer = Mock()
        self.app.tournament_selection = [Mock(), Mock()]
        with patch("ui.app.Match") as match:
            self.app._start_match(Mock(), Mock(), seed=4)
            self.assertFalse(match.call_args.kwargs["honest_info"])
            self.assertEqual(match.call_args.kwargs["mode"], "hostage")
        self.app.match = None
        with patch("ui.app.Tournament") as tournament:
            self.app._start_tournament()
            self.assertFalse(tournament.call_args.kwargs["honest_info"])
            self.assertEqual(tournament.call_args.kwargs["mode"], "hostage")

    def test_failed_bot_can_be_selected(self):
        broken = TeamSpec("broken", Path("broken.py"), load_error="import failed")
        ready = make_spec("ready")
        self.app.match_selection = []
        with patch("ui.app.discover_bots", return_value=[broken, ready]):
            self.app.reload_bots()
        self.assertIn(broken, self.app.failed)
        self.assertIn(broken, self.app.bots)
        self.assertIn(broken, self.app.match_selection)

    def test_closed_and_open_doors_render_without_rebuilding_city(self):
        match = make_match()
        self.addCleanup(match.close)
        door = match.map.doors[0]
        surface = pygame.Surface((MAP_W, MAP_H))
        renderer = Renderer.__new__(Renderer)
        renderer._draw_doors(surface, match)
        self.assertEqual(surface.get_at((int(door.pos[0]), int(door.pos[1])))[:3], (0, 0, 0))
        match.map.set_door_state(door, "closed")
        renderer._draw_doors(surface, match)
        self.assertEqual(surface.get_at((int(door.pos[0]), int(door.pos[1])))[:3], (126, 78, 42))

    def test_windows_and_covers_render_dynamic_states(self):
        match = make_match()
        self.addCleanup(match.close)
        window = next(door for door in match.map.doors if door.kind == "window")
        cover = match.map.covers[0]
        surface = pygame.Surface((MAP_W, MAP_H))
        renderer = Renderer.__new__(Renderer)
        match.map.set_door_state(window, "closed")
        renderer._draw_doors(surface, match)
        self.assertEqual(surface.get_at(tuple(map(int, window.pos)))[:3], (94, 166, 185))
        probe = (int(cover.pos[0] + 4), int(cover.pos[1]))
        self.assertNotEqual(surface.get_at(probe)[:3], (0, 0, 0))
        match.map.destroy_cover(cover)
        surface.fill((0, 0, 0))
        renderer._draw_doors(surface, match)
        self.assertEqual(surface.get_at(probe)[:3], (0, 0, 0))

    def test_vision_ray_does_not_hit_wall_behind_start(self):
        match = make_match()
        self.addCleanup(match.close)
        end = ray_end(match.map, 210, 176, 3.141592653589793, 2)
        self.assertAlmostEqual(end[0], 208)
        self.assertAlmostEqual(end[1], 176)
        end = ray_end(match.map, 176, 210, -3.141592653589793 / 2, 2)
        self.assertAlmostEqual(end[0], 176)
        self.assertAlmostEqual(end[1], 208)

    def test_random_site_render_shows_active_and_inactive_points(self):
        from engine.match import Match
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      seed=5, site_policy="random")
        self.addCleanup(match.close)
        surface = pygame.Surface((MAP_W, MAP_H))
        Renderer.__new__(Renderer)._draw_active_sites(surface, match)
        for site in match.map.sites:
            colors = [surface.get_at((int(site.x) + int(site.radius) - offset,
                                      int(site.y)))[:3] for offset in range(3)]
            expected = (122, 204, 122) if site in match.active_sites else (148, 154, 168)
            self.assertIn(expected, colors)

    def test_elevation_and_ladders_are_drawn(self):
        levels = [[0] * 40 for _ in range(24)]
        levels[3][8] = 1
        game_map = GameMap(levels=levels, ladders=[Ladder("stairs", (7, 3), (8, 3))])
        surface = pygame.Surface((MAP_W, MAP_H))
        Renderer.__new__(Renderer)._draw_elevation(surface, game_map)
        self.assertNotEqual(surface.get_at((275, 120))[:3], (0, 0, 0))
        self.assertEqual(surface.get_at((224, 120))[:3], (0, 0, 0))
        self.assertEqual(surface.get_at((256, 112))[:3], (248, 211, 121))

    def test_overlapping_players_on_different_levels_are_offset(self):
        levels = [[0] * 40 for _ in range(24)]
        levels[3][8] = 1
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      game_map=GameMap(levels=levels))
        self.addCleanup(match.close)
        lower, upper = match.players
        lower.x = upper.x = 272
        lower.y = upper.y = 112
        upper.level = 1
        pygame.font.init()
        font = pygame.font.Font(None, 14)
        renderer = Renderer.__new__(Renderer)
        renderer.fonts = SimpleNamespace(tiny=font, tiny_bold=font)
        surface = pygame.Surface((MAP_W, MAP_H))
        renderer._draw_players(surface, match)
        self.assertNotEqual(surface.get_at((288, 96))[:3], (0, 0, 0))

    def test_match_renders_elevated_map(self):
        levels = [[0] * 40 for _ in range(24)]
        levels[3][8] = 1
        game_map = GameMap(levels=levels, ladders=[Ladder("stairs", (7, 3), (8, 3))])
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1, game_map=game_map)
        self.addCleanup(match.close)
        pygame.font.init()
        renderer = Renderer()
        surface = pygame.Surface((SCREEN_W, SCREEN_H))
        renderer.draw_match(surface, match)
        self.assertIsNotNone(renderer._map_surface)

    def test_rubble_renders_after_support_is_destroyed(self):
        game_map = GameMap(covers=[Cover("support", 21, 2, "support", ((22, 2),))])
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1, game_map=game_map)
        self.addCleanup(match.close)
        game_map.destroy_cover(game_map.covers[0])
        surface = pygame.Surface((MAP_W, MAP_H))
        Renderer.__new__(Renderer)._draw_doors(surface, match)
        self.assertEqual(surface.get_at((714, 84))[:3], (104, 100, 96))


if __name__ == "__main__":
    unittest.main()
