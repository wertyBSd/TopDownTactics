import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine import config
from engine.match import MatchResult
from engine.map import GameMap
from engine.scenarios import benchmark_scenarios
from engine.sandbox import BotRunner, BotTimeout
from engine.tournament import Fixture, Standing, Tournament, make_round_robin
from tests.helpers import IdleBot, make_spec
import main


def pair_key(a, b):
    return tuple(sorted((a.name, b.name)))


class ScheduleTests(unittest.TestCase):
    def test_two_teams(self):
        teams = [make_spec("a"), make_spec("b")]
        fixtures = make_round_robin(teams)
        self.assertEqual(len(fixtures), 1)
        self.assertEqual(pair_key(fixtures[0].team_a, fixtures[0].team_b), ("a", "b"))

    def test_three_teams(self):
        teams = [make_spec(name) for name in "abc"]
        fixtures = make_round_robin(teams)
        self.assertEqual(len(fixtures), 3)
        self.assertEqual(len({pair_key(f.team_a, f.team_b) for f in fixtures}), 3)
        self.assertEqual({f.round_index for f in fixtures}, {1, 2, 3})
        for team in teams:
            games = sum(1 for f in fixtures if team in (f.team_a, f.team_b))
            self.assertEqual(games, 2)

    def test_even_teams_play_once_per_round(self):
        teams = [make_spec(name) for name in "abcd"]
        fixtures = make_round_robin(teams)
        self.assertEqual(len(fixtures), 6)
        self.assertEqual(len({pair_key(f.team_a, f.team_b) for f in fixtures}), 6)
        for round_index in (1, 2, 3):
            in_round = [f for f in fixtures if f.round_index == round_index]
            self.assertEqual(len(in_round), 2)
            names = [t.name for f in in_round for t in (f.team_a, f.team_b)]
            self.assertEqual(sorted(names), ["a", "b", "c", "d"])

    def test_five_teams_with_bye(self):
        teams = [make_spec(name) for name in "abcde"]
        fixtures = make_round_robin(teams)
        self.assertEqual(len(fixtures), 10)
        self.assertEqual(len({pair_key(f.team_a, f.team_b) for f in fixtures}), 10)
        self.assertEqual(len({f.round_index for f in fixtures}), 5)
        for team in teams:
            games = sum(1 for f in fixtures if team in (f.team_a, f.team_b))
            self.assertEqual(games, 4)
        for round_index in range(1, 6):
            in_round = [f for f in fixtures if f.round_index == round_index]
            self.assertEqual(len(in_round), 2)

    def test_six_teams(self):
        teams = [make_spec(name) for name in "abcdef"]
        fixtures = make_round_robin(teams)
        self.assertEqual(len(fixtures), 15)
        self.assertEqual(len({pair_key(f.team_a, f.team_b) for f in fixtures}), 15)
        self.assertEqual(len({f.round_index for f in fixtures}), 5)

    def test_too_few_teams(self):
        self.assertEqual(make_round_robin([]), [])
        self.assertEqual(make_round_robin([make_spec("solo")]), [])

    def test_fixture_indices_are_sequential(self):
        fixtures = make_round_robin([make_spec(name) for name in "abcde"])
        self.assertEqual([f.index for f in fixtures], list(range(10)))


def result(a: str, b: str, score_a: int, score_b: int, seed: int = 1) -> MatchResult:
    draw = score_a == score_b
    winner = None if draw else (0 if score_a > score_b else 1)
    return MatchResult(team_names=(a, b), score=(score_a, score_b),
                       winner=winner, draw=draw, rounds=score_a + score_b,
                       seed=seed)


class StandingsTests(unittest.TestCase):
    def setUp(self):
        self.teams = [make_spec(name) for name in "abc"]
        self.tournament = Tournament(self.teams, team_size=1, seed=1)

    def tearDown(self):
        self.tournament.close()

    def test_result_counters(self):
        fixture = Fixture(0, 1, self.teams[0], self.teams[1],
                          result=result("a", "b", 13, 7))
        self.tournament._apply_result(fixture)

        a = self.tournament.standings["a"]
        b = self.tournament.standings["b"]
        self.assertEqual((a.played, a.wins, a.draws, a.losses), (1, 1, 0, 0))
        self.assertEqual((a.rounds_won, a.rounds_lost, a.round_diff, a.points),
                         (13, 7, 6, 3))
        self.assertEqual((b.played, b.wins, b.draws, b.losses), (1, 0, 0, 1))
        self.assertEqual((b.rounds_won, b.rounds_lost, b.round_diff, b.points),
                         (7, 13, -6, 0))

    def test_draw_gives_one_point_each(self):
        fixture = Fixture(0, 1, self.teams[0], self.teams[1],
                          result=result("a", "b", 10, 10))
        self.tournament._apply_result(fixture)
        a = self.tournament.standings["a"]
        b = self.tournament.standings["b"]
        self.assertEqual((a.points, a.draws, a.wins, a.losses), (1, 1, 0, 0))
        self.assertEqual((b.points, b.draws, b.wins, b.losses), (1, 1, 0, 0))
        self.assertEqual(a.round_diff, 0)

    def test_sorting_by_points_then_diff_then_rounds_then_name(self):
        rows = {
            "delta": Standing("delta", points=9, rounds_won=20, rounds_lost=10),
            "beta": Standing("beta", points=6, rounds_won=21, rounds_lost=17),
            "alpha": Standing("alpha", points=6, rounds_won=20, rounds_lost=16),
            "gamma": Standing("gamma", points=6, rounds_won=18, rounds_lost=18),
            "zulu": Standing("zulu", points=3, rounds_won=10, rounds_lost=10),
            "Alpha2": Standing("Alpha2", points=3, rounds_won=10, rounds_lost=10),
        }
        self.tournament.standings = rows
        order = [row.name for row in self.tournament.sorted_standings()]
        self.assertEqual(order, ["delta", "beta", "alpha", "gamma", "Alpha2", "zulu"])
        self.assertEqual(self.tournament.winner().name, "delta")

    def test_standing_dict(self):
        row = Standing("x", played=2, wins=1, draws=1, losses=0,
                       rounds_won=20, rounds_lost=18, points=4)
        data = row.to_dict()
        self.assertEqual(data["round_diff"], 2)
        self.assertEqual(data["points"], 4)
        self.assertEqual(data["name"], "x")
        self.assertIn("x", row.as_row())

    def test_protocol_lists_results_and_champion(self):
        fixture = self.tournament.fixtures[0]
        fixture.result = result(fixture.team_a.name, fixture.team_b.name, 13, 7)
        self.tournament._apply_result(fixture)
        self.tournament.finished = True
        text = self.tournament.protocol_text()
        self.assertIn("РЕЗУЛЬТАТЫ МАТЧЕЙ", text)
        self.assertIn(f"{fixture.team_a.name} 13:7 {fixture.team_b.name}", text)
        self.assertIn("ИТОГОВАЯ ТАБЛИЦА", text)
        self.assertIn(f"ПОБЕДИТЕЛЬ ТУРНИРА: {fixture.team_a.name}", text)
        self.assertIn("победа — 3 очка", text)

    def test_protocol_without_champion_when_unfinished(self):
        text = self.tournament.protocol_text()
        self.assertNotIn("ПОБЕДИТЕЛЬ ТУРНИРА", text)
        self.assertIn("не сыгран", text)


class TournamentRunTests(unittest.TestCase):
    def test_requires_two_teams(self):
        with self.assertRaises(ValueError):
            Tournament([make_spec("solo")])

    def test_instant_tournament_completes_and_saves_protocol(self):
        teams = [make_spec(name, IdleBot) for name in "abc"]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(config, "ROUND_TIME", 0.2), \
                mock.patch.object(config, "BUY_TIME", 0.02), \
                mock.patch.object(config, "ROUND_END_TIME", 0.02), \
                mock.patch.object(config, "WINS_TO_WIN", 1), \
                mock.patch.object(config, "MATCH_MAX_ROUNDS", 2), \
                mock.patch.object(config, "REPORTS_DIR", Path(tmp)):
            tournament = Tournament(teams, team_size=1, seed=5)
            tournament.run_instant()
            self.assertTrue(tournament.finished)
            self.assertEqual(tournament.played_matches, 3)
            self.assertEqual(tournament.total_matches, 3)
            self.assertIsNone(tournament.match)
            for team in teams:
                row = tournament.standings[team.name]
                self.assertEqual(row.played, 2)
                self.assertEqual(row.wins + row.draws + row.losses, 2)
            total_points = sum(row.points for row in tournament.standings.values())
            self.assertEqual(total_points, 3 * 3)
            path = tournament.protocol_path
            self.assertIsNotNone(path)
            self.assertTrue(Path(path).exists())
            self.assertIn("ПОБЕДИТЕЛЬ ТУРНИРА", Path(path).read_text(encoding="utf-8"))
            tournament.close()

    def test_finish_is_idempotent(self):
        teams = [make_spec(name, IdleBot) for name in "ab"]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(config, "ROUND_TIME", 0.2), \
                mock.patch.object(config, "BUY_TIME", 0.02), \
                mock.patch.object(config, "ROUND_END_TIME", 0.02), \
                mock.patch.object(config, "WINS_TO_WIN", 1), \
                mock.patch.object(config, "MATCH_MAX_ROUNDS", 2), \
                mock.patch.object(config, "REPORTS_DIR", Path(tmp)):
            tournament = Tournament(teams, team_size=1, seed=3)
            tournament.run_instant()
            self.assertTrue(tournament.finished)
            played = tournament.played_matches
            tournament._finish_tournament()
            self.assertEqual(tournament.played_matches, played)
            tournament.close()


class TournamentMapVetoTests(unittest.TestCase):
    def setUp(self):
        scenarios = {item.name: item for item in benchmark_scenarios()}
        self.maps = [scenarios[name] for name in ("duel", "execute", "fake")]

    def test_captains_alternate_and_selected_map_is_played(self):
        calls = []
        setups = []

        class Captain(IdleBot):
            def setup(self, info):
                super().setup(info)
                self.team_size = info["team_size"]
                setups.append((info["team"], info["index"]))

            def map_veto(self, context):
                calls.append((self.info["team"], self.team_size, context))
                return context["available"][0]["name"]

        tournament = Tournament([make_spec("alpha", Captain), make_spec("beta", Captain)],
                                team_size=3, seed=7, map_pool=self.maps)
        self.addCleanup(tournament.close)
        tournament._start_next()
        fixture = tournament.current
        self.assertEqual([(team, size) for team, size, _ in calls], [("alpha", 3), ("beta", 3)])
        self.assertEqual(setups.count(("alpha", 0)), 2)
        self.assertEqual(setups.count(("beta", 0)), 2)
        self.assertEqual(len(setups), 8)
        self.assertEqual([context["side"] for _, _, context in calls], ["attack", "defense"])
        self.assertEqual([entry["map"] for entry in fixture.veto_history], ["duel", "execute"])
        self.assertEqual(calls[1][2]["bans"][0]["team"], "alpha")
        self.assertEqual(fixture.map_name, "fake")
        self.assertEqual(fixture.map_sha256, self.maps[2].digest)
        self.assertEqual(tournament.match.map.attack_spawns,
                         list(self.maps[2].attack_spawns))
        tournament.match._finish_round(config.ATTACK, "elimination")
        tournament._record_finish()
        text = tournament.protocol_text()
        self.assertIn("alpha исключает duel (бот)", text)
        self.assertIn("Карта: fake", text)
        self.assertIn(self.maps[2].digest, text)

    def test_legacy_bots_use_reproducible_seeded_veto(self):
        runs = []
        for _ in range(2):
            tournament = Tournament([make_spec("alpha"), make_spec("beta")],
                                    team_size=3, seed=42, map_pool=self.maps)
            try:
                tournament._start_next()
                runs.append((tournament.current.map_name, tournament.current.veto_history))
            finally:
                tournament.close()
        self.assertEqual(runs[0], runs[1])
        self.assertTrue(all(entry["source"] == "seeded" for entry in runs[0][1]))

    def test_invalid_veto_is_recorded_as_technical_loss(self):
        class BadCaptain(IdleBot):
            def map_veto(self, context):
                return "missing"

        tournament = Tournament([make_spec("alpha", BadCaptain), make_spec("beta")],
                                team_size=3, seed=5, map_pool=self.maps)
        self.addCleanup(tournament.close)
        tournament._start_next()
        self.assertIsNone(tournament.match)
        self.assertTrue(tournament.match_finished)
        self.assertEqual(tournament.current.result.winner, 1)
        self.assertIn("недопустимая карта", tournament.current.result.forfeits["alpha"][0])
        self.assertEqual(tournament.standings["beta"].points, 3)
        self.assertIn("Техническое поражение alpha", tournament.protocol_text())

    def test_non_callable_veto_is_not_treated_as_legacy(self):
        class BadCaptain(IdleBot):
            map_veto = None

        tournament = Tournament([make_spec("alpha", BadCaptain), make_spec("beta")],
                                team_size=3, seed=5, map_pool=self.maps)
        self.addCleanup(tournament.close)
        tournament._start_next()
        self.assertIn("должен быть методом", tournament.current.result.forfeits["alpha"][0])

    def test_setup_failure_during_veto_is_a_technical_loss(self):
        class BadCaptain(IdleBot):
            def setup(self, info):
                raise ValueError("setup failed")

            def map_veto(self, context):
                return context["available"][0]["name"]

        tournament = Tournament([make_spec("alpha", BadCaptain), make_spec("beta")],
                                team_size=3, seed=5, map_pool=self.maps)
        self.addCleanup(tournament.close)
        tournament._start_next()
        self.assertIn("setup failed", tournament.current.result.forfeits["alpha"][0])

    def test_empty_and_duplicate_map_pools_are_rejected(self):
        teams = [make_spec("alpha"), make_spec("beta")]
        for maps in ([], [self.maps[0], self.maps[0]]):
            with self.subTest(maps=maps), self.assertRaises(ValueError):
                Tournament(teams, map_pool=maps)

    def test_timeout_during_veto_is_a_technical_loss(self):
        class Captain(IdleBot):
            def map_veto(self, context):
                return context["available"][0]["name"]

        original = BotRunner.call

        def late_timeout(runner, method, *args, **kwargs):
            if method == "map_veto":
                runner.timed_out = True
                runner.last_error = "veto timeout"
                raise BotTimeout()
            return original(runner, method, *args, **kwargs)

        tournament = Tournament([make_spec("alpha", Captain), make_spec("beta")],
                                team_size=3, seed=5, map_pool=self.maps)
        self.addCleanup(tournament.close)
        with mock.patch.object(BotRunner, "call", late_timeout):
            tournament._start_next()
        self.assertEqual(tournament.current.result.winner, 1)
        self.assertIn("veto timeout", tournament.current.result.forfeits["alpha"][0])

    def test_veto_failure_does_not_stall_tournament(self):
        class BadCaptain(IdleBot):
            def map_veto(self, context):
                raise ValueError("veto failed")

        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(config, "REPORTS_DIR", Path(directory)):
            tournament = Tournament([make_spec("alpha", BadCaptain), make_spec("beta")],
                                    team_size=3, seed=5, map_pool=self.maps)
            try:
                tournament.run_instant()
                self.assertTrue(tournament.finished)
                self.assertEqual(tournament.played_matches, 1)
                self.assertIn("veto failed", tournament.protocol_path.read_text(encoding="utf-8"))
            finally:
                tournament.close()

    def test_cli_loads_map_pool_for_tournament_and_gui(self):
        game_map = GameMap()
        common = {
            "tiles": game_map.tiles,
            "attack_spawns": [list(pos) for pos in game_map.attack_spawns],
            "defense_spawns": [list(pos) for pos in game_map.defense_spawns],
            "sites": [{"name": site.name, "pos": list(site.pos), "radius": site.radius}
                      for site in game_map.sites],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "maps.json"
            path.write_text(json.dumps({"format_version": 1, "scenarios": [
                {**common, "name": "one"}, {**common, "name": "two"},
            ]}), encoding="utf-8")
            specs = [make_spec("alpha"), make_spec("beta")]
            with mock.patch.object(main, "discover_bots", return_value=specs), \
                 mock.patch.object(config, "REPORTS_DIR", Path(directory)), \
                 mock.patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.02,
                                     ROUND_END_TIME=0.01, WINS_TO_WIN=1), \
                 contextlib.redirect_stdout(io.StringIO()) as output, \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(["--tournament", "--tournament-maps", str(path),
                                            "--seed", "5"]), 0)
                self.assertIn("исключает", output.getvalue())
                with mock.patch.object(main, "run_gui", return_value=0) as gui:
                    self.assertEqual(main.main(["--tournament-maps", str(path)]), 0)
                self.assertEqual([item.name for item in gui.call_args.kwargs["map_pool"]], ["one", "two"])
                self.assertEqual(main.main(["--match", "alpha", "beta",
                                            "--tournament-maps", str(path)]), 2)


if __name__ == "__main__":
    unittest.main()
