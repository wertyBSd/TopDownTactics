import contextlib
import io
import unittest
from unittest.mock import patch

import pygame

import main
from engine import bot_api, combat, config, round as round_rules
from engine.benchmark import run_benchmark
from engine.match import Match
from engine.tournament import Tournament
from tests.helpers import IdleBot, make_spec, player, put
from ui.renderer import MAP_H, MAP_W, Renderer


class VipTests(unittest.TestCase):
    def make_match(self, team_size=1):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=team_size,
                      seed=5, mode="vip")
        self.addCleanup(match.close)
        return match

    def test_vip_reaches_extraction_in_live_tick(self):
        match = self.make_match()
        vip = match.player_by_id(match.vip_id)
        self.assertEqual(vip.side, config.ATTACK)
        self.assertEqual(match.bomb.state, "inactive")
        put(vip, *match.map.sites[0].pos)
        match.round_state.phase = round_rules.LIVE
        match.tick()
        self.assertEqual(match.round_state.result.reason, "vip_extracted")
        self.assertEqual(match.round_state.result.winner_team, vip.team_index)
        self.assertEqual(match.result().to_dict()["mode"], "vip")

    def test_vip_death_timeout_and_elimination(self):
        match = self.make_match()
        vip = match.player_by_id(match.vip_id)
        defender = player(match, 1)
        match.round_state.time_left = 0
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.DEFENSE, "time"))
        match.round_state.time_left = 1
        defender.alive = False
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.ATTACK, "elimination"))
        defender.alive = True
        combat.apply_damage(match, vip, 1000, defender)
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.DEFENSE, "vip_killed"))

    def test_vip_assignment_follows_sides_after_swap(self):
        match = self.make_match(team_size=2)
        match._start_round(config.SIDE_SWAP_AFTER + 1)
        vip = match.player_by_id(match.vip_id)
        self.assertEqual(vip.side, config.ATTACK)
        self.assertEqual(vip.team_index, 1)
        self.assertTrue(vip.alive)

    def test_vip_identity_is_visible_only_to_own_team_or_on_contact(self):
        match = self.make_match()
        vip, defender = match.player_by_id(match.vip_id), player(match, 1)
        put(defender, 650, 80)
        put(vip, 736, 80)
        defender.blind = 1
        state = match.state_builder.build(defender)
        self.assertIsNone(state["vip"]["id"])
        self.assertIsNone(state["vip"]["pos"])
        self.assertEqual(state["vip"]["extract_zone"], match.map.sites[0].pos)
        own = match.state_builder.build(vip)
        self.assertTrue(own["vip"]["is_vip"])
        self.assertEqual(own["vip"]["id"], vip.pid)
        defender.blind = 0
        self.assertEqual(match.state_builder.build(defender)["vip"]["id"], vip.pid)
        defender.blind = 1
        match.honest_info = False
        self.assertEqual(match.state_builder.build(defender)["vip"]["id"], vip.pid)

    def test_vip_zone_and_player_are_rendered(self):
        match = self.make_match()
        vip = match.player_by_id(match.vip_id)
        surface = pygame.Surface((MAP_W, MAP_H))
        Renderer.__new__(Renderer)._draw_vip(surface, match)
        colors = [surface.get_at((int(vip.x) + offset, int(vip.y)))[:3]
                  for offset in range(10, 16)]
        self.assertIn((245, 215, 120), colors)

    def test_vip_bot_completes_real_headless_match(self):
        class VipBot(IdleBot):
            def __init__(self):
                super().__init__()
                self.navigator = bot_api.Navigator()

            def update(self, state):
                goal = state["vip"]["extract_zone"]
                return {"move": self.navigator.direction(state, goal), "aim": goal}

        with patch.multiple(config, BUY_TIME=0.01, WINS_TO_WIN=1):
            match = Match(make_spec("alpha", VipBot), make_spec("beta"), team_size=1,
                          seed=5, mode="vip")
            self.addCleanup(match.close)
            result = match.run_to_end(max_ticks=10000)
        self.assertEqual(result.winner, 0, result.to_dict())
        self.assertEqual(result.round_history[0]["reason"], "vip_extracted")
        self.assertFalse(result.forfeits)

    def test_tournament_benchmark_and_gui_support_vip_mode(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        tournament = Tournament(specs, team_size=1, seed=5, mode="vip")
        self.addCleanup(tournament.close)
        tournament._start_next()
        self.assertEqual(tournament.match.mode, "vip")
        with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                            ROUND_END_TIME=0.01, WINS_TO_WIN=1):
            report = run_benchmark(*specs, team_size=1, seed=5, seed_count=1, mode="vip")
        self.assertEqual(report["mode"], "vip")
        self.assertTrue(all(entry["result"]["mode"] == "vip" for entry in report["matches"]))
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_gui", return_value=0) as gui, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.main(["--mode", "vip"]), 0)
        gui.assert_called_once_with(honest_info=True, mode="vip")


if __name__ == "__main__":
    unittest.main()
