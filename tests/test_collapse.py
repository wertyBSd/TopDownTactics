import unittest
from unittest.mock import patch

from engine import bot_api, combat, config
from engine.map import Cover, GameMap, Ladder
from engine.match import Match
from tests.helpers import make_spec, put


def collapse_map(elevated=False):
    levels = [[0] * 40 for _ in range(24)]
    if elevated:
        levels[2][22] = levels[2][23] = 1
    return GameMap(covers=[Cover("support", 21, 2, "support", ((22, 2),))], levels=levels)


class CollapseTests(unittest.TestCase):
    def test_destroyed_support_crushes_both_floors_and_relocates_drops(self):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=2,
                      game_map=collapse_map(elevated=True))
        self.addCleanup(match.close)
        actor, ally = match.teams[0].players
        enemy = match.teams[1].players[0]
        put(actor, 650, 80, 0)
        put(ally, 720, 80)
        put(enemy, 720, 80)
        enemy.level = 1
        ally.armor = 100
        for player in match.players:
            player.has_bomb = False
        ally.has_bomb = True
        match.bomb.reset(ally.pid, ally.pos, ally.level)
        support = match.map.covers[0]
        with patch.object(match.rng, "uniform", return_value=0):
            for _ in range(10):
                actor.fire_timer = 0
                combat.fire_weapon(match, actor)
                if support.broken:
                    break
        self.assertTrue(support.broken)
        self.assertFalse(ally.alive)
        self.assertFalse(enemy.alive)
        self.assertIn((22, 2), match.map.rubble_cells)
        self.assertFalse(match.map.walkable_circle(720, 80))
        self.assertEqual(match.bomb.state, "dropped")
        self.assertEqual(match.bomb.level, 0)
        self.assertTrue(match.map.walkable_circle(*match.bomb.pos, config.PLAYER_RADIUS, 0))
        self.assertEqual({item.level for item in match.dropped_weapons}, {0, 1})
        for item in match.dropped_weapons:
            self.assertTrue(match.map.walkable_circle(*item.pos, config.PLAYER_RADIUS, item.level))

    def test_rubble_updates_only_observed_navigation_and_resets(self):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      game_map=collapse_map())
        self.addCleanup(match.close)
        actor = match.players[0]
        put(actor, 650, 80, 0)
        state = match.state_builder.build(actor)
        self.assertEqual(state["nav"][2][22], 1)
        revision = state["map_revision"]
        actor.blind = 1
        combat.destroy_cover(match, match.map.covers[0], actor)
        state = match.state_builder.build(actor)
        self.assertEqual(state["rubble"], [])
        self.assertEqual(state["nav"][2][22], 1)
        self.assertEqual(state["map_revision"], revision)
        actor.blind = 0
        state = match.state_builder.build(actor)
        self.assertEqual(state["rubble"], [{"cell": (22, 2)}])
        self.assertEqual(state["nav"][2][22], 0)
        self.assertGreater(state["map_revision"], revision)
        self.assertFalse(match.map.los_clear((710, 80), (750, 80)))
        match._start_round(2)
        self.assertEqual(match.map.rubble_cells, set())
        self.assertEqual(match.state_builder.build(actor)["rubble"], [])

    def test_hostage_is_relocated_from_rubble(self):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      game_map=collapse_map(), mode="hostage")
        self.addCleanup(match.close)
        match.hostage.x, match.hostage.y = 720, 80
        combat.destroy_cover(match, match.map.covers[0], match.players[0])
        self.assertFalse(match.hostage.rescued)
        self.assertTrue(match.map.walkable_circle(*match.hostage.pos, config.PLAYER_RADIUS, 0))
        self.assertNotEqual(match.hostage.pos, (720, 80))

    def test_carried_hostage_is_relocated_after_carrier_is_crushed(self):
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      game_map=collapse_map(), mode="hostage")
        self.addCleanup(match.close)
        carrier = match.teams[1].players[0]
        put(carrier, 720, 80)
        match.hostage.carrier = carrier.pid
        combat.destroy_cover(match, match.map.covers[0], match.players[0])
        self.assertFalse(carrier.alive)
        self.assertIsNone(match.hostage.carrier)
        self.assertTrue(match.map.walkable_circle(*match.hostage.pos, config.PLAYER_RADIUS, 0))

    def test_collapse_cannot_overlap_plant_zone_or_remove_last_upper_floor(self):
        with self.assertRaises(ValueError):
            GameMap(covers=[Cover("bad", 21, 2, "support", ((6, 5),))])
        levels = [[0] * 40 for _ in range(24)]
        levels[2][22] = 1
        with self.assertRaises(ValueError):
            GameMap(levels=levels, covers=[Cover("bad", 21, 2, "support", ((22, 2),))])

    def test_collapse_blocks_ladder_and_navigation(self):
        levels = [[0] * 40 for _ in range(24)]
        levels[2][23] = 1
        game_map = GameMap(levels=levels, ladders=[Ladder("stairs", (22, 2), (23, 2))],
                           covers=[Cover("support", 21, 2, "support", ((22, 2),))])
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      game_map=game_map, honest_info=False)
        self.addCleanup(match.close)
        actor = match.players[0]
        put(actor, 656, 80)
        state = match.state_builder.build(actor)
        navigator = bot_api.Navigator()
        self.assertIsNotNone(navigator.action(state, (752, 80), 1))
        combat.destroy_cover(match, game_map.covers[0], actor)
        state = match.state_builder.build(actor)
        self.assertIsNone(navigator.action(state, (752, 80), 1))
        put(actor, 752, 80)
        actor.level = 1
        self.assertFalse(match._climb_ladder(actor, "stairs"))


if __name__ == "__main__":
    unittest.main()
