import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from engine.benchmark import run_benchmark, run_ladder
from engine import combat, config
from engine import bot_api
from engine.loader import discover_bots
from engine.map import GameMap
from engine.match import Match
from engine import round as round_rules
from engine.scenarios import benchmark_scenarios, load_scenarios
from tests.helpers import IdleBot, make_spec
import main


class BenchmarkTests(unittest.TestCase):
    @staticmethod
    def scenario_data():
        game_map = GameMap()
        return {
            "name": "custom",
            "tiles": game_map.tiles,
            "attack_spawns": [[x + 1, y] for x, y in game_map.attack_spawns],
            "defense_spawns": [list(point) for point in game_map.defense_spawns],
            "sites": [{"name": site.name, "pos": [site.x, site.y], "radius": site.radius}
                      for site in game_map.sites],
        }

    def load_set(self, directory, entries):
        path = Path(directory) / "scenarios.json"
        path.write_text(json.dumps({"format_version": 1, "scenarios": entries}),
                        encoding="utf-8")
        return load_scenarios(path)

    def test_scenario_validates_discrete_levels_and_ladders(self):
        raw = self.scenario_data()
        raw["levels"] = [[0] * 40 for _ in range(24)]
        raw["levels"][3][8] = 1
        raw["ladders"] = [{"id": "stairs", "lower": [7, 3], "upper": [8, 3]}]
        with tempfile.TemporaryDirectory() as directory:
            scenario = self.load_set(directory, [raw])[0]
            game_map = scenario.create_map(3)
            self.assertEqual(game_map.level_at(240, 112), 0)
            self.assertEqual(game_map.level_at(272, 112), 1)
            self.assertEqual((game_map.ladders[0].lower, game_map.ladders[0].upper),
                             ((7, 3), (8, 3)))
            game_map.levels[3][8] = 0
            self.assertEqual(scenario.create_map(3).levels[3][8], 1)
            for bad_levels, bad_ladders in (
                (None, raw["ladders"]),
                ([[False] * 40 for _ in range(24)], raw["ladders"]),
                (raw["levels"], [{"id": "stairs", "lower": [7, 3], "upper": [9, 3]}]),
                (raw["levels"], [raw["ladders"][0], raw["ladders"][0]]),
                (raw["levels"], [{"id": "stairs", "lower": [7, 3], "upper": [7, 4]}]),
            ):
                with self.subTest(levels=bad_levels, ladders=bad_ladders):
                    with self.assertRaises(ValueError):
                        self.load_set(directory, [{**raw, "levels": bad_levels, "ladders": bad_ladders}])

    def test_scenario_explicit_spawn_levels(self):
        raw = self.scenario_data()
        raw["levels"] = [[0] * 40 for _ in range(24)]
        raw["levels"][3][8] = 1
        raw["attack_spawns"][0] = [272, 112]
        raw["attack_spawn_levels"] = [1] + [0] * (len(raw["attack_spawns"]) - 1)
        with tempfile.TemporaryDirectory() as directory:
            game_map = self.load_set(directory, [raw])[0].create_map(3)
            self.assertEqual(game_map.spawn_levels_for(config.ATTACK)[0], 1)
            self.assertTrue(all(level == 0 for level in game_map.spawn_levels_for(config.DEFENSE)))
            for bad in (None, [], [True] * len(raw["attack_spawns"])):
                with self.subTest(levels=bad), self.assertRaises(ValueError):
                    self.load_set(directory, [{**raw, "attack_spawn_levels": bad}])

    def test_scenario_site_level_must_have_upper_surface(self):
        raw = self.scenario_data()
        raw["levels"] = [[0] * 40 for _ in range(24)]
        raw["levels"][3][8] = 1
        raw["sites"][0] = {"name": "A", "pos": [272, 112], "radius": 40, "level": 1}
        with tempfile.TemporaryDirectory() as directory:
            game_map = self.load_set(directory, [raw])[0].create_map(3)
            self.assertEqual(game_map.site_by_name("A").level, 1)
            raw["sites"][0]["pos"] = [240, 112]
            with self.assertRaises(ValueError):
                self.load_set(directory, [raw])

    def test_scenario_validates_door_level(self):
        raw = self.scenario_data()
        raw["levels"] = [[0] * 40 for _ in range(24)]
        raw["levels"][3][8] = 1
        raw["doors"] = [{"id": "upper", "cell": [8, 3], "level": 1}]
        with tempfile.TemporaryDirectory() as directory:
            game_map = self.load_set(directory, [raw])[0].create_map(3)
            self.assertEqual(game_map.doors[0].level, 1)
            raw["doors"][0]["cell"] = [7, 3]
            with self.assertRaises(ValueError):
                self.load_set(directory, [raw])

    def test_scenario_loads_collapse_support(self):
        raw = self.scenario_data()
        raw["covers"] = [{"id": "support", "cell": [21, 2], "material": "support",
                          "collapse_cells": [[22, 2]]}]
        with tempfile.TemporaryDirectory() as directory:
            game_map = self.load_set(directory, [raw])[0].create_map(3)
            self.assertEqual(game_map.covers[0].collapse_cells, ((22, 2),))
            raw["covers"][0]["collapse_cells"] = [[6, 5]]
            with self.assertRaises(ValueError):
                self.load_set(directory, [raw])

    def test_seed_schedule_sides_and_summary(self):
        created = []

        class FakeMatch:
            def __init__(self, first, second, team_size, seed, honest_info):
                self.first = first
                self.second = second
                self.seed = seed
                self.honest_info = honest_info
                self.closed = False
                runner = SimpleNamespace(total_errors=0, timeouts=0,
                                         decision_calls=2 if seed == 10 else 4,
                                         decision_duration=0.01 if seed == 10 else 0.04)
                self.teams = [
                    SimpleNamespace(index=index, name=team.name,
                                    players=[SimpleNamespace(runner=runner)],
                                    bundle=SimpleNamespace(errors=[], constructor_timeouts=0))
                    for index, team in enumerate((first, second))
                ]
                self.buy_log = [{"team": first.name, "item": " ARMOR ", "ok": True}]
                self.economy_history = []
                self.bot_failures = []
                self.grenades_thrown = [4, 2]
                self.position_heatmaps = [{}, {}]
                self.trade_kills = [0, 0]
                self.trade_deaths = [0, 0]
                self.radio_stats = [{"attempted": 0, "accepted": 0, "types": {}}
                                    for _ in range(2)]
                created.append(self)

            def run_to_end(self):
                result = {"teams": [self.first.name, self.second.name],
                          "score": [11, 5], "winner": self.first.name, "draw": False}
                return SimpleNamespace(to_dict=lambda: result)

            def close(self):
                self.closed = True

        with patch("engine.benchmark.Match", FakeMatch):
            report = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 10, 2, False)
        self.assertEqual([(m.first.name, m.seed) for m in created],
                         [("alpha", 10), ("beta", 10), ("alpha", 11), ("beta", 11)])
        self.assertTrue(all(m.closed and not m.honest_info for m in created))
        self.assertEqual(report["summary"]["alpha"]["wins"], 2)
        self.assertEqual(report["summary"]["alpha"]["win_rate"], 0.5)
        self.assertEqual(report["elo_matches"], 4)
        self.assertEqual(report["matches"][0]["elo"]["before"],
                         {"alpha": 1500.0, "beta": 1500.0})
        self.assertEqual(report["matches"][0]["elo"]["after"],
                         {"alpha": 1516.0, "beta": 1484.0})
        self.assertAlmostEqual(sum(team["elo"] for team in report["summary"].values()), 3000)
        self.assertEqual(report["summary"]["alpha"]["win_rate_ci95"], [0.5, 0.5])
        self.assertEqual(report["clean_seed_pairs"], 2)
        self.assertEqual(report["summary"]["alpha"]["clean_win_rate_ci95"], [0.5, 0.5])
        self.assertEqual(report["summary"]["alpha"]["round_diff_median"], 0)
        self.assertEqual(report["summary"]["alpha"]["spending"], 2 * 650)
        self.assertEqual(report["summary"]["alpha"]["round_wins"], 32)
        self.assertEqual(report["summary"]["alpha"]["spending_per_round_win"], 1300 / 32)
        self.assertEqual(report["summary"]["alpha"]["grenades_thrown"], 12)
        self.assertEqual(report["summary"]["alpha"]["grenades_per_round_win"], 12 / 32)
        self.assertEqual(report["summary"]["alpha"]["decision_calls"], 12)
        self.assertAlmostEqual(report["summary"]["alpha"]["decision_mean_ms"], 100 / 12)
        self.assertEqual(report["matches"][0]["decisions"]["alpha"],
                         {"calls": 2, "duration_ms": 10})
        with patch("engine.benchmark.Match", FakeMatch):
            single = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 10, 1)
        self.assertIsNone(single["summary"]["alpha"]["win_rate_ci95"])

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 1, 0)
        with self.assertRaises(ValueError):
            run_benchmark(make_spec("alpha"), make_spec("alpha"), 3, 1, 1)

    def test_ladder_rates_all_pairs_in_one_shared_rating(self):
        teams = [make_spec(name) for name in ("alpha", "beta", "gamma")]
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.05,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1):
            report = run_ladder(teams, 1, 4, 1)
        self.assertEqual([pair["teams"] for pair in report["pairings"]],
                         [["alpha", "beta"], ["alpha", "gamma"], ["beta", "gamma"]])
        self.assertEqual(report["elo_matches"], 6)
        self.assertAlmostEqual(sum(report["ratings"].values()), 4500)
        first_pair, second_pair = report["pairings"][:2]
        after = first_pair["benchmark"]["matches"][-1]["ladder_elo"]["after"]
        before = second_pair["benchmark"]["matches"][0]["ladder_elo"]["before"]
        self.assertEqual(after, before)
        self.assertTrue(all(not match["result"]["forfeits"]
                            for pair in report["pairings"]
                            for match in pair["benchmark"]["matches"]))
        with self.assertRaises(ValueError):
            run_ladder([teams[0], teams[0]], 1, 1, 1)
        with self.assertRaises(ValueError):
            run_ladder(teams, 1, 1, 0)

    def test_ladder_skips_double_forfeit_in_shared_elo(self):
        class BadBot(IdleBot):
            def __init__(self):
                raise RuntimeError("failed")

        report = run_ladder([make_spec("alpha", BadBot), make_spec("beta", BadBot)], 1, 1, 1)
        self.assertEqual(report["elo_matches"], 0)
        self.assertEqual(report["ratings"], {"alpha": 1500.0, "beta": 1500.0})
        self.assertTrue(all(match["ladder_elo"] is None
                            for match in report["pairings"][0]["benchmark"]["matches"]))

    def test_ladder_runs_each_pair_on_the_selected_scenario(self):
        scenario = benchmark_scenarios()[0]
        teams = [make_spec(name) for name in ("alpha", "beta", "gamma")]
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.05,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1):
            report = run_ladder(teams, 3, 5, 1, scenario=scenario)
        self.assertEqual((report["scenario"], report["scenario_sha256"]),
                         (scenario.name, scenario.digest))
        for pair in report["pairings"]:
            self.assertEqual(pair["benchmark"]["scenario_sha256"], scenario.digest)
            self.assertEqual(pair["benchmark"]["initial_side_sizes"], {"attack": 1, "defense": 1})

    def test_cli_builds_separate_ladders_for_each_scenario(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        scenarios = benchmark_scenarios()[:2]

        def fake_ladder(*args, scenario, **kwargs):
            return {"scenario": scenario.name, "ratings": {"alpha": 1500, "beta": 1500}}

        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "benchmark_scenarios", return_value=scenarios), \
             patch.object(main, "run_ladder", side_effect=fake_ladder) as run, \
             patch.object(main, "_save_benchmark", return_value=Path("bench.json")) as save, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["--bench-ladder", "alpha", "beta", "--bench-suite",
                                        "--bench-seeds", "1"]), 0)
        self.assertEqual(run.call_count, 2)
        self.assertEqual([item["scenario"] for item in save.call_args.args[0]["scenarios"]],
                         [scenario.name for scenario in scenarios])

    def test_cli_passes_ladder_options_and_rejects_duplicate_teams(self):
        specs = [make_spec("alpha"), make_spec("beta"), make_spec("gamma")]
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_ladder", return_value={"ratings": {}}) as run, \
             patch.object(main, "_save_benchmark", return_value=Path("bench.json")), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["--bench-ladder", "alpha", "beta", "gamma",
                                        "--seed", "4", "--bench-seeds", "2",
                                        "--legacy-info", "--team-separation"]), 0)
            self.assertEqual(main.main(["--bench-ladder", "alpha", "alpha"]), 2)
        self.assertEqual([team.name for team in run.call_args.args[0]], ["alpha", "beta", "gamma"])
        self.assertEqual(run.call_args.args[2:4], (4, 2))
        self.assertFalse(run.call_args.kwargs["honest_info"])
        self.assertTrue(run.call_args.kwargs["team_separation"])

    def test_builtin_baselines_run_real_benchmark_without_errors(self):
        specs = {spec.name: spec for spec in discover_bots()}
        self.assertTrue(specs["greedy_bot"].ok)
        self.assertTrue(specs["turtle_bot"].ok)
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1):
            report = run_benchmark(specs["greedy_bot"], specs["turtle_bot"], 1, 4, 1)
        self.assertTrue(all(not entry["result"]["forfeits"] for entry in report["matches"]))
        self.assertEqual(report["summary"]["greedy_bot"]["errors"], 0)
        self.assertEqual(report["summary"]["turtle_bot"]["errors"], 0)

    def test_scripted_baseline_coordinates_and_uses_only_known_bomb_position(self):
        specs = {spec.name: spec for spec in discover_bots()}
        scripted = specs["scripted_strong_bot"]
        self.assertTrue(scripted.ok)
        match = Match(scripted, make_spec("defense", scripted.bot_class), team_size=3, seed=3)
        try:
            attack_bots = [player.runner.bot for player in match.teams[0].players]
            defense_bots = [player.runner.bot for player in match.teams[1].players]
            self.assertEqual(len({bot.site_name for bot in attack_bots}), 1)
            self.assertEqual(len({bot.site_name for bot in defense_bots}), 2)
            defender = match.teams[1].players[0]
            state = match.state_builder.build(defender)
            state["enemies"] = []
            state["bomb"].update({"state": "planted", "pos": state["me"]["pos"],
                                  "knowledge": {"known": False}})
            self.assertNotIn("defuse", defense_bots[0].update(state))
            state["bomb"]["knowledge"]["known"] = True
            self.assertTrue(defense_bots[0].update(state)["defuse"])
            state["enemies"] = [{"pos": (state["me"]["pos"][0] + 20, state["me"]["pos"][1])}]
            action = defense_bots[0].update(state)
            self.assertTrue(action["shoot"])
            self.assertEqual(action["radio"]["type"], "contact")
            self.assertNotIn("radio", defense_bots[0].update(state))
        finally:
            match.close()
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1):
            report = run_benchmark(scripted, make_spec("idle"), 1, 4, 1)
        self.assertTrue(all(not entry["result"]["forfeits"] for entry in report["matches"]))

    def test_clean_statistics_exclude_both_sides_of_failed_seed(self):
        class FakeMatch:
            def __init__(self, first, second, team_size, seed, honest_info):
                self.first, self.second, self.seed = first, second, seed
                self.teams = [
                    SimpleNamespace(index=index, name=team.name, players=[],
                                    bundle=SimpleNamespace(errors=[], constructor_timeouts=0))
                    for index, team in enumerate((first, second))
                ]
                self.buy_log = []
                self.economy_history = []
                self.bot_failures = []
                self.grenades_thrown = [0, 0]
                self.position_heatmaps = [{}, {}]
                self.trade_kills = [0, 0]
                self.trade_deaths = [0, 0]
                self.radio_stats = [{"attempted": 0, "accepted": 0, "types": {}}
                                    for _ in range(2)]

            def run_to_end(self):
                failed = self.seed == 2 and self.first.name == "alpha"
                result = {"teams": [self.first.name, self.second.name],
                          "score": [0, 0], "winner": "beta" if failed else "alpha",
                          "draw": False, "forfeits": {"alpha": ["error"]} if failed else {}}
                return SimpleNamespace(to_dict=lambda: result)

            def close(self):
                pass

        with patch("engine.benchmark.Match", FakeMatch):
            report = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 1, 2)
            failed_only = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 2, 1)
        alpha = report["summary"]["alpha"]
        self.assertEqual(alpha["win_rate"], 0.75)
        self.assertEqual(report["clean_seed_pairs"], 1)
        self.assertEqual(alpha["clean_matches"], 2)
        self.assertEqual(alpha["clean_win_rate"], 1.0)
        self.assertIsNone(alpha["clean_win_rate_ci95"])
        self.assertEqual(failed_only["clean_seed_pairs"], 0)
        self.assertIsNone(failed_only["summary"]["alpha"]["clean_win_rate"])
        self.assertIsNone(failed_only["summary"]["alpha"]["decision_mean_ms"])
        self.assertIsNone(failed_only["summary"]["alpha"]["spending_per_round_win"])
        self.assertIsNone(failed_only["summary"]["alpha"]["grenades_per_round_win"])
        self.assertIsNone(failed_only["summary"]["alpha"]["plant_conversion"])
        self.assertIsNone(failed_only["summary"]["alpha"]["first_contact_mean_seconds"])
        self.assertIsNone(failed_only["summary"]["alpha"]["trade_ratio"])

    def test_benchmark_reports_trade_kills_and_deaths(self):
        def finish(match):
            attacker = match.teams[0].players[0]
            first_defender, second_defender = match.teams[1].players
            combat.apply_damage(match, first_defender, 1000, attacker)
            match.time_total += 1
            combat.apply_damage(match, attacker, 1000, second_defender)
            match._finish_round(config.DEFENSE, "elimination")
            return match.result()

        with patch("engine.match.Match.run_to_end", finish):
            report = run_benchmark(make_spec("alpha"), make_spec("beta"), 2, 1, 1)
        for entry in report["matches"]:
            first, second = entry["result"]["teams"]
            self.assertEqual(entry["trades"][first], {"kills": 0, "deaths": 1})
            self.assertEqual(entry["trades"][second], {"kills": 1, "deaths": 0})
        for team in ("alpha", "beta"):
            self.assertEqual(report["summary"][team]["trade_ratio"], 1.0)

    def test_economy_history_records_purchases_rewards_and_incomplete_rounds(self):
        class ArmorBot(IdleBot):
            def buy(self, state):
                return ["armor"]

        match = Match(make_spec("alpha", ArmorBot), make_spec("beta"), team_size=1, seed=7)
        try:
            history = match.economy_history[0]
            self.assertEqual(history["players"], {"alpha": ["alpha-1"], "beta": ["beta-1"]})
            self.assertEqual(history["before_buy"]["alpha"][0] - history["after_buy"]["alpha"][0], 650)
            self.assertEqual(history["before_buy"]["beta"], history["after_buy"]["beta"])
            self.assertIsNone(history["before_award"])
            self.assertIsNone(history["after_award"])
            match.teams[0].players[0].money += 100
            match._finish_round(config.ATTACK, "elimination")
            self.assertEqual(history["before_award"]["alpha"][0],
                             history["after_buy"]["alpha"][0] + 100)
            self.assertEqual(history["after_award"]["alpha"][0], match.teams[0].players[0].money)
            self.assertGreater(history["after_award"]["beta"][0], history["before_award"]["beta"][0])
        finally:
            match.close()

        with patch("engine.match.Match.run_to_end", lambda current: current.result()):
            report = run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 1, 1)
        self.assertEqual(len(report["matches"][0]["economy_history"]), 1)
        self.assertIsNone(report["matches"][0]["economy_history"][0]["after_award"])

    def test_benchmark_reports_failure_location_and_message(self):
        class BrokenBot(IdleBot):
            def update(self, state):
                raise ValueError("invalid action")

        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2):
            report = run_benchmark(make_spec("broken", BrokenBot), make_spec("idle"), 1, 5, 1)
        for entry in report["matches"]:
            self.assertIn("broken", entry["result"]["forfeits"])
            self.assertEqual(len(entry["bot_failures"]), 1)
            failure = entry["bot_failures"][0]
            self.assertEqual((failure["team"], failure["player"], failure["method"]),
                             ("broken", "broken-1", "update"))
            self.assertEqual(failure["round"], 1)
            self.assertGreater(failure["tick"], 0)
            self.assertIn("ValueError: invalid action", failure["message"])

    def test_benchmark_reports_setup_and_constructor_failures(self):
        class BadSetup(IdleBot):
            def setup(self, info):
                raise RuntimeError("setup failed")

        class BadConstructor(IdleBot):
            def __init__(self):
                raise RuntimeError("constructor failed")

        for bot, method in ((BadSetup, "setup"), (BadConstructor, "constructor")):
            with self.subTest(method=method):
                report = run_benchmark(make_spec("broken", bot), make_spec("idle"), 1, 1, 1)
                failure = report["matches"][0]["bot_failures"][0]
                self.assertEqual(failure["method"], method)
                self.assertIsNone(failure["round"])
                self.assertIn("failed", failure["message"])

    def test_radio_statistics_count_acceptance_without_inferring_usage(self):
        def finish(match):
            sender = match.teams[0].players[0]
            self.assertFalse(match.add_radio(sender, {"type": "invalid"}))
            self.assertTrue(match.add_radio(sender, {"type": "contact", "site": "A"}))
            self.assertFalse(match.add_radio(sender, {"type": "contact", "site": "A"}))
            match._finish_round(config.DEFENSE, "time")
            return match.result()

        with patch("engine.match.Match.run_to_end", finish):
            report = run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 1, 1)
        for team in ("alpha", "beta"):
            result = report["summary"][team]
            self.assertEqual((result["radio_attempted"], result["radio_accepted"],
                              result["radio_rejected"]), (3, 1, 2))
            self.assertEqual(result["radio_types"], {"contact": 1})
            self.assertIsNone(result["information_use_ratio"])
            self.assertIsNone(result["decision_quality"])

    def test_cli_passes_benchmark_arguments(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_headless_benchmark", return_value=0) as run:
            self.assertEqual(main.main(["--bench", "alpha", "beta", "--seed", "4",
                                        "--bench-seeds", "20", "--legacy-info"]), 0)
        self.assertEqual(run.call_args.args[1].bench, ["alpha", "beta"])
        self.assertEqual(run.call_args.args[1].seed, 4)
        self.assertTrue(run.call_args.args[1].legacy_info)

    def test_random_site_policy_flows_through_cli_and_real_benchmark(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_headless_benchmark", return_value=0) as run:
            self.assertEqual(main.main(["--bench", "alpha", "beta",
                                        "--site-policy", "random"]), 0)
        self.assertEqual(run.call_args.args[1].site_policy, "random")
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1):
            report = run_benchmark(*specs, team_size=1, seed=5, seed_count=1,
                                   site_policy="random")
        self.assertEqual(report["site_policy"], "random")
        first, second = [entry["result"] for entry in report["matches"]]
        self.assertEqual(first["round_history"][0]["active_sites"],
                         second["round_history"][0]["active_sites"])
        self.assertEqual(len(first["round_history"][0]["active_sites"]), 1)

    def test_cli_writes_new_reports_without_overwriting(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        report = {"summary": {"alpha": {"wins": 1}}}
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "run_benchmark", return_value=report), \
                 patch.object(main.config, "REPORTS_DIR", Path(directory)), \
                 patch.object(main.time, "strftime", return_value="fixed"), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main.main(["--bench", "alpha", "beta"]), 0)
                self.assertEqual(main.main(["--bench", "alpha", "beta"]), 0)
            paths = sorted(Path(directory).glob("*.json"))
            self.assertEqual(len(paths), 2)
            self.assertEqual(json.loads(paths[0].read_text(encoding="utf-8")), report)

    def test_builtin_scenario_suite_runs_and_records_individual_results(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(config, "REPORTS_DIR", Path(directory)), \
                 patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01, BOMB_TIMER=0.1,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=1), \
                 contextlib.redirect_stdout(io.StringIO()):
                first = benchmark_scenarios()
                second = benchmark_scenarios()
                self.assertEqual([scenario.digest for scenario in first],
                                 [scenario.digest for scenario in second])
                self.assertEqual(main.main(["--bench", "alpha", "beta", "--bench-suite",
                                            "--bench-seeds", "1"]), 0)
            path = next(Path(directory).glob("bench_*.json"))
            report = json.loads(path.read_text(encoding="utf-8"))
            scenarios = report["scenarios"]
            self.assertEqual([item["scenario"] for item in scenarios],
                             ["duel", "eco", "post_plant", "retake", "execute", "fake", "1v2", "3v5"])
            self.assertTrue(all(len(item["matches"]) == 2 for item in scenarios))
            self.assertTrue(all(not match["result"]["forfeits"]
                                for item in scenarios for match in item["matches"]))
            self.assertEqual(scenarios[3]["initial_side_sizes"], {"attack": 2, "defense": 3})
            self.assertTrue(all(match["result"]["round_history"][0]["bomb_planted"]
                                for match in scenarios[3]["matches"]))
            self.assertEqual(scenarios[1]["summary"]["alpha"]["spending"], 0)

    def test_execute_and_fake_scenarios_offer_reachable_active_sites(self):
        scenarios = {scenario.name: scenario for scenario in benchmark_scenarios()}
        execute, fake = scenarios["execute"], scenarios["fake"]
        self.assertEqual((execute.team_sizes, fake.team_sizes), ((3, 3), (3, 3)))
        for scenario in (execute, fake):
            match = Match(make_spec("alpha"), make_spec("beta"), team_size=3,
                          game_map=scenario.create_map(3), team_sizes=scenario.team_sizes)
            try:
                self.assertEqual({site.name for site in match.active_sites}, {"A", "B"})
                for player in match.players:
                    state = match.state_builder.build(player)
                    for site in match.active_sites:
                        path = bot_api.find_path(state, player.pos, site.pos)
                        self.assertTrue(path, (scenario.name, player.name, site.name))
                        self.assertLess(bot_api.dist(path[-1], site.pos), 1)
            finally:
                match.close()
        a, b = [site.pos for site in fake.sites]
        self.assertLess(bot_api.dist(fake.attack_spawns[0], a), bot_api.dist(fake.attack_spawns[0], b))
        self.assertLess(bot_api.dist(fake.attack_spawns[2], b), bot_api.dist(fake.attack_spawns[2], a))

    def test_first_contact_is_measured_from_live_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["team_sizes"] = {"attack": 1, "defense": 1}
            raw["attack_spawns"] = [[1008, 144]]
            raw["defense_spawns"] = [[1040, 144]]
            scenario = self.load_set(directory, [raw])[0]
            with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=1, BOT_THINK_INTERVAL=1):
                report = run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 4, 1,
                                       scenario=scenario)
            for entry in report["matches"]:
                contacts = entry["result"]["round_history"][0]["first_contacts"]
                for value in contacts.values():
                    self.assertAlmostEqual(value, config.TICK_DT)
                first, second = entry["result"]["teams"]
                self.assertEqual(entry["heatmaps"][first][0][:2], [31, 4])
                self.assertEqual(entry["heatmaps"][second][0][:2], [32, 4])
                self.assertGreater(entry["heatmaps"][first][0][2], 0)
            for team in ("alpha", "beta"):
                self.assertEqual(report["summary"][team]["rounds_with_contact"], 2)
                self.assertAlmostEqual(report["summary"][team]["first_contact_mean_seconds"],
                                       config.TICK_DT)
                self.assertEqual(report["summary"][team]["visited_zone_match_total"], 2)
                self.assertAlmostEqual(report["summary"][team]["map_coverage_fraction_mean"],
                                       1 / 960)
                self.assertEqual(report["summary"][team]["position_samples"],
                                 sum(entry["heatmaps"][team][0][2]
                                     for entry in report["matches"]))

    def test_builtin_suite_rejects_incompatible_cli_modes(self):
        with patch.object(main, "discover_bots", return_value=[
                make_spec("alpha"), make_spec("beta")]), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["--bench-suite"]), 2)
            self.assertEqual(main.main(["--bench", "alpha", "beta", "--bench-suite",
                                        "--site-policy", "random"]), 2)
            self.assertEqual(main.main(["--bench", "alpha", "beta", "--bench-suite",
                                        "--mode", "hostage"]), 2)

    def test_match_is_closed_if_simulation_fails(self):
        with patch("engine.benchmark.Match") as match:
            match.return_value.run_to_end.side_effect = RuntimeError("failed")
            with self.assertRaises(RuntimeError):
                run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 1, 1)
            match.return_value.close.assert_called_once_with()

    def test_external_scenario_reaches_real_match_and_uses_fresh_maps(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = self.load_set(directory, [self.scenario_data()])[0]
            maps = []
            positions = []
            initial_tiles = []

            def finish(match):
                maps.append(match.map)
                positions.append([team.players[0].pos for team in match.teams])
                initial_tiles.append(match.map.tiles[1][1])
                match.map.tiles[1][1] = 2
                return SimpleNamespace(to_dict=lambda: {
                    "teams": [team.name for team in match.teams], "score": [0, 0],
                    "winner": None, "draw": True,
                })

            with patch("engine.match.Match.run_to_end", finish):
                report = run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 4, 1,
                                       scenario=scenario)
            self.assertEqual(report["scenario"], "custom")
            self.assertEqual(report["scenario_sha256"], scenario.digest)
            self.assertIsNot(maps[0], maps[1])
            self.assertEqual(positions[0][0], scenario.attack_spawns[0])
            self.assertEqual(positions[1][1], scenario.defense_spawns[0])
            self.assertEqual(initial_tiles, [scenario.tiles[1][1]] * 2)
            self.assertEqual(scenario.tiles[1][1], self.scenario_data()["tiles"][1][1])

    def test_asymmetric_rosters_follow_teams_through_side_swap(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["team_sizes"] = {"attack": 3, "defense": 5}
            scenario = self.load_set(directory, [raw])[0]
            observed = []

            def finish(match):
                initial = [(team.name, team.side, len(team.players)) for team in match.teams]
                for team in match.teams:
                    for player in team.players:
                        self.assertEqual(player.runner.bot.info["team_size"], len(team.players))
                        self.assertEqual(match.state_builder.build(player)["team_size"],
                                         len(team.players))
                match._start_round(config.SIDE_SWAP_AFTER + 1)
                swapped = [(team.name, team.side, len(team.players)) for team in match.teams]
                for team in match.teams:
                    self.assertEqual([p.pos for p in team.players],
                                     match.map.spawns_for(team.side)[:len(team.players)])
                observed.append((initial, swapped))
                return SimpleNamespace(to_dict=lambda: {
                    "teams": [team.name for team in match.teams], "score": [0, 0],
                    "winner": None, "draw": True,
                })

            with patch("engine.match.Match.run_to_end", finish):
                report = run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 4, 1,
                                       scenario=scenario)
            self.assertEqual(report["initial_side_sizes"], {"attack": 3, "defense": 5})
            self.assertEqual(report["elo_matches"], 2)
            self.assertEqual(report["summary"]["alpha"]["elo"], 1500)
            self.assertEqual(observed[0], (
                [("alpha", config.ATTACK, 3), ("beta", config.DEFENSE, 5)],
                [("alpha", config.DEFENSE, 3), ("beta", config.ATTACK, 5)]))
            self.assertEqual(observed[1][0], [
                ("beta", config.ATTACK, 3), ("alpha", config.DEFENSE, 5)])

    def test_asymmetric_scenario_validation_and_real_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            for sizes in ({"attack": 0, "defense": 5}, {"attack": True, "defense": 5},
                          {"attack": 3}, {"attack": 3, "defense": 6}, [3, 5], None):
                raw["team_sizes"] = sizes
                with self.subTest(sizes=sizes), self.assertRaisesRegex(ValueError, "team_sizes"):
                    self.load_set(directory, [raw])
            raw["team_sizes"] = {"attack": 1, "defense": 2}
            raw["attack_spawns"] = raw["attack_spawns"][:1]
            with self.assertRaisesRegex(ValueError, "недостаточно"):
                self.load_set(directory, [raw])
            raw = self.scenario_data()
            raw["team_sizes"] = {"attack": 1, "defense": 2}
            scenario = self.load_set(directory, [raw])[0]
            with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=1):
                report = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 4, 1,
                                       scenario=scenario)
            self.assertEqual(len(report["matches"]), 2)
            self.assertEqual(report["initial_side_sizes"], {"attack": 1, "defense": 2})
            self.assertTrue(all(not match["result"]["forfeits"] for match in report["matches"]))
            with patch.object(main, "discover_bots", return_value=[
                    make_spec("alpha"), make_spec("beta")]), \
                 patch.object(config, "REPORTS_DIR", Path(directory)), \
                 patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=1), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main.main(["--bench", "alpha", "beta", "--bench-seeds", "1",
                                            "--bench-scenarios", str(Path(directory) / "scenarios.json")]), 0)
            output = json.loads(next(Path(directory).glob("bench_*.json")).read_text(encoding="utf-8"))
            self.assertEqual(output["scenarios"][0]["initial_side_sizes"],
                             {"attack": 1, "defense": 2})

    def test_planted_bomb_scenario_runs_and_resets_each_round(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["team_sizes"] = {"attack": 1, "defense": 2}
            raw["planted_bomb"] = {"site": "A", "pos": raw["sites"][0]["pos"],
                                   "timer": 0.05}
            scenario = self.load_set(directory, [raw])[0]
            match = Match(make_spec("alpha"), make_spec("beta"), team_size=1, seed=4,
                          game_map=scenario.create_map(1), planted_bomb=scenario.planted_bomb)
            self.addCleanup(match.close)
            self.assertEqual(match.bomb.state, "planted")
            self.assertEqual(match.bomb.site, "A")
            self.assertEqual(match.bomb.timer, 0.05)
            self.assertTrue(all(not player.has_bomb for player in match.players))
            self.assertEqual(match.teams[0].players[0].money, config.START_MONEY)
            match.tick()
            self.assertEqual(match.bomb.timer, 0.05)
            defender = match.teams[1].players[0]
            defender.x, defender.y = match.bomb.pos
            round_rules.update_defuse(match, defender, True, config.DEFUSE_TIME)
            self.assertEqual(match.bomb.state, "defused")
            match._finish_round(config.DEFENSE, "bomb_defused")
            defused = match.result().round_history[-1]
            self.assertTrue(defused["bomb_planted"])
            self.assertEqual(defused["attacking_team"], "alpha")
            self.assertEqual(defused["winner"], "beta")
            match._start_round(2)
            self.assertEqual((match.bomb.state, match.bomb.timer), ("planted", 0.05))
            with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=2):
                report = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 4, 1,
                                       scenario=scenario)
            for entry in report["matches"]:
                history = entry["result"]["round_history"]
                self.assertEqual(len(history), 2)
                self.assertTrue(all(round_["reason"] == "bomb_exploded" for round_ in history))
                self.assertFalse(entry["result"]["forfeits"])
            for name in ("alpha", "beta"):
                self.assertEqual(report["summary"][name]["planted_rounds"], 2)
                self.assertEqual(report["summary"][name]["planted_round_wins"], 2)
                self.assertEqual(report["summary"][name]["plant_conversion"], 1.0)
            for mode, policy in (("vip", "all"), ("bomb", "random")):
                with self.subTest(mode=mode, policy=policy), self.assertRaisesRegex(ValueError, "бомба"):
                    run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 4, 1,
                                  scenario=scenario, mode=mode, site_policy=policy)

    def test_planted_bomb_rejects_invalid_scenario(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            for bomb in (None, {}, {"site": "Z", "pos": [1, 1], "timer": 10},
                         {"site": "A", "pos": [1, 1], "timer": 10},
                         {"site": "A", "pos": raw["sites"][0]["pos"], "timer": 0},
                         {"site": "A", "pos": raw["sites"][0]["pos"], "timer": config.BOMB_TIMER + 1}):
                raw["planted_bomb"] = bomb
                with self.subTest(bomb=bomb), self.assertRaises(ValueError):
                    self.load_set(directory, [raw])

    def test_scenario_fixed_loadouts_follow_sides_and_disable_buying(self):
        class Buyer(IdleBot):
            def on_round_start(self, state):
                self.initial = (dict(state["me"]), dict(state["rules"]))

            def buy(self, state):
                return ["ak47", "armor", "he"]

        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["loadouts"] = {
                "attack": {"weapon": "glock", "ammo": 3, "reserve": 2, "armor": 0,
                           "helmet": False, "money": 5000, "defuse_kit": False},
                "defense": {"weapon": "p250", "ammo": 5, "reserve": 1, "armor": 50,
                            "helmet": True, "money": 0, "defuse_kit": True},
            }
            scenario = self.load_set(directory, [raw])[0]
            match = Match(make_spec("alpha", Buyer), make_spec("beta", Buyer), team_size=1,
                          seed=8, game_map=scenario.create_map(1), loadouts=scenario.loadouts)
            self.addCleanup(match.close)
            attack, defense = [team.players[0] for team in match.teams]
            for player, weapon, ammo, reserve, armor, helmet, kit in (
                    (attack, "glock", 3, 2, 0, False, False),
                    (defense, "p250", 5, 1, 50, True, True)):
                self.assertEqual((player.weapon_key, player.ammo, player.reserve,
                                  player.armor, player.has_helmet, player.has_defuse_kit),
                                 (weapon, ammo, reserve, armor, helmet, kit))
                initial_me, rules = player.runner.bot.initial
                self.assertEqual((initial_me["weapon"], initial_me["ammo"]), (weapon, ammo))
                self.assertFalse(rules["buy_enabled"])
                self.assertFalse(any(player.grenades.values()))
            self.assertTrue(all(not item["ok"] and "отключена" in item["reason"]
                                for item in match.buy_log))
            attack.ammo = 0
            defense.armor = 0
            match._start_round(config.SIDE_SWAP_AFTER + 1)
            self.assertEqual((attack.side, attack.weapon_key, attack.ammo, attack.armor),
                             (config.DEFENSE, "p250", 5, 50))
            self.assertEqual((defense.side, defense.weapon_key, defense.ammo, defense.armor),
                             (config.ATTACK, "glock", 3, 0))
            with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=1):
                report = run_benchmark(make_spec("alpha", Buyer), make_spec("beta", Buyer),
                                       1, 4, 1, scenario=scenario)
            self.assertEqual(len(report["matches"]), 2)
            self.assertTrue(all(not entry["result"]["forfeits"] for entry in report["matches"]))
            self.assertEqual(report["summary"]["alpha"]["spending"], 0)

    def test_invalid_loadouts_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            loadout = {"weapon": "glock", "ammo": 3, "reserve": 2, "armor": 0,
                       "helmet": False, "money": 0, "defuse_kit": False}
            for field, value in (("weapon", "unknown"), ("ammo", 21), ("reserve", -1),
                                 ("armor", 101), ("helmet", 1), ("money", True),
                                 ("defuse_kit", True)):
                attack = dict(loadout)
                attack[field] = value
                raw["loadouts"] = {"attack": attack, "defense": dict(loadout)}
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.load_set(directory, [raw])
            raw["loadouts"] = {"attack": loadout}
            with self.assertRaises(ValueError):
                self.load_set(directory, [raw])

    def test_invalid_scenarios_are_rejected_before_benchmark(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["tiles"][0] = [0]
            with self.assertRaisesRegex(ValueError, "тайлов"):
                self.load_set(directory, [raw])
            raw = self.scenario_data()
            raw["attack_spawns"][0] = [0, 0]
            with self.assertRaisesRegex(ValueError, "спавна"):
                self.load_set(directory, [raw])
            raw = self.scenario_data()
            with self.assertRaisesRegex(ValueError, "уникальными"):
                self.load_set(directory, [raw, raw])
            scenario = self.load_set(directory, [raw])[0]
            with self.assertRaisesRegex(ValueError, "недостаточно"):
                scenario.create_map(100)

    def test_external_doors_have_independent_round_state(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["doors"] = [{"id": "test", "cell": [21, 2], "state": "closed",
                             "kind": "window"}]
            scenario = self.load_set(directory, [raw])[0]
            first = scenario.create_map(3)
            second = scenario.create_map(3)
            self.assertFalse(first.tile_walkable(21, 2))
            self.assertTrue(first.tile_transparent(21, 2))
            self.assertEqual(first.doors[0].kind, "window")
            first.set_door_state(first.doors[0], "broken")
            self.assertTrue(first.tile_walkable(21, 2))
            self.assertFalse(second.tile_walkable(21, 2))
            first.reset_doors()
            self.assertFalse(first.tile_walkable(21, 2))

            for invalid in (
                    [{"id": "test", "cell": [True, 2]}],
                    [{"id": "test", "cell": [0, 0]}],
                    [{"id": "test", "cell": [21, 2], "state": "broken"}],
                    [{"id": "test", "cell": [21, 2], "kind": "invalid"}],
                    [{"id": "test", "cell": [21, 2]}, {"id": "test", "cell": [31, 14]}],
            ):
                raw["doors"] = invalid
                with self.subTest(doors=invalid), self.assertRaises(ValueError):
                    self.load_set(directory, [raw])

    def test_external_covers_are_validated_and_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["covers"] = [{"id": "crate", "cell": [21, 2], "material": "wood"}]
            scenario = self.load_set(directory, [raw])[0]
            first, second = scenario.create_map(1), scenario.create_map(1)
            first.destroy_cover(first.covers[0])
            self.assertTrue(first.tile_walkable(21, 2))
            self.assertFalse(second.tile_walkable(21, 2))
            first.reset_doors()
            self.assertFalse(first.tile_walkable(21, 2))
            for entry in (
                {"id": "x", "cell": [21, 2], "material": "steel"},
                {"id": "x", "cell": [True, 2], "material": "wood"},
                {"id": "x", "cell": [0, 0], "material": "plaster"},
            ):
                raw["covers"] = [entry]
                with self.subTest(entry=entry), self.assertRaises(ValueError):
                    self.load_set(directory, [raw])
            raw["covers"] = [{"id": "same", "cell": [21, 2], "material": "wood"}]
            raw["doors"] = [{"id": "same", "cell": [31, 14]}]
            with self.assertRaises(ValueError):
                self.load_set(directory, [raw])

    def test_external_scenario_supports_additional_sites_and_radio(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            raw["sites"].append({"name": "C", "pos": [752, 400], "radius": 40})
            scenario = self.load_set(directory, [raw])[0]
            self.assertEqual([site.name for site in scenario.sites], ["A", "B", "C"])
            from engine.match import Match
            match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                          seed=5, game_map=scenario.create_map(1))
            self.addCleanup(match.close)
            self.assertTrue(match.add_radio(match.teams[0].players[0],
                                            {"type": "contact", "site": "C"}))
            raw["sites"].append({"name": "C", "pos": [752, 400], "radius": 40})
            with self.assertRaises(ValueError):
                self.load_set(directory, [raw])

    def test_external_scenario_replays_real_headless_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = self.load_set(directory, [self.scenario_data()])[0]
            with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                                ROUND_END_TIME=0.01, WINS_TO_WIN=1):
                first = run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 7, 1,
                                      scenario=scenario)
                second = run_benchmark(make_spec("alpha"), make_spec("beta"), 1, 7, 1,
                                       scenario=scenario)
        self.assertEqual(len(first["matches"]), 2)
        self.assertEqual(len(second["matches"]), 2)
        for first_match, second_match in zip(first["matches"], second["matches"]):
            self.assertEqual({k: v for k, v in first_match.items() if k != "decisions"},
                             {k: v for k, v in second_match.items() if k != "decisions"})
            for team in ("alpha", "beta"):
                self.assertEqual(first_match["decisions"][team]["calls"],
                                 second_match["decisions"][team]["calls"])
                self.assertGreaterEqual(first_match["decisions"][team]["duration_ms"], 0)
        self.assertTrue(all(not entry["result"]["forfeits"] for entry in first["matches"]))

    def test_cli_runs_each_external_scenario_and_reports_invalid_file(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        with tempfile.TemporaryDirectory() as directory:
            raw = self.scenario_data()
            self.load_set(directory, [raw])
            path = str(Path(directory) / "scenarios.json")

            def report(*args, scenario, **kwargs):
                return {"scenario": scenario.name, "summary": {"alpha": {"wins": 1}}}

            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "run_benchmark", side_effect=report) as run, \
                 patch.object(main.config, "REPORTS_DIR", Path(directory)), \
                 contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(["--bench", "alpha", "beta",
                                            "--bench-scenarios", path]), 0)
                self.assertEqual(run.call_count, 1)
                self.assertEqual(main.main(["--bench", "alpha", "beta",
                                            "--bench-scenarios", path + ".missing"]), 2)
                self.assertEqual(main.main(["--bench-scenarios", path]), 2)
            saved = json.loads(next(Path(directory).glob("bench_*.json")).read_text(encoding="utf-8"))
            self.assertEqual(saved["scenarios"][0]["scenario"], "custom")


if __name__ == "__main__":
    unittest.main()
