import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pygame

import main
from engine import bot_api, combat, config, round as round_rules
from engine.benchmark import run_benchmark
from engine.map import GameMap, Site
from engine.match import Match
from engine.tournament import Tournament
from tests.helpers import IdleBot, make_spec, player, put
from ui.renderer import MAP_H, MAP_W, Renderer


class HostageTests(unittest.TestCase):
    def make_match(self, team_size=1):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=team_size,
                      seed=5, mode="hostage")
        self.addCleanup(match.close)
        return match

    def test_ct_picks_up_and_rescues_hostage_in_live_tick(self):
        match = self.make_match()
        defender = player(match, 1)
        put(defender, *match.hostage.pos)
        match._apply_action(defender, {"rescue": True}, config.TICK_DT)
        self.assertEqual(match.hostage.carrier, defender.pid)
        self.assertEqual(match.bomb.state, "inactive")
        put(defender, *match.map.defense_spawns[0])
        match.round_state.phase = round_rules.LIVE
        match.tick()
        self.assertTrue(match.hostage.rescued)
        self.assertEqual(match.round_state.result.reason, "hostage_rescued")
        self.assertEqual(match.round_state.result.winner_team, 1)
        self.assertEqual(match.result().to_dict()["mode"], "hostage")
        match._start_round(2)
        self.assertFalse(match.hostage.rescued)
        self.assertIsNone(match.hostage.carrier)
        self.assertEqual(match.hostage.pos, match.map.sites[0].pos)

    def test_carrier_death_drops_hostage_for_another_ct(self):
        match = self.make_match(team_size=2)
        defender, teammate = player(match, 1), player(match, 1, 1)
        attacker = player(match, 0)
        put(defender, *match.hostage.pos)
        match._apply_action(defender, {"rescue": True}, config.TICK_DT)
        combat.apply_damage(match, defender, 1000, attacker)
        match._update_hostage()
        self.assertIsNone(match.hostage.carrier)
        put(teammate, *match.hostage.pos)
        match._apply_action(teammate, {"rescue": True}, config.TICK_DT)
        self.assertEqual(match.hostage.carrier, teammate.pid)

    def test_pickup_is_restricted_and_invalid_actions_logged(self):
        match = self.make_match()
        attacker, defender = player(match, 0), player(match, 1)
        put(attacker, *match.hostage.pos)
        with patch("engine.match.get_log") as log:
            match._apply_action(attacker, {"rescue": True}, config.TICK_DT)
            match._apply_action(defender, {"rescue": True}, config.TICK_DT)
        self.assertEqual(log.return_value.write.call_count, 2)
        self.assertIsNone(match.hostage.carrier)

    def test_timeout_and_elimination_award_correct_sides(self):
        match = self.make_match()
        match.round_state.time_left = 0
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.ATTACK, "time"))
        match.round_state.time_left = 1
        player(match, 0).alive = False
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.DEFENSE, "elimination"))
        player(match, 0).alive = True
        player(match, 1).alive = False
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.ATTACK, "elimination"))

    def test_hostage_location_is_personal_and_legacy_mode_shows_it(self):
        match = self.make_match()
        attacker, defender = player(match, 0), player(match, 1)
        put(defender, *match.hostage.pos)
        match._apply_action(defender, {"rescue": True}, config.TICK_DT)
        put(defender, 300, 400)
        match._update_hostage()
        attacker.blind = 1
        state = match.state_builder.build(attacker)
        self.assertEqual(state["rules"]["mode"], "hostage")
        self.assertIsNone(state["hostage"]["pos"])
        self.assertIsNone(state["hostage"]["carrier_id"])
        self.assertEqual(state["hostage"]["spawn"], match.map.sites[0].pos)
        match.honest_info = False
        state = match.state_builder.build(attacker)
        self.assertEqual(state["hostage"]["pos"], defender.pos)
        self.assertEqual(state["hostage"]["carrier_id"], defender.pid)

    def test_invalid_mode_and_unusable_hostage_spawn_are_rejected(self):
        with self.assertRaises(ValueError):
            Match(make_spec("alpha"), make_spec("beta"), mode="invalid")
        game_map = GameMap(sites=[Site("A", 16, 16, 40)])
        with self.assertRaisesRegex(ValueError, "заложника"):
            Match(make_spec("alpha"), make_spec("beta"), game_map=game_map, mode="hostage")

    def test_hostage_and_rescue_zone_are_rendered(self):
        match = self.make_match()
        renderer = Renderer.__new__(Renderer)
        surface = pygame.Surface((MAP_W, MAP_H))
        renderer._draw_hostage(surface, match)
        self.assertEqual(surface.get_at(tuple(map(int, match.hostage.pos)))[:3],
                         (245, 215, 120))

    def test_headless_match_and_benchmark_support_hostage_mode(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1), \
             patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "_save_report", return_value=Path("report.txt")) as save, \
             contextlib.redirect_stdout(io.StringIO()):
            result = main.main(["--match", "alpha", "beta", "--mode", "hostage"])
            report = run_benchmark(*specs, team_size=1, seed=5, seed_count=1, mode="hostage")
        self.assertEqual(result, 0)
        self.assertIn("Режим: hostage", save.call_args.args[0])
        self.assertEqual(report["mode"], "hostage")
        self.assertTrue(all(entry["result"]["mode"] == "hostage" for entry in report["matches"]))

    def test_bot_can_rescue_hostage_in_a_real_headless_match(self):
        class Rescuer(IdleBot):
            def __init__(self):
                super().__init__()
                self.navigator = bot_api.Navigator()

            def update(self, state):
                info = state["hostage"]
                me = state["me"]
                carrying = info["carrier_id"] == me["id"]
                goal = info["rescue_zone"] if carrying else (info["pos"] or info["spawn"])
                return {"move": self.navigator.direction(state, goal), "aim": goal,
                        "rescue": not carrying and info["visible"] and
                                  bot_api.dist(me["pos"], goal) <= info["interact_radius"]}

        with patch.multiple(config, BUY_TIME=0.01, WINS_TO_WIN=1):
            match = Match(make_spec("alpha"), make_spec("beta", Rescuer), team_size=1,
                          seed=5, mode="hostage")
            self.addCleanup(match.close)
            result = match.run_to_end(max_ticks=10000)
        self.assertEqual(result.winner, 1, (result.to_dict(), player(match, 1).pos,
                                          player(match, 1).alive, player(match, 1).blind,
                                          match.map.tiles[5][6], match.map.opaque_cells,
                                          match.map.los_clear(player(match, 1).pos, match.hostage.pos),
                                          match.state_builder.build(player(match, 1))["hostage"]))
        self.assertEqual(result.round_history[0]["reason"], "hostage_rescued")
        self.assertFalse(result.forfeits)

    def test_tournament_and_gui_route_hostage_mode(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        tournament = Tournament(specs, team_size=1, seed=5, mode="hostage")
        self.addCleanup(tournament.close)
        tournament._start_next()
        self.assertEqual(tournament.match.mode, "hostage")
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_gui", return_value=0) as gui:
            self.assertEqual(main.main(["--mode", "hostage"]), 0)
        gui.assert_called_once_with(honest_info=True, mode="hostage")

    def test_benchmark_cli_forwards_hostage_mode(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        report = {"summary": {"alpha": {}}}
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(config, "REPORTS_DIR", Path(directory)), \
             patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_benchmark", return_value=report) as run, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.main(["--bench", "alpha", "beta", "--mode", "hostage",
                                        "--bench-seeds", "1"]), 0)
        self.assertEqual(run.call_args.kwargs["mode"], "hostage")


if __name__ == "__main__":
    unittest.main()
