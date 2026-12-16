import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pygame

from ui.app import App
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
