import unittest

from engine import bot_api as api
from engine.match import Match
from tests.helpers import IdleBot, make_match, make_spec, player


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

    def test_distance_direction_angle(self):
        self.assertAlmostEqual(api.dist((0, 0), (3, 4)), 5.0)
        self.assertEqual(api.direction((0, 0), (0, 0)), (0.0, 0.0))
        self.assertAlmostEqual(api.direction((0, 0), (10, 0))[0], 1.0)
        self.assertGreater(api.angle_between(0.0, 1.0), 0.0)
        self.assertAlmostEqual(api.lerp(0, 10, 0.5), 5.0)
        self.assertEqual(api.lerp(0, 10, 2.0), 10.0)


class PathfindingTests(StateFixture):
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
