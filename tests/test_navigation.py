"""Тесты навигации и антизастревания."""

import math
import unittest
from pathlib import Path

from engine import bot_api as api
from engine import config
from engine import physics
from engine.entities import Player
from engine.loader import TeamSpec
from engine.map import GameMap
from engine.match import Match
from tests.helpers import IdleBot


class NavigationClearanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.match = Match(
            TeamSpec("alpha", Path("alpha.py"), IdleBot),
            TeamSpec("beta", Path("beta.py"), IdleBot),
            team_size=1,
            seed=5,
        )
        cls.state = cls.match.state_builder.build(cls.match.players[0])

    @classmethod
    def tearDownClass(cls):
        cls.match.close()

    def test_path_segments_keep_agent_clearance(self):
        start = api.my_pos(self.state)
        goal = api.site_pos(self.state, "A")
        path = api.find_path(self.state, start, goal)
        self.assertTrue(path)
        for a, b in zip(path, path[1:]):
            self.assertTrue(api.walk_clear(self.state, a, b, api.PATH_CLEARANCE),
                            (a, b))

    def test_path_rounds_wall_corner_instead_of_cutting_it(self):
        start = (360.0, 370.0)
        goal = (470.0, 400.0)
        self.assertTrue(api.point_walkable(self.state, start, api.PATH_CLEARANCE))
        self.assertTrue(api.point_walkable(self.state, goal, api.PATH_CLEARANCE))
        path = api.find_path(self.state, start, goal)
        self.assertEqual(path[-1], goal)
        for a, b in zip(path, path[1:]):
            self.assertTrue(api.walk_clear(self.state, a, b, api.PATH_CLEARANCE),
                            (a, b))
        # Путь не должен идти напрямую сквозь угол стены (384, 352)-(448, 384).
        self.assertGreater(len(path), 1)


class AntiStuckPhysicsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.map = GameMap()

    def _player(self, x, y):
        p = Player(pid=0, name="p", team="alpha", team_index=0, index=0)
        p.x, p.y = x, y
        return p

    def test_open_movement_is_unchanged(self):
        p = self._player(200.0, 400.0)
        moved = physics.move_player(p, self.map, (1.0, 0.0), 1 / 60)
        self.assertAlmostEqual(p.x, 200.0 + config.BASE_SPEED / 60, places=2)
        self.assertAlmostEqual(p.y, 400.0, places=2)
        self.assertAlmostEqual(moved, config.BASE_SPEED / 60, places=2)

    def test_blocked_bot_slides_along_wall(self):
        # Круг стоит вплотную к нижней грани стены (384, 352)-(448, 384)
        # и хочет идти прямо вверх. Раньше он оставался на месте навсегда.
        p = self._player(400.0, 395.5)
        self.assertTrue(self.map.walkable_circle(p.x, p.y))
        total = 0.0
        for _ in range(30):
            total += physics.move_player(p, self.map, (0.0, -1.0), 1 / 60)
        self.assertGreater(total, 50.0)
        self.assertTrue(self.map.walkable_circle(p.x, p.y))

    def test_corner_escape_keeps_bot_out_of_walls(self):
        p = self._player(373.0, 395.0)
        for _ in range(60):
            physics.move_player(p, self.map, (0.7, -0.7), 1 / 60)
            self.assertTrue(self.map.walkable_circle(p.x, p.y))
        self.assertGreater(math.hypot(p.x - 373.0, p.y - 395.0), 20.0)


if __name__ == "__main__":
    unittest.main()
