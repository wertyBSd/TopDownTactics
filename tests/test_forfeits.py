import unittest
import contextlib
import io
from pathlib import Path
from unittest.mock import patch

from engine import config
from engine.benchmark import run_benchmark
from engine.round import LIVE
from engine.loader import TeamSpec
from engine.sandbox import BotRunner, BotTimeout
from engine.tournament import Fixture, Tournament
import main
from main import _match_report
from tests.helpers import IdleBot, make_match, make_spec


class ConstructorFailure(IdleBot):
    def __init__(self):
        raise RuntimeError("constructor failed")


class SetupFailure(IdleBot):
    def setup(self, info):
        raise RuntimeError("setup failed")


class RoundFailure(IdleBot):
    def on_round_start(self, state):
        raise RuntimeError("round failed")


class IntentFailure(IdleBot):
    def buy_intent(self, state):
        raise RuntimeError("intent failed")


class BuyFailure(IdleBot):
    def buy(self, state):
        raise RuntimeError("buy failed")


class UpdateFailure(IdleBot):
    def update(self, state):
        raise RuntimeError("update failed")


class ForfeitTests(unittest.TestCase):
    def match(self, a, b=IdleBot):
        match = make_match(team_a=make_spec("alpha", a), team_b=make_spec("beta", b))
        self.addCleanup(match.close)
        return match

    def test_creation_failures_cause_technical_loss(self):
        for bot in (ConstructorFailure, SetupFailure, IntentFailure, RoundFailure, BuyFailure):
            with self.subTest(bot=bot.__name__):
                match = self.match(bot)
                self.assertTrue(match.finished)
                self.assertEqual(match.winner, 1)
                self.assertFalse(match.is_draw)
                self.assertIn("alpha", match.result().to_dict()["forfeits"])

    def test_both_fail_during_creation(self):
        match = self.match(ConstructorFailure, ConstructorFailure)
        self.assertTrue(match.finished)
        self.assertIsNone(match.winner)
        self.assertFalse(match.is_draw)
        self.assertEqual(set(match.result().to_dict()["forfeits"]), {"alpha", "beta"})

    def test_import_failure_is_a_technical_loss(self):
        broken = TeamSpec("broken", Path("broken.py"), load_error="ImportError: broken")
        match = make_match(team_a=broken)
        self.addCleanup(match.close)
        self.assertTrue(match.finished)
        self.assertEqual(match.winner, 1)
        self.assertIn("ImportError: broken", match.result().to_dict()["forfeits"]["broken"][0])

    def test_late_setup_timeout_becomes_a_technical_loss(self):
        original_call = BotRunner.call

        def late_timeout(runner, method, *args, **kwargs):
            if runner.team == "alpha" and method == "setup":
                runner.timed_out = True
                runner.last_error = "setup timeout"
                raise BotTimeout()
            return original_call(runner, method, *args, **kwargs)

        with patch.object(BotRunner, "call", late_timeout):
            match = self.match(IdleBot)
        self.assertTrue(match.finished)
        self.assertEqual(match.winner, 1)
        self.assertEqual(match.teams[0].players[0].runner.timeouts, 1)

    def test_both_fail_during_same_tick_without_game_actions(self):
        match = self.match(UpdateFailure, UpdateFailure)
        match.round_state.phase = LIVE
        match.round_state.time_left = 50
        with patch.object(config, "BOT_THINK_INTERVAL", 1):
            match.tick()
        self.assertTrue(match.finished)
        self.assertIsNone(match.winner)
        self.assertFalse(match.is_draw)
        self.assertEqual(set(match.result().to_dict()["forfeits"]), {"alpha", "beta"})
        self.assertEqual(match.bomb.defuse_progress, 0)

    def test_timeout_during_call_still_checks_other_team(self):
        match = self.match(IdleBot, UpdateFailure)
        runner = match.teams[0].players[0].runner
        match.round_state.phase = LIVE

        def late_timeout(*args, **kwargs):
            runner.timed_out = True
            runner.last_error = "timeout"
            raise BotTimeout()

        with patch.object(config, "BOT_THINK_INTERVAL", 1), \
             patch.object(runner, "call", side_effect=late_timeout):
            match.tick()
        self.assertEqual(set(match.result().to_dict()["forfeits"]), {"alpha", "beta"})
        self.assertIsNone(match.winner)
        alpha_failure = next(failure for failure in match.bot_failures if failure["team"] == "alpha")
        self.assertEqual((alpha_failure["method"], alpha_failure["message"]), ("update", "timeout"))

    def test_timeout_after_call_is_reported_without_guessing_method(self):
        match = self.match(IdleBot)
        runner = match.teams[0].players[0].runner
        runner.timed_out = True
        runner.last_error = "late timeout"
        self.assertTrue(match._finish_bot_failures())
        self.assertEqual(len(match.bot_failures), 1)
        self.assertIsNone(match.bot_failures[0]["method"])
        self.assertEqual(match.bot_failures[0]["message"], "late timeout")

    def test_single_failure_is_a_loss_even_when_score_was_higher(self):
        match = self.match(UpdateFailure)
        match.teams[0].score = 4
        match.round_state.phase = LIVE
        with patch.object(config, "BOT_THINK_INTERVAL", 1):
            match.tick()
        self.assertEqual(match.winner, 1)
        result = match.result()
        tournament = Tournament([team.spec for team in match.teams], team_size=1)
        self.addCleanup(tournament.close)
        fixture = Fixture(0, 1, match.teams[0].spec, match.teams[1].spec, result)
        tournament._apply_result(fixture)
        self.assertEqual(tournament.standings["alpha"].losses, 1)
        self.assertEqual(tournament.standings["alpha"].points, 0)
        self.assertEqual(tournament.standings["beta"].wins, 1)
        self.assertEqual(tournament.standings["beta"].points, 3)
        self.assertIn("Техническое поражение", _match_report(result))

    def test_double_forfeit_gives_both_teams_zero_points(self):
        match = self.match(ConstructorFailure, ConstructorFailure)
        result = match.result()
        tournament = Tournament([team.spec for team in match.teams], team_size=1)
        self.addCleanup(tournament.close)
        fixture = Fixture(0, 1, match.teams[0].spec, match.teams[1].spec, result)
        tournament._apply_result(fixture)
        for row in tournament.standings.values():
            self.assertEqual((row.losses, row.draws, row.points), (1, 0, 0))
        self.assertIn("Техническое поражение", _match_report(result))
        tournament.fixtures[0].result = result
        self.assertIn("двойное техническое поражение", tournament.protocol_text())
        self.assertIn("constructor failed", tournament.protocol_text())

    def test_engine_exception_is_not_blamed_on_a_bot(self):
        match = self.match(IdleBot)
        match.round_state.phase = LIVE
        with patch.object(match, "_apply_action", side_effect=RuntimeError("engine error")):
            with self.assertRaisesRegex(RuntimeError, "engine error"):
                match.tick()
        self.assertEqual(match.forfeits, {})

    def test_benchmark_counts_constructor_errors_and_forfeits(self):
        report = run_benchmark(make_spec("broken", ConstructorFailure),
                               make_spec("good", IdleBot), 1, 1, 1)
        broken = report["summary"]["broken"]
        self.assertEqual((broken["losses"], broken["forfeits"], broken["errors"]), (2, 2, 2))
        self.assertEqual(report["summary"]["good"]["wins"], 2)
        self.assertEqual(report["elo_matches"], 2)
        self.assertLess(broken["elo"], report["elo_initial"])

    def test_double_forfeit_does_not_change_elo(self):
        report = run_benchmark(make_spec("broken_a", ConstructorFailure),
                               make_spec("broken_b", ConstructorFailure), 1, 1, 1)
        self.assertEqual(report["elo_matches"], 0)
        self.assertTrue(all(match["elo"] is None for match in report["matches"]))
        self.assertEqual(report["summary"]["broken_a"]["elo"], report["elo_initial"])
        self.assertEqual(report["summary"]["broken_b"]["elo"], report["elo_initial"])

    def test_cli_accepts_broken_team_and_rejects_unknown_name(self):
        broken = TeamSpec("broken", Path("broken.py"), load_error="ImportError: broken")
        specs = [broken, make_spec("good")]
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "_save_report", return_value=Path("result.txt")), \
             contextlib.redirect_stdout(io.StringIO()) as output, \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["--match", "broken", "good"]), 0)
            self.assertIn("Техническое поражение broken", output.getvalue())
            self.assertEqual(main.main(["--match", "missing", "good"]), 2)

    def test_idle_bot_is_not_a_technical_failure(self):
        match = self.match(IdleBot)
        match.round_state.phase = LIVE
        with patch.object(config, "BOT_THINK_INTERVAL", 1):
            match.tick()
        self.assertFalse(match.finished)
        self.assertEqual(match.result().to_dict()["forfeits"], {})


if __name__ == "__main__":
    unittest.main()
