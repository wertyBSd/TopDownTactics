import unittest

import main
from engine import config, round as round_rules
from engine.round import BUY, ENDED, LIVE
from engine.match import Match
from tests.helpers import make_match, make_spec, player, put


class PlantAndDefuseTests(unittest.TestCase):
    def test_only_randomly_selected_site_accepts_plant(self):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      seed=5, site_policy="random")
        self.addCleanup(match.close)
        attacker = player(match, 0)
        active = match.active_sites[0]
        inactive = next(site for site in match.map.sites if site != active)
        self.assertEqual(match.state_builder.build(attacker)["rules"]["site_policy"], "random")
        self.assertEqual({site["name"] for site in match.state_builder.build(attacker)["sites"]
                          if site["active"]}, {active.name})
        put(attacker, *inactive.pos)
        round_rules.update_plant(match, attacker, True, config.PLANT_TIME)
        self.assertEqual(match.bomb.state, "carried")
        put(attacker, *active.pos)
        round_rules.update_plant(match, attacker, True, config.PLANT_TIME)
        self.assertEqual(match.bomb.state, "planted")
        self.assertEqual(match.bomb.site, active.name)
        self.assertEqual(match.result().to_dict()["site_policy"], "random")
        match._finish_round(config.ATTACK, "bomb_exploded")
        self.assertEqual(match.result().round_history[0]["active_sites"], [active.name])
        self.assertIn(f"1: {active.name}", main._match_report(match.result()))

    def test_random_site_schedule_is_seeded_and_varies(self):
        schedules = []
        for _ in range(2):
            match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                          seed=17, site_policy="random")
            self.addCleanup(match.close)
            sequence = [match.active_sites[0].name]
            for number in range(2, 8):
                match._start_round(number)
                sequence.append(match.active_sites[0].name)
            schedules.append(sequence)
        self.assertEqual(schedules[0], schedules[1])
        self.assertEqual(set(schedules[0]), {"A", "B"})

    def test_random_sites_are_not_allowed_in_non_bomb_modes(self):
        with self.assertRaises(ValueError):
            Match(make_spec("alpha"), make_spec("beta"), mode="vip", site_policy="random")

    def test_defuse_kit_halves_defuse_time(self):
        match, attacker, site = self._carrier_match()
        self.addCleanup(match.close)
        round_rules.plant_bomb(match, attacker, site)
        defender = player(match, 1)
        put(defender, site.x, site.y)
        defender.has_defuse_kit = True
        round_rules.update_defuse(match, defender, True, 2.4)
        self.assertEqual(match.bomb.state, "planted")
        round_rules.update_defuse(match, defender, True, 0.1)
        self.assertEqual(match.bomb.state, "defused")

    def _carrier_match(self):
        match = make_match()
        attacker = player(match, 0)
        site = match.map.sites[0]
        put(attacker, site.x, site.y)
        attacker.has_bomb = True
        match.bomb.reset(attacker.pid, attacker.pos)
        return match, attacker, site

    def test_plant_progress_and_reward(self):
        match, attacker, site = self._carrier_match()
        start_money = attacker.money
        for _ in range(int(config.PLANT_TIME / config.TICK_DT) + 5):
            round_rules.update_plant(match, attacker, True, config.TICK_DT)

        self.assertEqual(match.bomb.state, "planted")
        self.assertEqual(match.bomb.site, site.name)
        self.assertAlmostEqual(match.bomb.timer, config.BOMB_TIMER)
        self.assertEqual(match.bomb.planted_by, attacker.pid)
        self.assertFalse(attacker.has_bomb)
        self.assertEqual(attacker.money, start_money + config.PLANT_REWARD)
        self.assertEqual(attacker.planted_bombs, 1)
        self.assertTrue(any(s["kind"] == "plant" for s in match.sounds))
        self.assertTrue(any(e["type"] == "planted" for e in match.events))
        match.close()

    def test_plant_cancels_outside_site(self):
        match, attacker, _ = self._carrier_match()
        # Уводим бота со всех точек.
        put(attacker, 624, 400)
        round_rules.update_plant(match, attacker, True, 1.0)
        self.assertEqual(match.bomb.state, "carried")
        self.assertEqual(attacker.plant_progress, 0.0)
        match.close()

    def test_plant_cancelled_by_movement_and_release(self):
        match, attacker, _ = self._carrier_match()
        round_rules.update_plant(match, attacker, True, 1.0)
        self.assertGreater(attacker.plant_progress, 0.0)

        attacker.moving = True
        round_rules.update_plant(match, attacker, True, 1.0)
        self.assertEqual(attacker.plant_progress, 0.0)

        attacker.moving = False
        round_rules.update_plant(match, attacker, True, 1.0)
        round_rules.update_plant(match, attacker, False, 1.0)
        self.assertEqual(attacker.plant_progress, 0.0)
        self.assertEqual(match.bomb.state, "carried")
        match.close()

    def test_explicit_plant_cancel_has_audible_fake_without_plant(self):
        match, attacker, _ = self._carrier_match()
        self.addCleanup(match.close)
        match._apply_action(attacker, {"plant": True}, 0.1)
        self.assertTrue(attacker.is_planting)
        self.assertEqual([sound["kind"] for sound in match.sounds], ["plant"])
        match._apply_action(attacker, {"plant": True}, 0.1)
        self.assertEqual(len(match.sounds), 1)
        match._apply_action(attacker, {"plant": True, "cancel_plant": True}, 0.1)
        self.assertFalse(attacker.is_planting)
        self.assertEqual(attacker.plant_progress, 0)
        self.assertEqual(match.bomb.state, "carried")

    def test_explicit_plant_cancel_does_not_restart_before_next_decision(self):
        match, attacker, _ = self._carrier_match()
        self.addCleanup(match.close)
        attacker.runner.bot.update = lambda state: {"plant": True, "cancel_plant": True}
        match.tick_count = 0
        match._update_players(0.1)
        match.tick_count = 1
        match._update_players(0.1)
        self.assertFalse(attacker.is_planting)
        self.assertEqual(attacker.plant_progress, 0)
        self.assertEqual(match.sounds, [])

    def test_defuse_tap_is_audible_and_resets_after_release(self):
        match, attacker, site = self._carrier_match()
        self.addCleanup(match.close)
        round_rules.plant_bomb(match, attacker, site)
        defender = player(match, 1)
        put(defender, site.x, site.y)
        match.sounds.clear()
        match._apply_action(defender, {"defuse_tap": True}, 0.1)
        self.assertEqual([sound["kind"] for sound in match.sounds], ["defuse"])
        self.assertGreater(match.bomb.defuse_progress, 0)
        match._defusing_this_tick = False
        match._update_players(0.1)
        self.assertEqual(match.bomb.defuse_progress, 0)
        self.assertEqual(match.bomb.state, "planted")

    def test_defender_cannot_plant(self):
        match, attacker, _ = self._carrier_match()
        defender = player(match, 1)
        put(defender, attacker.x, attacker.y)
        defender.has_bomb = True
        round_rules.update_plant(match, defender, True, 5.0)
        self.assertEqual(match.bomb.state, "carried")
        match.close()

    def test_defuse_success_and_reward(self):
        match, attacker, site = self._carrier_match()
        round_rules.plant_bomb(match, attacker, site)
        defender = player(match, 1)
        put(defender, site.x, site.y)
        defender.money = 500

        for _ in range(int(config.DEFUSE_TIME / config.TICK_DT) + 5):
            round_rules.update_defuse(match, defender, True, config.TICK_DT)

        self.assertEqual(match.bomb.state, "defused")
        self.assertEqual(match.bomb.defused_by, defender.pid)
        self.assertEqual(defender.money, 500 + config.DEFUSE_REWARD)
        self.assertEqual(defender.defused_bombs, 1)
        self.assertFalse(defender.is_defusing)
        match.close()

    def test_defuse_needs_range(self):
        match, attacker, site = self._carrier_match()
        round_rules.plant_bomb(match, attacker, site)
        defender = player(match, 1)
        put(defender, site.x + 200, site.y)
        round_rules.update_defuse(match, defender, True, 1.0)
        self.assertEqual(match.bomb.defuse_progress, 0.0)
        match.close()

    def test_defuse_progress_resets_when_released(self):
        match, attacker, site = self._carrier_match()
        round_rules.plant_bomb(match, attacker, site)
        defender = player(match, 1)
        put(defender, site.x, site.y)
        round_rules.update_defuse(match, defender, True, 2.0)
        self.assertGreater(match.bomb.defuse_progress, 0.0)
        round_rules.update_defuse(match, defender, False, 0.0)
        self.assertEqual(match.bomb.defuse_progress, 0.0)
        self.assertEqual(defender.defuse_progress, 0.0)
        match.close()


class BombTimerTests(unittest.TestCase):
    def test_timer_explodes_and_kills(self):
        match = make_match()
        victim = player(match, 1)
        put(victim, 760, 400)
        match.bomb.reset(None, (760, 400))
        match.bomb.state = "planted"
        match.bomb.timer = 0.01
        round_rules.tick_bomb(match, 0.02)
        self.assertEqual(match.bomb.state, "exploded")
        self.assertFalse(victim.alive)
        self.assertTrue(any(e["type"] == "exploded" for e in match.events))
        match.close()

    def test_timer_ignored_when_not_planted(self):
        match = make_match()
        match.bomb.timer = 0.01
        round_rules.tick_bomb(match, 1.0)
        self.assertEqual(match.bomb.state, "carried")
        self.assertAlmostEqual(match.bomb.timer, 0.01)
        match.close()


class WinnerResolutionTests(unittest.TestCase):
    def test_bomb_explosion_wins_for_attackers(self):
        match = make_match()
        match.bomb.state = "exploded"
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.ATTACK, "bomb_exploded"))
        match.close()

    def test_defused_bomb_wins_for_defenders(self):
        match = make_match()
        match.bomb.state = "defused"
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.DEFENSE, "bomb_defused"))
        match.close()

    def test_elimination_of_defenders(self):
        match = make_match()
        player(match, 1).alive = False
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.ATTACK, "elimination"))
        match.close()

    def test_elimination_of_attackers(self):
        match = make_match()
        player(match, 0).alive = False
        match.bomb.reset(None, (640, 400))
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.DEFENSE, "elimination"))
        match.close()

    def test_attackers_dead_after_plant_do_not_end_round(self):
        match = make_match()
        player(match, 0).alive = False
        match.bomb.state = "planted"
        self.assertIsNone(round_rules.resolve_winner(match, match.round_state))
        match.close()

    def test_time_expired_wins_for_defenders(self):
        match = make_match()
        match.round_state.time_left = 0.0
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.DEFENSE, "time"))
        match.close()

    def test_time_expired_after_plant_does_not_end_round(self):
        match = make_match()
        match.bomb.state = "planted"
        match.round_state.time_left = 0.0
        self.assertIsNone(round_rules.resolve_winner(match, match.round_state))
        match.close()

    def test_round_continues_while_everyone_alive(self):
        match = make_match()
        self.assertIsNone(round_rules.resolve_winner(match, match.round_state))
        match.close()


class MatchFlowTests(unittest.TestCase):
    def test_time_win_updates_score_rewards_and_history(self):
        match = make_match(seed=1)
        self.assertEqual(match.phase, BUY)
        match.round_state.phase = LIVE
        match.round_state.time_left = 0.001
        match.tick()

        self.assertEqual(match.phase, ENDED)
        self.assertEqual(match.teams[1].score, 1)   # CT защищались
        self.assertEqual(match.teams[0].score, 0)
        self.assertEqual(match.round_results[0].reason, "time")
        self.assertEqual(match.teams[1].players[0].money,
                         config.START_MONEY + config.WIN_REWARD)
        self.assertEqual(match.teams[0].players[0].money,
                         config.START_MONEY + config.LOSS_REWARDS[0])

        # Пауза между раундами и старт следующего.
        match.round_state.end_left = 0.001
        match.tick()
        self.assertEqual(match.round_no, 2)
        self.assertEqual(match.phase, BUY)
        self.assertEqual(len(match.round_results), 1)
        match.close()

    def test_side_swap_after_ten_rounds(self):
        match = make_match()
        self.assertEqual(match.teams[0].side, config.ATTACK)
        self.assertEqual(match.teams[1].side, config.DEFENSE)

        match._start_round(config.SIDE_SWAP_AFTER + 1)
        self.assertTrue(match.sides_swapped)
        self.assertEqual(match.teams[0].side, config.DEFENSE)
        self.assertEqual(match.teams[1].side, config.ATTACK)
        for team in match.teams:
            for p in team.players:
                self.assertEqual(p.side, team.side)

        # Повторный старт не меняет стороны ещё раз.
        match._start_round(config.SIDE_SWAP_AFTER + 2)
        self.assertEqual(match.teams[0].side, config.DEFENSE)
        self.assertEqual(match.teams[1].side, config.ATTACK)
        match.close()

    def test_scores_stay_with_teams_after_swap(self):
        match = make_match()
        match._start_round(config.SIDE_SWAP_AFTER + 1)
        # После смены team 0 играет за защиту: её победа должна идти в её счёт.
        match._finish_round(config.DEFENSE, "time")
        self.assertEqual(match.teams[0].score, 1)
        self.assertEqual(match.teams[1].score, 0)
        match.close()

    def _finish_with(self, score0, score1, round_no):
        match = make_match()
        match.teams[0].score = score0
        match.teams[1].score = score1
        match.round_no = round_no
        match.round_state.number = round_no
        match._maybe_finish_match()
        return match

    def test_eleven_wins_finish_match(self):
        match = self._finish_with(11, 4, 15)
        self.assertTrue(match.finished)
        self.assertFalse(match.is_draw)
        self.assertEqual(match.winner, 0)
        match.close()

    def test_ten_ten_after_twenty_rounds_is_draw(self):
        match = self._finish_with(10, 10, config.MATCH_MAX_ROUNDS)
        self.assertTrue(match.finished)
        self.assertTrue(match.is_draw)
        self.assertIsNone(match.winner)
        match.close()

    def test_ten_nine_after_twenty_rounds_has_winner(self):
        match = self._finish_with(10, 9, config.MATCH_MAX_ROUNDS)
        self.assertTrue(match.finished)
        self.assertFalse(match.is_draw)
        self.assertEqual(match.winner, 0)
        match.close()

    def test_nine_ten_after_twenty_rounds_has_winner(self):
        match = self._finish_with(9, 10, config.MATCH_MAX_ROUNDS)
        self.assertTrue(match.finished)
        self.assertFalse(match.is_draw)
        self.assertEqual(match.winner, 1)
        match.close()

    def test_early_tie_is_not_a_draw(self):
        match = self._finish_with(5, 5, 10)
        self.assertFalse(match.finished)
        self.assertFalse(match.is_draw)
        match.close()

    def test_result_report(self):
        match = make_match(seed=42)
        match.round_state.phase = LIVE
        match.round_state.time_left = 0.001
        match.tick()
        result = match.result()
        self.assertEqual(result.seed, 42)
        self.assertEqual(result.score, (0, 1))
        self.assertEqual(result.team_names, ("alpha", "beta"))
        self.assertIsNone(result.winner)   # матч ещё не закончен
        self.assertFalse(result.draw)
        self.assertEqual(result.rounds, 1)
        self.assertEqual(len(result.round_history), 1)
        self.assertEqual(result.round_history[0]["reason"], "time")
        self.assertIsNone(result.to_dict()["winner"])
        match.close()


if __name__ == "__main__":
    unittest.main()
