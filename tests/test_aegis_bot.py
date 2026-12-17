import unittest
from unittest.mock import patch

from bots.aegis_bot import Bot


class AegisBotTests(unittest.TestCase):
    def setUp(self):
        self.bot = Bot()
        self.bot.setup({"index": 0, "seed": 1})
        self.state = {
            "tick": 0, "time_total": 1, "round": {"number": 1},
            "me": {"alive": True, "side": "defense", "team": "beta",
                   "pos": [100, 100], "has_bomb": False, "ammo": 10,
                   "reserve": 10, "reloading": False},
            "bomb": {"state": "planted", "pos": [100, 100],
                     "knowledge": {"known": True}},
            "sites": [{"name": "A", "pos": [100, 100], "active": True}],
            "enemies": [], "sounds": [], "map": {"width": 500, "height": 500},
        }

    def test_defender_defuses_only_exact_known_position(self):
        self.assertTrue(self.bot.update(self.state)["defuse"])
        self.state["bomb"]["knowledge"]["known"] = False
        with patch("bots.aegis_bot.api.point_walkable", return_value=True), \
                patch.object(self.bot.nav, "direction", return_value=(1, 0)) as direction:
            action = self.bot.update(self.state)
        self.assertNotIn("defuse", action)
        self.assertEqual(action["move"], (1, 0))
        self.assertNotEqual(direction.call_args.args[1], [100, 100])
        self.state["me"]["pos"] = [165, 100]
        with patch("bots.aegis_bot.api.point_walkable", return_value=True), \
                patch.object(self.bot.nav, "direction", return_value=(1, 0)) as direction:
            self.bot.update(self.state)
        self.assertNotEqual(direction.call_args.args[1], [100, 100])

    def test_attack_carrier_plants_at_active_site(self):
        self.state["me"].update(side="attack", has_bomb=True)
        self.state["bomb"]["state"] = "carried"
        with patch("bots.aegis_bot.api.in_active_site", return_value="A"):
            self.assertTrue(self.bot.update(self.state)["plant"])

    def test_round_plan_is_coordinated_but_not_the_old_alternating_plan(self):
        self.state["me"]["side"] = "attack"
        self.state["sites"].append({"name": "B", "pos": [400, 400], "active": True})
        differs_from_old = False
        for rnd in range(1, 13):
            self.state["round"]["number"] = rnd
            choices = []
            for index in range(3):
                bot = Bot()
                bot.setup({"index": index, "seed": 1, "team_size": 3})
                bot.on_round_start(self.state)
                choices.append(bot.site_name)
            self.assertEqual(len(set(choices)), 1)
            old_site = self.state["sites"][(1 + rnd) % 2]["name"]
            differs_from_old |= choices[0] != old_site
        self.assertTrue(differs_from_old)

    def test_attacker_investigates_enemy_defuse_sound(self):
        self.state["me"]["side"] = "attack"
        self.state["bomb"]["knowledge"]["known"] = False
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [180, 130]}]
        with patch.object(self.bot.nav, "direction", return_value=(1, 0)) as direction:
            action = self.bot.update(self.state)
        self.assertEqual(action["move"], (1, 0))
        self.assertEqual(direction.call_args.args[1], [180, 130])

    def test_postplant_guard_faces_enemy_steps_behind_it(self):
        self.state["me"]["side"] = "attack"
        self.state["sounds"] = [{"type": "step", "team": "alpha", "age": 0.2,
                                 "pos": [20, 100]}]
        action = self.bot.update(self.state)
        self.assertEqual(action["aim"], [20, 100])
        self.assertNotIn("shoot", action)

    def test_defuse_investigation_uses_remembered_bomb_and_outlasts_sound(self):
        self.state["me"]["side"] = "attack"
        with patch.object(self.bot.nav, "direction", return_value=(1, 0)):
            self.bot.update(self.state)
        self.state["bomb"].update(pos=[50, 50], knowledge={"known": False})
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [250, 100]}]
        self.state["time_total"] = 2
        with patch("bots.aegis_bot.api.point_walkable", return_value=True), \
                patch("bots.aegis_bot.api.has_los", return_value=True), \
                patch.object(self.bot.nav, "direction", return_value=(1, 0)) as direction:
            action = self.bot.update(self.state)
            goal = direction.call_args.args[1]
            self.assertGreaterEqual(((goal[0] - 100) ** 2 + (goal[1] - 100) ** 2) ** 0.5, 100)
            self.assertLessEqual(((action["aim"][0] - 100) ** 2 + (action["aim"][1] - 100) ** 2) ** 0.5, 55)
            self.state["sounds"] = []
            self.state["time_total"] = 3.2
            self.bot.update(self.state)
            self.assertEqual(direction.call_args.args[1], goal)

    def test_guard_points_are_distinct_for_teammates(self):
        self.state["me"]["side"] = "attack"
        self.state["me"]["pos"] = [20, 20]
        self.state["bomb"]["pos"] = [250, 250]
        goals = []
        for index in range(5):
            bot = Bot()
            bot.setup({"index": index, "seed": 1})
            with patch("bots.aegis_bot.api.point_walkable", return_value=True), \
                    patch("bots.aegis_bot.api.has_los", return_value=True), \
                    patch.object(bot.nav, "direction", return_value=(1, 0)) as nav:
                bot.update(self.state)
                goals.append(nav.call_args.args[1])
        self.assertEqual(len(set(map(tuple, goals))), 5)
        self.assertTrue(all(((p[0] - 250) ** 2 + (p[1] - 250) ** 2) ** 0.5 > 225
                            for p in goals))

    def test_defuse_sound_does_not_draw_guard_out_of_clear_view(self):
        self.state["me"].update(side="attack", pos=[250, 100])
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [100, 100]}]
        with patch("bots.aegis_bot.api.has_los", return_value=True):
            action = self.bot.update(self.state)
        self.assertNotIn("move", action)
        self.assertEqual(action["aim"], [100, 100])

    def test_defuse_guard_repositions_when_bomb_view_is_blocked(self):
        self.state["me"]["side"] = "attack"
        self.bot.bomb_position = (100, 100)
        self.bot.guard_position = (250, 100)
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [100, 100]}]
        with patch("bots.aegis_bot.api.point_walkable", return_value=True), \
                patch("bots.aegis_bot.api.has_los",
                      side_effect=lambda state, a, b: tuple(a) != (250, 100)), \
                patch.object(self.bot.nav, "direction", return_value=(1, 0)) as nav:
            self.bot.update(self.state)
        self.assertNotEqual(nav.call_args.args[1], (250, 100))

    def test_round_start_clears_postplant_memory(self):
        self.state["me"]["side"] = "attack"
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [180, 130]}]
        with patch.object(self.bot.nav, "direction", return_value=(1, 0)):
            self.bot.update(self.state)
            self.bot.on_round_start(self.state)
            self.state["bomb"].update(pos=[300, 300], knowledge={"known": False})
            self.state["sounds"] = []
            self.state["time_total"] += 1
            action = self.bot.update(self.state)
        self.assertEqual(action["aim"], [300, 300])

    def test_defuse_sound_does_not_extend_alert_as_it_ages(self):
        self.state["me"]["side"] = "attack"
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [180, 130]}]
        with patch.object(self.bot.nav, "direction", return_value=(1, 0)):
            alert = self.bot.update(self.state)
            self.state["time_total"] = 1.7
            self.state["sounds"][0]["age"] = 0.7
            self.bot.update(self.state)
            self.state["time_total"] = 6.05
            self.state["sounds"] = []
            after_alert = self.bot.update(self.state)
        self.assertNotEqual(after_alert["aim"], alert["aim"])

    def test_exact_bomb_position_is_remembered_during_combat(self):
        self.state["me"]["side"] = "attack"
        self.state["enemies"] = [{"pos": [150, 100]}]
        self.bot.update(self.state)
        self.state["enemies"] = []
        self.state["bomb"].update(pos=[50, 50], knowledge={"known": False})
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [250, 100]}]
        with patch("bots.aegis_bot.api.point_walkable", return_value=True), \
                patch("bots.aegis_bot.api.has_los", return_value=True), \
                patch.object(self.bot.nav, "direction", return_value=(1, 0)):
            action = self.bot.update(self.state)
        self.assertLessEqual(((action["aim"][0] - 100) ** 2 + (action["aim"][1] - 100) ** 2) ** 0.5, 55)

    def test_visible_enemy_takes_priority_over_defuse_investigation(self):
        self.state["me"]["side"] = "attack"
        self.state["enemies"] = [{"pos": [150, 100]}]
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [180, 130]}]
        action = self.bot.update(self.state)
        self.assertEqual(action["aim"], [150, 100])
        self.assertTrue(action["shoot"])
        self.assertNotIn("move", action)

    def test_combat_uses_he_in_range_even_near_teammates(self):
        self.state["me"]["grenades"] = {"he": 1}
        self.state["enemies"] = [{"pos": [350, 100]}]
        self.state["teammates"] = [{"alive": True, "pos": [345, 100]}]
        action = self.bot.update(self.state)
        self.assertEqual(action.get("throw"), "he")
        self.assertEqual(action["throw_at"], [350, 100])
        self.state["enemies"][0]["pos"] = [580, 100]
        self.assertNotIn("throw", self.bot.update(self.state))

    def test_guard_does_not_treat_teammate_sounds_as_enemy(self):
        self.state["me"]["side"] = "attack"
        self.state["sounds"] = [{"type": "step", "team": "beta", "age": 0,
                                 "pos": [20, 100]}]
        with patch.object(self.bot.nav, "direction", return_value=(1, 0)):
            action = self.bot.update(self.state)
        self.assertNotEqual(action["aim"], [20, 100])

    def test_defuse_investigation_keeps_searching_near_sound_target(self):
        self.state["me"].update(side="attack", pos=[143, 100])
        self.state["bomb"]["pos"] = [100, 100]
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [250, 100]}]
        with patch("bots.aegis_bot.api.point_walkable", return_value=True), \
                patch("bots.aegis_bot.api.has_los", return_value=True), \
                patch.object(self.bot.nav, "direction", return_value=(1, 0)) as nav:
            action = self.bot.update(self.state)
        goal = nav.call_args.args[1]
        self.assertEqual(action["move"], (1, 0))
        self.assertGreaterEqual(((goal[0] - 143) ** 2 + (goal[1] - 100) ** 2) ** 0.5, 25)
        self.assertGreaterEqual(((goal[0] - 100) ** 2 + (goal[1] - 100) ** 2) ** 0.5, 100)


if __name__ == "__main__":
    unittest.main()
