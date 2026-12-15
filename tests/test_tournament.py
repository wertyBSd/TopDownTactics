import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine import config
from engine.match import MatchResult
from engine.tournament import Fixture, Standing, Tournament, make_round_robin
from tests.helpers import IdleBot, make_spec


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


if __name__ == "__main__":
    unittest.main()
