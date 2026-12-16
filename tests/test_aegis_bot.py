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

    def test_attacker_investigates_enemy_defuse_sound(self):
        self.state["me"]["side"] = "attack"
        self.state["sounds"] = [{"type": "defuse", "team": "alpha", "age": 0,
                                 "pos": [180, 130]}]
        with patch.object(self.bot.nav, "direction", return_value=(1, 0)) as direction:
            action = self.bot.update(self.state)
        self.assertEqual(action["move"], (1, 0))
        self.assertEqual(direction.call_args.args[1], [180, 130])


if __name__ == "__main__":
    unittest.main()
