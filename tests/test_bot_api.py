import copy
import math
import unittest

from bots import greedy_bot, random_bot, rusher_bot, sniper_bot, tactical_bot, template_bot, turtle_bot
from engine import bot_api as api
from engine.match import Match
from engine.weapons import WEAPONS, current_spread
from tests.helpers import IdleBot, make_match, make_spec, player, put


class StateFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.match = Match(make_spec("alpha", IdleBot), make_spec("beta", IdleBot),
                          team_size=1, seed=7)
        cls.state = cls.match.state_builder.build(player(cls.match, 0))

    @classmethod
    def tearDownClass(cls):
        cls.match.close()


class StaticStateTests(StateFixture):
    def test_static_sections(self):
        self.assertIn("nav", self.state)
        self.assertIn("walls", self.state)
        self.assertTrue(self.state["walls"])
        self.assertIn("sites", self.state)
        self.assertIn("map", self.state)
        self.assertEqual(len(self.state["sites"]), 2)
        self.assertIn("shop", self.state)
        self.assertIn("armor", self.state["shop"])
        self.assertIn("ak47", self.state["shop"])
        self.assertIn("weapons", self.state)
        self.assertIn("me", self.state)
        self.assertIn("round", self.state)
        self.assertIn("bomb", self.state)
        self.assertIn("seed", self.state)

    def test_los_helpers(self):
        self.assertTrue(api.has_los(self.state, (1008, 144), (1072, 144)))
        self.assertFalse(api.has_los(self.state, (368, 368), (464, 368)))

    def test_spawn_is_provided(self):
        self.assertIn("spawn", self.state)
        spawn = api.spawn_pos(self.state)
        self.assertIsNotNone(spawn)
        self.assertTrue(api.point_walkable(self.state, spawn))
        self.assertTrue(self.state["round"]["phase"])

    def test_smoke_blocks_los_in_api(self):
        blocked = dict(self.state)
        blocked["smokes"] = [(1040.0, 144.0, 85.0)]
        self.assertFalse(api.has_los(blocked, (1008, 144), (1072, 144)))

    def test_point_walkable(self):
        self.assertTrue(api.point_walkable(self.state, (1040, 144)))
        self.assertFalse(api.point_walkable(self.state, (16, 16)))
        self.assertFalse(api.point_walkable(self.state, (-20, 400)))
        self.assertFalse(api.point_walkable(self.state, (400, 200)))

    def test_point_walkable_preserves_wall_tangency_and_corner_clearance(self):
        state = {"map": {"width": 300, "height": 300},
                 "walls": [{"x": 100, "y": 100, "w": 10, "h": 10}]}
        self.assertTrue(api.point_walkable(state, (90, 105), 10))
        self.assertFalse(api.point_walkable(state, (90.01, 105), 10))
        self.assertTrue(api.point_walkable(state, (94, 92), 10))
        self.assertFalse(api.point_walkable(state, (94.01, 92), 10))

    def test_walk_clear(self):
        self.assertTrue(api.walk_clear(self.state, (1008, 144), (1072, 144)))
        self.assertFalse(api.walk_clear(self.state, (368, 368), (464, 368)))

    def test_site_and_round_accessors(self):
        self.assertIsNotNone(api.site_pos(self.state, "A"))
        self.assertEqual(len(api.sites(self.state)), 2)
        self.assertGreater(api.round_time_left(self.state), 0.0)
        self.assertIsInstance(api.is_attacker(self.state), bool)
        self.assertEqual(api.my_team(self.state), "alpha")
        self.assertIsInstance(api.ammo_ratio(self.state), float)

    def test_active_site_helpers_and_builtin_bots(self):
        state = copy.deepcopy(self.state)
        first, second = state["sites"]
        first["active"] = second["active"] = False
        state["sites"].append({"name": "C", "pos": second["pos"],
                               "radius": second["radius"], "active": True})
        state["me"]["side"] = "attack"
        state["me"]["has_bomb"] = True
        state["enemies"] = []
        state["me"]["pos"] = first["pos"]
        self.assertIsNone(api.in_active_site(state))
        for module in (random_bot, rusher_bot, sniper_bot, tactical_bot, template_bot, turtle_bot):
            with self.subTest(bot=module.__name__):
                bot = module.Bot()
                bot.setup({"seed": 3, "index": 0})
                bot.on_round_start(state)
                self.assertEqual(bot.site_name, "C")
                self.assertFalse(bot.update(state).get("plant", False))
                state["me"]["pos"] = second["pos"]
                self.assertEqual(api.in_active_site(state)["name"], "C")
                self.assertTrue(bot.update(state).get("plant", False))
                state["me"]["pos"] = first["pos"]
        state["sites"] = [{"name": "A", "pos": first["pos"], "radius": first["radius"]}]
        self.assertEqual(api.in_active_site(state)["name"], "A")

    def test_baseline_bots_pursue_or_hold_and_plant(self):
        state = copy.deepcopy(self.state)
        state["me"]["has_bomb"] = True
        state["me"]["side"] = "attack"
        state["enemies"] = [{"pos": (700, 400)}]
        greedy, turtle = greedy_bot.Bot(), turtle_bot.Bot()
        turtle.setup({"index": 0})
        greedy.on_round_start(state)
        turtle.on_round_start(state)
        self.assertIn("move", greedy.update(state))
        self.assertNotIn("move", turtle.update(state))
        self.assertTrue(turtle.update(state)["shoot"])
        state["enemies"] = []
        state["sites"][0]["active"] = False
        state["sites"][1]["active"] = True
        state["me"]["pos"] = state["sites"][1]["pos"]
        for bot in (greedy, turtle):
            bot.on_round_start(state)
            self.assertTrue(bot.update(state)["plant"])

    def test_distance_direction_angle(self):
        self.assertAlmostEqual(api.dist((0, 0), (3, 4)), 5.0)
        self.assertEqual(api.direction((0, 0), (0, 0)), (0.0, 0.0))
        self.assertAlmostEqual(api.direction((0, 0), (10, 0))[0], 1.0)
        self.assertGreater(api.angle_between(0.0, 1.0), 0.0)
        self.assertAlmostEqual(api.lerp(0, 10, 0.5), 5.0)
        self.assertEqual(api.lerp(0, 10, 2.0), 10.0)


class PathfindingTests(StateFixture):
    def test_unreachable_goal_returns_only_reachable_partial_path(self):
        state = {
            "nav": [[1, 1, 0, 1, 1] for _ in range(3)],
            "walls": [{"x": 64, "y": 0, "w": 32, "h": 96}],
            "map": {"width": 160, "height": 96, "tile": 32},
            "me": {"pos": (16, 48)},
            "sites": [{"name": "A", "pos": (48, 48)},
                      {"name": "B", "pos": (112, 48)}],
        }
        goal = (112, 48)
        for smooth in (False, True):
            path = api.find_path(state, (16, 48), goal, smooth=smooth)
            self.assertEqual(path, [(48.0, 48.0)])
            self.assertNotEqual(path[-1], goal)
        self.assertEqual([site["name"] for site in api.unreachable_sites(state)], ["B"])
        state["me"]["pos"] = (48, 48)
        self.assertEqual(api.find_path(state, (48, 48), goal), [])
        self.assertEqual(api.Navigator().direction(state, goal), (0.0, 0.0))
        blocked_goal = (80, 48)
        path = api.find_path(state, (16, 48), blocked_goal, smooth=False)
        self.assertNotIn(blocked_goal, path)

    def test_path_to_site(self):
        start = api.my_pos(self.state)
        goal = api.site_pos(self.state, "A")
        path = api.find_path(self.state, start, goal)
        self.assertTrue(path)
        self.assertEqual(path[-1], goal)
        self.assertGreater(len(path), 1)

    def test_path_between_sites(self):
        a = api.site_pos(self.state, "A")
        b = api.site_pos(self.state, "B")
        path = api.find_path(self.state, a, b)
        self.assertTrue(path)
        self.assertEqual(path[-1], b)

    def test_same_cell_returns_goal(self):
        path = api.find_path(self.state, (1040, 144), (1040, 144))
        self.assertEqual(path, [(1040, 144)])

    def test_unsmoothed_path_is_cell_centred(self):
        start = api.my_pos(self.state)
        goal = api.site_pos(self.state, "A")
        path = api.find_path(self.state, start, goal, smooth=False)
        tile = self.state["map"]["tile"]
        for point in path[:-1]:
            self.assertAlmostEqual((point[0] / tile) % 1, 0.5)
            self.assertAlmostEqual((point[1] / tile) % 1, 0.5)

    def test_navigator_moves_toward_goal(self):
        nav = api.Navigator()
        goal = api.site_pos(self.state, "A")
        direction = nav.direction(self.state, goal)
        self.assertTrue(direction[0] or direction[1])
        self.assertLessEqual(abs(direction[0]) + abs(direction[1]), 1.5)
        self.assertTrue(nav.path)

    def test_navigator_stops_when_arrived(self):
        goal = api.site_pos(self.state, "A")
        saved = self.state["me"]["pos"]
        try:
            self.state["me"]["pos"] = goal
            direction = api.Navigator().direction(self.state, goal)
            self.assertEqual(direction, (0.0, 0.0))
        finally:
            self.state["me"]["pos"] = saved


class SpreadAndAimTests(StateFixture):
    def test_state_exposes_spread_model(self):
        self.assertIn("spread_rules", self.state)
        self.assertIn("combat", self.state)
        self.assertEqual(self.state["spread_rules"]["move_mult"], 1.55)
        self.assertAlmostEqual(self.state["me"]["spread_deg"],
                               WEAPONS["glock"].spread)

    def test_spread_depends_on_movement_and_blindness(self):
        weapon = WEAPONS["ak47"]
        self.assertAlmostEqual(current_spread(weapon, False, 0.0), weapon.spread)
        self.assertAlmostEqual(current_spread(weapon, True, 0.0),
                               weapon.spread * 1.55)
        self.assertAlmostEqual(current_spread(weapon, False, 1.0),
                               weapon.spread + 12.0)

    def test_cone_radius_grows_with_distance(self):
        near = api.cone_radius_px(self.state, 100.0)
        far = api.cone_radius_px(self.state, 400.0)
        self.assertGreater(far, near)
        self.assertGreater(near, 0.0)

    def test_hit_probability_falls_with_distance(self):
        near = api.hit_probability(self.state, 100.0)
        far = api.hit_probability(self.state, 900.0)
        self.assertGreater(near, far)
        self.assertGreaterEqual(near, 0.0)
        self.assertLessEqual(near, 1.0)

    def test_aim_wall_finds_wall_ahead(self):
        saved_pos = self.state["me"]["pos"]
        saved_angle = self.state["me"]["angle"]
        try:
            self.state["me"]["pos"] = (380.0, 368.0)
            self.state["me"]["angle"] = 0.0
            wall = api.aim_wall(self.state)
            self.assertIsNotNone(wall)
            self.assertLess(wall["distance"], 10.0)
            self.assertFalse(wall["penetrable"])
            self.assertTrue(api.aim_blocked(self.state, (420.0, 368.0)))
        finally:
            self.state["me"]["pos"] = saved_pos
            self.state["me"]["angle"] = saved_angle

    def test_hit_chance_uses_current_aim(self):
        saved_pos = self.state["me"]["pos"]
        saved_angle = self.state["me"]["angle"]
        try:
            self.state["me"]["pos"] = (1000.0, 144.0)
            self.state["me"]["angle"] = 0.0
            aligned = api.hit_chance(self.state, (1240.0, 144.0))
            self.state["me"]["angle"] = math.pi
            opposite = api.hit_chance(self.state, (1240.0, 144.0))
            self.assertGreater(aligned, 0.0)
            self.assertEqual(opposite, 0.0)
        finally:
            self.state["me"]["pos"] = saved_pos
            self.state["me"]["angle"] = saved_angle


class ProximityAndKnifeTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(team_size=1, seed=9)
        self.me = player(self.match, 0)
        self.enemy = player(self.match, 1)

    def tearDown(self):
        self.match.close()

    def test_enemy_in_point_blank_is_seen_outside_fov(self):
        put(self.me, 1040.0, 144.0, angle=math.pi)  # смотрит на запад
        put(self.enemy, 1080.0, 144.0)              # враг на востоке
        state = self.match.state_builder.build(self.me)
        found = [e for e in state["enemies"] if e["id"] == self.enemy.pid]
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["proximity"])
        self.assertEqual(api.nearby_enemies(state)[0]["id"], self.enemy.pid)

    def test_point_blank_enemy_behind_wall_is_not_seen(self):
        put(self.me, 368.0, 368.0, angle=0.0)
        put(self.enemy, 400.0, 368.0)  # внутри стены — туда не поставить
        state = self.match.state_builder.build(self.me)
        self.assertFalse(any(e["id"] == self.enemy.pid for e in state["enemies"]))

    def test_out_of_ammo_and_knife_helpers(self):
        state = self.match.state_builder.build(self.me)
        self.assertIn("out_of_ammo", state["me"])
        self.assertIn("knife", state["combat"])
        self.assertEqual(state["combat"]["knife"]["range"], 46.0)
        self.assertFalse(api.out_of_ammo(state))
        put(self.me, 1008.0, 144.0, angle=0.0)
        put(self.enemy, 1044.0, 144.0)
        state = self.match.state_builder.build(self.me)
        self.assertTrue(api.in_knife_range(state, self.enemy.pos))
        self.assertFalse(api.in_knife_range(state, (1200.0, 144.0)))
        self.assertTrue(api.knife_ready(state))


class EconomyHelpersTests(unittest.TestCase):
    def setUp(self):
        self.state = {
            "me": {"money": 4000, "armor": 0, "grenades": {"he": 0, "smoke": 0, "flash": 0},
                   "ammo": 10, "mag": 20, "reloading": False, "reserve": 50,
                   "pos": (100.0, 100.0)},
            "shop": {"armor": 650, "ak47": 2700, "awp": 4750, "he": 300,
                     "smoke": 300, "flash": 200},
        }

    def test_can_afford(self):
        self.assertTrue(api.can_afford(self.state, "ak47"))
        self.assertFalse(api.can_afford(self.state, "awp"))
        self.assertEqual(api.affordable(self.state, ["awp", "ak47", "he"]),
                         ["ak47", "he"])

    def test_plan_buy_greedy(self):
        plan = api.plan_buy(self.state, ["ak47", "armor", "awp", "he"])
        self.assertEqual(plan, ["ak47", "armor", "he"])

    def test_plan_purchase_skips_owned(self):
        self.state["me"]["armor"] = 100
        self.state["me"]["grenades"]["he"] = 1
        plan = api.plan_purchase(self.state, ["armor", "he", "ak47"])
        self.assertEqual(plan, ["ak47"])

    def test_plan_purchase_respects_defuse_kit_restrictions(self):
        self.state["shop"]["defuse_kit"] = 400
        self.state["me"]["side"] = "attack"
        self.assertEqual(api.plan_purchase(self.state, ["defuse_kit"]), [])
        self.state["me"]["side"] = "defense"
        self.assertEqual(api.plan_purchase(self.state, ["defuse_kit", "defuse_kit"]),
                         ["defuse_kit"])
        self.state["me"]["has_defuse_kit"] = True
        self.assertEqual(api.plan_purchase(self.state, ["defuse_kit"]), [])

    def test_plan_purchase_does_not_repeat_owned_or_planned_equipment(self):
        self.state["shop"]["helmet"] = 350
        self.assertEqual(api.plan_purchase(self.state, ["helmet", "helmet", "he", "he"]),
                         ["helmet", "he"])
        self.state["me"]["has_helmet"] = True
        self.assertEqual(api.plan_purchase(self.state, ["helmet"]), [])

    def test_plan_purchase_respects_grenade_capacity(self):
        self.state["me"]["grenades"]["other"] = 3
        self.state["rules"] = {"grenade_limit": 4}
        self.assertEqual(api.plan_purchase(self.state, ["he", "smoke"]), ["he"])

    def test_plan_purchase_limits_new_decoy(self):
        self.state["shop"]["decoy"] = 50
        self.assertEqual(api.plan_purchase(self.state, ["decoy", "decoy"]), ["decoy"])
        self.state["me"]["grenades"]["other"] = 4
        self.assertEqual(api.plan_purchase(self.state, ["decoy"]), [])

    def test_plan_purchase_respects_incendiary_side_and_slot(self):
        self.state["me"]["money"] = 2000
        self.state["me"]["side"] = "attack"
        self.state["shop"].update({"molotov": 400, "incendiary": 600})
        self.assertEqual(api.plan_purchase(self.state, ["incendiary", "molotov", "molotov"]),
                         ["molotov"])
        self.state["me"]["side"] = "defense"
        self.state["me"]["grenades"]["molotov"] = 1
        self.assertEqual(api.plan_purchase(self.state, ["incendiary"]), [])

    def test_expected_ttk_accounts_for_misses_and_instant_first_shot(self):
        self.assertAlmostEqual(api.expected_ttk(25, 600, 100, 1.0), 0.3)
        self.assertAlmostEqual(api.expected_ttk(25, 600, 100, 0.5), 0.7)
        self.assertTrue(math.isinf(api.expected_ttk(25, 600, 100, 0.0)))
        self.assertTrue(math.isinf(api.expected_ttk(1e-308, 600, 1e308, 1.0)))
        self.assertEqual(api.expected_ttk(25, 600, 0, 0), 0)
        with self.assertRaises(ValueError):
            api.expected_ttk(25, 600, 100, 1.1)

    def test_armor_effective_hp_accounts_for_finite_armor_and_penetration(self):
        self.assertAlmostEqual(api.armor_effective_hp(100, 100), 200)
        self.assertAlmostEqual(api.armor_effective_hp(100, 25), 125)
        self.assertAlmostEqual(api.armor_effective_hp(100, 100, 1.0), 100)
        with self.assertRaises(ValueError):
            api.armor_effective_hp(100, -1)

    def test_ammo_helpers(self):
        self.assertAlmostEqual(api.ammo_ratio(self.state), 0.5)
        self.assertFalse(api.needs_reload(self.state))
        self.state["me"]["ammo"] = 0
        self.assertTrue(api.needs_reload(self.state))
        self.state["me"]["reserve"] = 0
        self.assertFalse(api.needs_reload(self.state))

    def test_teammate_helpers_with_empty_team(self):
        self.assertGreater(api.teammate_distance(self.state), 0.0)
        self.assertEqual(api.teammates_alive(self.state), [])
        self.assertIsNone(api.closest_enemy(self.state))
        self.assertEqual(api.known_enemies(self.state), [])


if __name__ == "__main__":
    unittest.main()
