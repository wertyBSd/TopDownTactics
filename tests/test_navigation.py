"""Тесты навигации и антизастревания."""

import contextlib
import copy
import io
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from engine import bot_api as api
from engine import config
from engine import physics
from engine import round as round_rules
from engine.entities import FireZone, Player
from engine.loader import TeamSpec
from engine.map import GameMap
from engine.match import Match
from engine.tournament import Tournament
from engine.benchmark import run_benchmark
from tests.helpers import IdleBot, make_spec, put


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

    def test_recorded_corner_route_reaches_site_without_cutting_wall(self):
        state = copy.deepcopy(self.state)
        state["walls"].append({"x": 192, "y": 192, "w": 32, "h": 32})
        state["nav"][6][6] = 0
        start = (288.5762545788415, 214.98999966145615)
        goal = (208.0, 176.0)
        path = api.find_path(state, start, goal)
        self.assertTrue(path)
        self.assertEqual(path[-1], goal)
        for a, b in zip([start] + path, path):
            self.assertTrue(api.walk_clear(state, a, b, api.PATH_CLEARANCE), (a, b))

        actor = Player(pid=0, name="p", team="alpha", team_index=0, index=0,
                       x=start[0], y=start[1])
        navigator = api.Navigator(repath_interval=1.0, arrive=16.0)
        for tick in range(600):
            state["me"]["pos"] = actor.pos
            state["time_total"] = tick * config.TICK_DT
            move = navigator.direction(state, goal)
            physics.move_player(actor, self.match.map, move, config.TICK_DT)
            if api.dist(actor.pos, goal) < 20:
                break
        self.assertLess(api.dist(actor.pos, goal), 20)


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

    def test_teammate_separation_is_bounded_and_ignores_enemies(self):
        first = self._player(200, 400)
        second = Player(pid=1, name="ally", team="alpha", team_index=0, index=1,
                        x=200, y=400)
        enemy = Player(pid=2, name="enemy", team="beta", team_index=1, index=0,
                       x=200, y=400)
        dt = 1 / 60
        moved = physics.separate_teammates([enemy, second, first], self.map, dt)
        self.assertEqual(moved, {0, 1})
        self.assertEqual(enemy.pos, (200, 400))
        for ally in (first, second):
            self.assertLessEqual(math.dist(ally.pos, (200, 400)),
                                 config.TEAM_SEPARATION_SPEED * dt + 1e-8)
        for _ in range(60):
            physics.separate_teammates([first, second, enemy], self.map, dt)
        self.assertGreaterEqual(math.dist(first.pos, second.pos), 2 * config.PLAYER_RADIUS - 1e-6)
        self.assertEqual(physics.separate_teammates([first, second, enemy], self.map, dt), set())

    def test_teammate_separation_respects_walls(self):
        first = self._player(373, 400)
        second = Player(pid=1, name="ally", team="alpha", team_index=0, index=1,
                        x=373, y=400)
        self.assertTrue(self.map.walkable_circle(*first.pos))
        for _ in range(30):
            physics.separate_teammates([first, second], self.map, 1 / 60)
            self.assertTrue(self.map.walkable_circle(*first.pos))
            self.assertTrue(self.map.walkable_circle(*second.pos))

    def test_teammate_separation_does_not_push_into_fire(self):
        first = self._player(200, 400)
        second = Player(pid=1, name="ally", team="alpha", team_index=0, index=1,
                        x=200, y=400)
        fire = FireZone(210, 400, 6, 10, 0, 0, config.ATTACK)
        old_distance = math.dist(second.pos, fire.pos)
        physics.separate_teammates([first, second], self.map, 1 / 60, [fire])
        self.assertGreaterEqual(math.dist(second.pos, fire.pos), old_distance)

    def test_match_separation_is_opt_in_and_interrupts_plant(self):
        class Planter(IdleBot):
            def update(self, state):
                return {"plant": True}

        for enabled in (False, True):
            with self.subTest(enabled=enabled), patch.object(config, "BOT_THINK_INTERVAL", 1):
                match = Match(make_spec("alpha", Planter), make_spec("beta"), team_size=2,
                              seed=5, team_separation=enabled)
                self.addCleanup(match.close)
                first, second = match.teams[0].players
                put(first, *match.map.sites[0].pos)
                put(second, *match.map.sites[0].pos)
                first.has_bomb, second.has_bomb = True, False
                match.bomb.reset(first.pid, first.pos)
                match.round_state.phase = round_rules.LIVE
                match.tick()
                self.assertEqual(match.state_builder.build(first)["rules"]["team_separation"], enabled)
                self.assertEqual(match.result().to_dict()["team_separation"], enabled)
                if enabled:
                    self.assertNotEqual(first.pos, second.pos)
                    self.assertEqual(first.plant_progress, 0)
                else:
                    self.assertEqual(first.pos, second.pos)
                    self.assertGreater(first.plant_progress, 0)

    def test_forced_movement_cancels_defuse_even_without_valid_action(self):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1, seed=5)
        self.addCleanup(match.close)
        defender = match.teams[1].players[0]
        defender.is_defusing = True
        defender.defuse_progress = 2
        match.bomb.state = "planted"
        match.bomb.defuse_progress = 2
        match._apply_action(defender, None, config.TICK_DT, forced_move=True)
        self.assertTrue(defender.moving)
        self.assertFalse(defender.is_defusing)
        self.assertEqual(match.bomb.defuse_progress, 0)

    def test_separation_setting_reaches_launchers_and_reports(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        tournament = Tournament(specs, team_size=1, seed=5, team_separation=True)
        self.addCleanup(tournament.close)
        tournament.step()
        self.assertTrue(tournament.match.team_separation)
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1):
            report = run_benchmark(*specs, team_size=1, seed=5, seed_count=1,
                                   team_separation=True)
        self.assertTrue(report["team_separation"])
        self.assertTrue(all(entry["result"]["team_separation"] for entry in report["matches"]))
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_gui", return_value=0) as gui:
            self.assertEqual(main.main(["--team-separation"]), 0)
        self.assertTrue(gui.call_args.kwargs["team_separation"])


class StuckReportTests(unittest.TestCase):
    def test_records_only_sustained_attempts_and_closes_at_round_end(self):
        match = Match(TeamSpec("alpha", Path("alpha.py"), IdleBot),
                      TeamSpec("beta", Path("beta.py"), IdleBot),
                      team_size=1, seed=5, track_stuck=True)
        self.addCleanup(match.close)
        player = match.players[0]
        with patch("engine.physics.move_player", return_value=0.0):
            for _ in range(35):
                match.time_total += config.TICK_DT
                match._apply_action(player, {"move": (1, 0)}, config.TICK_DT)
            self.assertIn("Эпизодов: 0", match.stuck_tracker.report(match.seed))
            match.time_total += config.TICK_DT
            match._apply_action(player, {"move": (1, 0)}, config.TICK_DT)
            self.assertIn("Эпизодов: 1", match.stuck_tracker.report(match.seed))
            match._apply_action(player, {"move": (0, 0)}, config.TICK_DT)
            self.assertEqual(len(match.stuck_tracker.completed), 1)
            for _ in range(36):
                match.time_total += config.TICK_DT
                match._apply_action(player, {"move": (1, 0)}, config.TICK_DT)
            match._finish_round(config.DEFENSE, "time")
            self.assertEqual(len(match.stuck_tracker.completed), 2)
            self.assertIn("| alpha | alpha-1 |", match.stuck_tracker.report(match.seed))

    def test_cli_writes_new_report_without_overwriting_existing_file(self):
        specs = [TeamSpec("alpha", Path("alpha.py"), IdleBot),
                 TeamSpec("beta", Path("beta.py"), IdleBot)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stuck_report.md"
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "_save_report", return_value=Path("result.txt")), \
                 patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=1), \
                 contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(["--stuck-report", str(path)]), 2)
                self.assertEqual(main.main(["--match", "alpha", "beta",
                                            "--stuck-report", str(path)]), 0)
                original = path.read_text(encoding="utf-8")
                self.assertIn("Эпизодов: 0", original)
                self.assertEqual(main.main(["--match", "alpha", "beta",
                                            "--stuck-report", str(path)]), 2)
                self.assertEqual(path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
