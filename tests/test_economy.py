import unittest

from engine import config, economy
from engine.entities import Player
from engine.weapons import WEAPONS
from tests.helpers import make_match, player


class PurchaseTests(unittest.TestCase):
    def test_defuse_kit_purchase_and_restrictions(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        defender = player(match, 1)
        attacker.money = defender.money = 1000
        self.assertFalse(economy.purchase(attacker, "defuse_kit")[0])
        self.assertEqual(attacker.money, 1000)
        self.assertTrue(economy.purchase(defender, "defuse_kit")[0])
        self.assertTrue(defender.has_defuse_kit)
        self.assertEqual(defender.money, 1000 - config.DEFUSE_KIT_PRICE)
        self.assertFalse(economy.purchase(defender, "defuse_kit")[0])
        defender.spawn_at((100, 100))
        self.assertTrue(defender.has_defuse_kit)
        defender.strip_gear()
        self.assertFalse(defender.has_defuse_kit)

    def test_prices(self):
        self.assertEqual(economy.item_price("armor"), config.ARMOR_PRICE)
        self.assertEqual(economy.item_price("ak47"), WEAPONS["ak47"].price)
        self.assertEqual(economy.item_price("he"), 300)
        self.assertEqual(economy.item_price("nope"), -1)

    def test_buy_armor_and_weapon(self):
        match = make_match()
        player_obj = player(match, 0)
        player_obj.money = 5000
        ok, _ = economy.purchase(player_obj, "armor")
        self.assertTrue(ok)
        self.assertEqual(player_obj.armor, config.ARMOR_POINTS)
        self.assertEqual(player_obj.money, 5000 - config.ARMOR_PRICE)
        ok, _ = economy.purchase(player_obj, "ak47")
        self.assertTrue(ok)
        self.assertEqual(player_obj.weapon_key, "ak47")
        self.assertEqual(player_obj.ammo, WEAPONS["ak47"].mag)
        self.assertEqual(player_obj.money, 5000 - config.ARMOR_PRICE - WEAPONS["ak47"].price)
        match.close()

    def test_duplicates_rejected(self):
        match = make_match()
        player_obj = player(match, 0)
        player_obj.money = 10000
        self.assertTrue(economy.purchase(player_obj, "armor")[0])
        self.assertFalse(economy.purchase(player_obj, "armor")[0])
        self.assertTrue(economy.purchase(player_obj, "he")[0])
        self.assertFalse(economy.purchase(player_obj, "he")[0])
        match.close()

    def test_not_enough_money(self):
        match = make_match()
        player_obj = player(match, 0)
        player_obj.money = 100
        ok, reason = economy.purchase(player_obj, "ak47")
        self.assertFalse(ok)
        self.assertIn("денег", reason)
        match.close()

    def test_unknown_item(self):
        match = make_match()
        player_obj = player(match, 0)
        self.assertFalse(economy.purchase(player_obj, "nuke")[0])
        self.assertFalse(economy.purchase(player_obj, "")[0])
        match.close()

    def test_awp_is_buyable(self):
        match = make_match()
        player_obj = player(match, 0)
        player_obj.money = 6000
        self.assertTrue(economy.purchase(player_obj, "awp")[0])
        self.assertEqual(player_obj.weapon_key, "awp")
        match.close()

    def test_money_cap(self):
        player_obj = Player(pid=0, name="x", team="t", team_index=0, index=0)
        player_obj.money = config.MAX_MONEY
        player_obj.give_money(5000)
        self.assertEqual(player_obj.money, config.MAX_MONEY)

    def test_loss_bonus_progression(self):
        self.assertEqual(economy.loss_bonus(0), 0)
        self.assertEqual(economy.loss_bonus(1), 1400)
        self.assertEqual(economy.loss_bonus(2), 1900)
        self.assertEqual(economy.loss_bonus(3), 2400)
        self.assertEqual(economy.loss_bonus(4), 2900)
        self.assertEqual(economy.loss_bonus(5), 3400)
        self.assertEqual(economy.loss_bonus(9), 3400)

    def test_awards(self):
        players = [
            Player(pid=i, name=f"p{i}", team="t", team_index=0, index=i, money=0)
            for i in range(3)
        ]
        economy.award_win(players)
        self.assertTrue(all(p.money == config.WIN_REWARD for p in players))
        bonus = economy.award_loss(players, 2)
        self.assertEqual(bonus, 1900)
        self.assertTrue(all(p.money == config.WIN_REWARD + bonus for p in players))


class PersistenceTests(unittest.TestCase):
    def test_defuse_kit_removed_when_sides_swap(self):
        match = make_match()
        self.addCleanup(match.close)
        defender = player(match, 1)
        defender.has_defuse_kit = True
        match._start_round(config.SIDE_SWAP_AFTER + 1)
        self.assertEqual(defender.side, config.ATTACK)
        self.assertFalse(defender.has_defuse_kit)

    def test_weapon_and_armor_survive_spawn(self):
        player_obj = Player(pid=0, name="x", team="t", team_index=0, index=0)
        player_obj.set_weapon("ak47")
        player_obj.armor = 100
        player_obj.spawn_at((100, 100))
        self.assertEqual(player_obj.weapon_key, "ak47")
        self.assertEqual(player_obj.armor, 100)
        self.assertEqual(player_obj.ammo, WEAPONS["ak47"].mag)
        self.assertEqual(player_obj.hp, config.PLAYER_HP)

    def test_strip_gear_on_death(self):
        player_obj = Player(pid=0, name="x", team="t", team_index=0, index=0)
        player_obj.set_weapon("awp")
        player_obj.armor = 100
        player_obj.grenades = {"he": 1, "smoke": 1, "flash": 1}
        player_obj.strip_gear()
        self.assertEqual(player_obj.weapon_key, "glock")
        self.assertEqual(player_obj.armor, 0)
        self.assertEqual(player_obj.grenades, {"he": 0, "smoke": 0, "flash": 0})


if __name__ == "__main__":
    unittest.main()
