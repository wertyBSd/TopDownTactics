import unittest
from unittest.mock import patch

from engine import bot_api, combat, config, economy
from engine.entities import Player
from engine.weapons import WEAPONS
from tests.helpers import IdleBot, make_match, make_spec, player, put


class PurchaseTests(unittest.TestCase):
    def test_incendiary_purchase_respects_side_and_shared_slot(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        defender = player(match, 1)
        attacker.money = defender.money = 2000
        self.assertFalse(economy.purchase(attacker, "incendiary")[0])
        self.assertFalse(economy.purchase(defender, "molotov")[0])
        self.assertTrue(economy.purchase(attacker, "molotov")[0])
        attacker.side = config.DEFENSE
        self.assertFalse(economy.purchase(attacker, "incendiary")[0])
        self.assertTrue(economy.purchase(defender, "incendiary")[0])

    def test_team_buy_intents_are_shared_before_any_purchase(self):
        class IntentBot(IdleBot):
            def buy_intent(self, state):
                self.during_intent = [entry["intent"] for entry in state["economy"]["players"]]
                return "save" if state["me"]["index"] == 0 else "force"

            def buy(self, state):
                self.team_intents = [entry["intent"] for entry in state["economy"]["players"]]
                self.next_loss_bonus = state["economy"]["next_loss_bonus"]
                return []

        match = make_match(team_size=2, team_a=make_spec("alpha", IntentBot))
        self.addCleanup(match.close)
        for teammate in match.teams[0].players:
            self.assertEqual(teammate.runner.bot.during_intent, [None, None])
            self.assertEqual(teammate.runner.bot.team_intents, ["save", "force"])
            self.assertEqual(teammate.runner.bot.next_loss_bonus, economy.loss_bonus(1))
        other_state = match.state_builder.build(player(match, 1))
        self.assertEqual([entry["intent"] for entry in other_state["economy"]["players"]],
                         [None, None])
        match.teams[0].loss_streak = 2
        match._start_round(2)
        for teammate in match.teams[0].players:
            self.assertEqual(teammate.runner.bot.during_intent, [None, None])
            self.assertEqual(teammate.runner.bot.next_loss_bonus, economy.loss_bonus(3))

    def test_invalid_buy_intent_is_logged_and_not_shared(self):
        class InvalidIntentBot(IdleBot):
            def buy_intent(self, state):
                return "incorrect"

        with patch("engine.match.get_log") as log:
            match = make_match(team_a=make_spec("alpha", InvalidIntentBot))
        self.addCleanup(match.close)
        self.assertFalse(match.finished)
        self.assertIsNone(match.state_builder.build(player(match, 0))
                          ["economy"]["players"][0]["intent"])
        self.assertTrue(any(call.args[1] == "buy_intent" for call in log.return_value.write.call_args_list))

    def test_defuse_time_helper_uses_kit_and_known_progress(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        defender = player(match, 1)
        match.bomb.state = "planted"
        match.bomb.defuse_progress = 1.0
        state = match.state_builder.build(defender)
        self.assertAlmostEqual(bot_api.defuse_time_left(state), 4.0)
        defender.has_defuse_kit = True
        self.assertAlmostEqual(bot_api.defuse_time_left(match.state_builder.build(defender)), 2.0)
        self.assertIsNone(bot_api.defuse_time_left(match.state_builder.build(attacker)))
        match.bomb.state = "defused"
        self.assertIsNone(bot_api.defuse_time_left(match.state_builder.build(defender)))

    def test_grenade_limit_prevents_purchase_without_spending(self):
        match = make_match()
        self.addCleanup(match.close)
        p = player(match, 0)
        p.money = 1000
        p.grenades = {"he": 1, "smoke": 1, "flash": 0, "other": 2}
        self.assertFalse(economy.purchase(p, "flash")[0])
        self.assertEqual(p.money, 1000)
        self.assertEqual(p.grenades["flash"], 0)

    def test_grenades_reduce_speed_and_throw_restores_it(self):
        match = make_match()
        self.addCleanup(match.close)
        p = player(match, 0)
        empty_speed = p.speed
        p.grenades["he"] = 1
        self.assertAlmostEqual(p.speed, empty_speed * (1 - config.GRENADE_SPEED_PENALTY))
        p.reloading = True
        self.assertAlmostEqual(match.state_builder.build(p)["me"]["move_speed"], p.speed * 0.85)
        self.assertTrue(combat.throw_grenade(match, p, "he"))
        self.assertAlmostEqual(p.speed, empty_speed)

    def test_helmet_is_separate_from_armor_and_persists_until_death(self):
        match = make_match()
        self.addCleanup(match.close)
        p = player(match, 0)
        p.money = 1000
        self.assertTrue(economy.purchase(p, "helmet")[0])
        self.assertTrue(p.has_helmet)
        self.assertEqual(p.armor, 0)
        self.assertEqual(p.money, 1000 - config.HELMET_PRICE)
        self.assertFalse(economy.purchase(p, "helmet")[0])
        p.spawn_at((100, 100))
        self.assertTrue(p.has_helmet)
        p.strip_gear()
        self.assertFalse(p.has_helmet)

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


class DroppedWeaponTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(team_size=2)
        self.addCleanup(self.match.close)
        self.owner = player(self.match, 0)
        self.ally = player(self.match, 0, 1)
        self.enemy = player(self.match, 1)
        put(self.owner, 1040, 112)
        put(self.ally, 1052, 112)
        put(self.enemy, 624, 400)
        self.owner.set_weapon("awp")
        self.owner.ammo, self.owner.reserve = 2, 7

    def test_drop_and_ally_pickup_preserve_ammo(self):
        self.match._apply_action(self.owner, {"drop": True}, config.TICK_DT)
        self.assertFalse(self.owner.has_weapon)
        weapon = self.match.dropped_weapons[0]
        self.assertEqual((weapon.weapon_key, weapon.ammo, weapon.reserve), ("awp", 2, 7))
        self.match._apply_action(self.ally, {"pickup": weapon.id}, config.TICK_DT)
        self.assertEqual((self.ally.weapon_key, self.ally.ammo, self.ally.reserve),
                         ("awp", 2, 7))
        self.assertTrue(self.ally.has_weapon)
        self.assertTrue(any(item.weapon_key == "glock" for item in self.match.dropped_weapons))

    def test_death_drops_weapon_and_enemy_can_pick_it_up(self):
        put(self.enemy, 1057, 112)
        combat.apply_damage(self.match, self.owner, 200, self.enemy)
        weapon = self.match.dropped_weapons[0]
        self.assertEqual((weapon.weapon_key, weapon.ammo, weapon.reserve), ("awp", 2, 7))
        self.match._apply_action(self.enemy, {"pickup": True}, config.TICK_DT)
        self.assertEqual((self.enemy.weapon_key, self.enemy.ammo, self.enemy.reserve),
                         ("awp", 2, 7))

    def test_out_of_range_pickup_is_rejected_and_round_clears_floor(self):
        self.match._apply_action(self.owner, {"drop": True}, config.TICK_DT)
        self.match._apply_action(self.enemy, {"pickup": True}, config.TICK_DT)
        self.assertEqual(self.enemy.weapon_key, "glock")
        self.assertEqual(len(self.match.dropped_weapons), 1)
        self.match._start_round(2)
        self.assertEqual(self.match.dropped_weapons, [])
        self.assertTrue(self.owner.has_weapon)

    def test_ground_weapon_is_only_visible_to_observers(self):
        self.match._apply_action(self.owner, {"drop": True}, config.TICK_DT)
        self.enemy.blind = 10.0
        self.assertEqual(self.match.state_builder.build(self.enemy)["ground_weapons"], [])
        self.ally.angle = 3.141592653589793
        self.assertEqual(self.match.state_builder.build(self.ally)["ground_weapons"][0]["weapon"],
                         "awp")

    def test_repeated_swapping_does_not_create_ammo_or_reset_cooldown(self):
        self.owner.fire_timer = 0.3
        self.match._apply_action(self.owner, {"drop": True}, config.TICK_DT)
        weapon_id = self.match.dropped_weapons[0].id
        self.assertEqual(self.owner.ammo, 0)
        self.assertEqual(self.owner.reserve, 0)
        self.assertFalse(self.match.state_builder.build(self.owner)["me"]["has_weapon"])
        self.match._apply_action(self.owner, {"pickup": weapon_id}, config.TICK_DT)
        self.assertEqual((self.owner.ammo, self.owner.reserve), (2, 7))
        self.assertAlmostEqual(self.owner.fire_timer, 0.3)
        self.assertEqual(self.match.dropped_weapons, [])

    def test_wall_blocks_pickup_even_within_reach(self):
        self.match.drop_weapon(self.owner)
        with patch.object(self.match.map, "los_clear", return_value=False):
            self.assertFalse(self.match.pickup_weapon(self.ally, True))
        self.assertEqual(self.ally.weapon_key, "glock")
        self.assertEqual(len(self.match.dropped_weapons), 1)


if __name__ == "__main__":
    unittest.main()
