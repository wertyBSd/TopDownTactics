import unittest

from engine import bot_api, combat, config, physics
from engine import round as round_rules
from engine.entities import FireZone
from engine.map import Door, GameMap, Ladder, Site
from engine.match import Match
from tests.helpers import make_spec, put


def elevation_map(with_door=False):
    levels = [[0] * 40 for _ in range(24)]
    for row in (3, 4):
        for column in (8, 9):
            levels[row][column] = 1
    doors = [Door("landing", 8, 3)] if with_door else []
    return GameMap(levels=levels, ladders=[Ladder("stairs", (7, 3), (8, 3))], doors=doors)


class ElevationMovementTests(unittest.TestCase):
    def setUp(self):
        self.match = Match(make_spec("alpha"), make_spec("beta"), team_size=1, game_map=elevation_map())
        self.addCleanup(self.match.close)
        self.player = self.match.players[0]
        put(self.player, 240, 112)

    def test_walking_cannot_cross_height_boundary(self):
        put(self.player, 272, 112)
        self.player.level = 1
        for _ in range(6):
            physics.move_player(self.player, self.match.map, (-1, 0), config.TICK_DT)
        self.assertEqual(self.player.level, 1)
        self.assertTrue(self.match.map.walkable_circle(*self.player.pos, config.PLAYER_RADIUS, 1))
        self.assertEqual(self.match.map.level_at(*self.player.pos), 1)

    def test_lower_level_passes_beneath_balcony(self):
        for _ in range(18):
            physics.move_player(self.player, self.match.map, (1, 0), config.TICK_DT)
        self.assertGreater(self.player.x, 272)
        self.assertEqual(self.player.level, 0)
        self.assertTrue(self.match.map.walkable_circle(*self.player.pos, config.PLAYER_RADIUS, 0))

    def test_explicit_ladder_moves_both_directions_and_cancels_plant(self):
        self.player.is_planting = True
        self.player.plant_progress = 1.0
        self.player.last_action = {"move": (1, 0), "plant": True}
        self.match._apply_action(self.player, {"climb": "stairs"}, config.TICK_DT)
        self.assertEqual((self.player.pos, self.player.level), ((272.0, 112.0), 1))
        self.assertFalse(self.player.is_planting)
        self.assertEqual(self.player.plant_progress, 0)
        self.assertEqual(self.player.last_action, {})
        self.match._apply_action(self.player, {"climb": "stairs"}, config.TICK_DT)
        self.assertEqual((self.player.pos, self.player.level), ((240.0, 112.0), 0))

    def test_climb_requires_landing_proximity_and_an_unblocked_exit(self):
        put(self.player, 208, 112)
        self.assertFalse(self.match._climb_ladder(self.player, "stairs"))
        self.assertFalse(self.match._climb_ladder(self.player, "missing"))
        game_map = elevation_map(with_door=True)
        game_map.set_door_state(game_map.doors[0], "closed")
        self.match.map = game_map
        put(self.player, 240, 112)
        self.assertFalse(self.match._climb_ladder(self.player, "stairs"))
        self.assertEqual((self.player.pos, self.player.level), ((240.0, 112.0), 0))

    def test_climb_interrupts_defuse(self):
        self.player.is_defusing = True
        self.player.defuse_progress = 1.0
        self.match.bomb.defuse_progress = 1.0
        self.match._apply_action(self.player, {"climb": "stairs"}, config.TICK_DT)
        self.assertFalse(self.player.is_defusing)
        self.assertEqual(self.player.defuse_progress, 0)
        self.assertEqual(self.match.bomb.defuse_progress, 0)

    def test_climb_cannot_enter_fire_on_either_level(self):
        self.match.fires.append(FireZone(272, 112, 6, 10, 0, 0, config.ATTACK))
        self.assertFalse(self.match._climb_ladder(self.player, "stairs"))
        self.assertEqual(self.player.level, 0)

    def test_door_interaction_requires_its_level(self):
        game_map = elevation_map(with_door=True)
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1, game_map=game_map,
                      honest_info=False)
        self.addCleanup(match.close)
        player = match.players[0]
        put(player, 272, 112)
        player.level = 1
        self.assertFalse(match._act_on_door(player, "landing", "breach"))
        self.assertEqual(match.state_builder.build(player)["doors"][0]["level"], 0)
        player.level = 0
        self.assertTrue(match._act_on_door(player, "landing", "breach"))

    def test_observation_tracks_level_without_blocking_visibility(self):
        state = self.match.state_builder.build(self.player)
        initial_revision = state["map_revision"]
        self.assertEqual(state["me"]["level"], 0)
        self.assertEqual(state["ladders"][0]["id"], "stairs")
        self.match._apply_action(self.player, {"climb": "stairs"}, config.TICK_DT)
        enemy = self.match.teams[1].players[0]
        put(enemy, *self.player.pos)
        state = self.match.state_builder.build(self.player)
        self.assertEqual(state["me"]["level"], 1)
        self.assertEqual(state["enemies"][0]["level"], 0)
        self.assertGreater(state["map_revision"], initial_revision)
        self.assertEqual(state["nav"][3][7], 0)
        self.assertEqual(state["nav_ground"][3][7], 1)
        self.assertFalse(bot_api.walk_clear(state, self.player.pos, (240, 112),
                                            bot_api.PATH_CLEARANCE))
        self.assertTrue(bot_api.has_los(state, self.player.pos, (240, 112)))

    def test_navigator_reaches_both_overlapping_levels(self):
        navigator = bot_api.Navigator()
        for target, level in (((272, 112), 1), ((272, 112), 0)):
            for _ in range(120):
                state = self.match.state_builder.build(self.player)
                action = navigator.action(state, target, level)
                self.assertIsNotNone(action)
                self.match._apply_action(self.player, action, config.TICK_DT)
                if self.player.level == level and abs(self.player.x - target[0]) < 16:
                    break
            else:
                self.fail(f"Не достигнут уровень {level}")

    def test_navigator_reports_unreachable_upper_floor(self):
        state = self.match.state_builder.build(self.player)
        self.assertIsNone(bot_api.Navigator().action(state, (208, 112), 1))
        self.assertIsNone(bot_api.Navigator().action(state, (257, 112), 1))

    def test_layer_route_can_use_two_ladders(self):
        state = {
            "nav_ground": [[1] * 5 for _ in range(3)],
            "nav": [[1] * 5 for _ in range(3)],
            "levels": [[0] * 5, [0, 1, 0, 1, 0], [0] * 5],
            "ladders": [
                {"id": "first", "lower": (1, 0), "upper": (1, 1)},
                {"id": "second", "lower": (3, 0), "upper": (3, 1)},
            ],
            "map": {"tile": 32, "width": 160, "height": 96},
            "me": {"pos": (48, 48), "level": 1},
        }
        route = bot_api._level_route(state, (48, 48), (112, 48), 1)
        self.assertEqual([edge[2] for edge in route if edge[2] is not None],
                         ["first", "second"])
        state["sites"] = [{"name": "other", "pos": (112, 48), "level": 1}]
        self.assertEqual(bot_api.unreachable_sites(state), [])

    def test_navigator_replans_when_landing_is_blocked(self):
        state = self.match.state_builder.build(self.player)
        navigator = bot_api.Navigator()
        self.assertEqual(navigator.action(state, (272, 112), 1), {"climb": "stairs"})
        state["nav_ground"][3][8] = 0
        state["map_revision"] += 1
        self.assertIsNone(navigator.action(state, (272, 112), 1))

    def test_site_reachability_accounts_for_ladders(self):
        state = self.match.state_builder.build(self.player)
        site = {"name": "high", "pos": (272, 112), "radius": 20, "level": 1}
        state["sites"] = [site]
        self.assertEqual(bot_api.unreachable_sites(state), [])
        state["nav_ground"][3][8] = 0
        self.assertEqual(bot_api.unreachable_sites(state), [site])

    def test_melee_cannot_hit_enemy_on_another_floor(self):
        enemy = self.match.teams[1].players[0]
        put(self.player, 272, 112)
        put(enemy, 272, 112)
        self.player.level = 1
        before = enemy.hp
        state = self.match.state_builder.build(self.player)
        self.assertFalse(bot_api.in_knife_range(state))
        state["enemies"].append({"pos": (278, 112), "level": 1})
        self.assertTrue(bot_api.in_knife_range(state))
        combat.melee_attack(self.match, self.player)
        self.assertEqual(enemy.hp, before)
        enemy.level = 1
        self.player.fire_timer = 0
        combat.melee_attack(self.match, self.player)
        self.assertLess(enemy.hp, before)

    def test_weapons_can_only_be_picked_up_on_same_floor(self):
        put(self.player, 272, 112)
        self.player.level = 1
        self.assertTrue(self.match.drop_weapon(self.player))
        weapon = self.match.dropped_weapons[0]
        self.player.level = 0
        self.assertFalse(self.match.pickup_weapon(self.player, weapon.id))
        observed = self.match.state_builder.build(self.player)["ground_weapons"]
        self.assertEqual(observed[0]["level"], 1)
        self.player.level = 1
        self.assertTrue(self.match.pickup_weapon(self.player, weapon.id))

    def test_explosion_and_fire_affect_opposite_floor(self):
        enemy = self.match.teams[1].players[0]
        put(self.player, 272, 112)
        put(enemy, 272, 112)
        self.player.level = 1
        combat.explode_he(self.match, *self.player.pos, self.player)
        self.assertLess(enemy.hp, config.PLAYER_HP)
        before = enemy.hp
        self.match.fires.append(FireZone(272, 112, 16, 10, 0,
                                         self.player.pid, self.player.side))
        combat.update_grenades(self.match, config.TICK_DT)
        self.assertLess(enemy.hp, before)

    def test_bomb_pickup_plant_and_defuse_require_matching_floor(self):
        attacker = self.player
        defender = self.match.teams[1].players[0]
        put(attacker, 272, 112)
        put(defender, 272, 112)
        attacker.level = 1
        self.match.drop_bomb(attacker)
        attacker.level = 0
        self.match._pickup_bomb()
        self.assertEqual(self.match.bomb.state, "dropped")
        attacker.level = 1
        self.match._pickup_bomb()
        self.assertTrue(attacker.has_bomb)
        self.match.active_sites = [Site("A", 272, 112, 40, 1)]
        attacker.level = 0
        round_rules.update_plant(self.match, attacker, True, 1)
        self.assertEqual(attacker.plant_progress, 0)
        attacker.level = 1
        round_rules.update_plant(self.match, attacker, True, config.PLANT_TIME)
        self.assertEqual(self.match.bomb.level, 1)
        round_rules.update_defuse(self.match, defender, True, 1)
        self.assertEqual(self.match.bomb.defuse_progress, 0)
        defender.level = 1
        round_rules.update_defuse(self.match, defender, True, 1)
        self.assertGreater(self.match.bomb.defuse_progress, 0)
        state = self.match.state_builder.build(defender)
        self.assertEqual(state["bomb"]["level"], 1)

    def test_hostage_pickup_and_rescue_require_matching_floor(self):
        game_map = elevation_map()
        for row in (18, 19):
            for column in (1, 2):
                game_map.levels[row][column] = 1
        game_map.sites = [Site("A", 272, 112, 40, 1)]
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      game_map=game_map, mode="hostage")
        self.addCleanup(match.close)
        defender = match.teams[1].players[0]
        put(defender, 272, 112)
        self.assertFalse(match._pickup_hostage(defender))
        defender.level = 1
        self.assertTrue(match._pickup_hostage(defender))
        self.assertEqual(match.state_builder.build(defender)["hostage"]["level"], 1)
        put(defender, *game_map.defense_spawns[0])
        match._update_hostage()
        self.assertFalse(match.hostage.rescued)
        defender.level = 0
        match._update_hostage()
        self.assertTrue(match.hostage.rescued)

    def test_vip_extraction_requires_site_floor(self):
        game_map = elevation_map()
        game_map.sites = [Site("A", 272, 112, 40, 1)]
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      game_map=game_map, mode="vip")
        self.addCleanup(match.close)
        vip = match.player_by_id(match.vip_id)
        put(vip, 272, 112)
        self.assertIsNone(round_rules.resolve_winner(match, match.round_state))
        vip.level = 1
        self.assertEqual(round_rules.resolve_winner(match, match.round_state),
                         (config.ATTACK, "vip_extracted"))

    def test_spawn_uses_surface_level_and_rejects_height_boundary(self):
        game_map = elevation_map()
        game_map.attack_spawns = [(272, 112)]
        game_map.attack_spawn_levels = [1]
        game_map.defense_spawns = [(57.6, 611.2)]
        game_map._validate_spawns()
        match = Match(make_spec("high"), make_spec("low"), team_size=1, game_map=game_map)
        self.addCleanup(match.close)
        high_player = next(player for player in match.players if player.side == config.ATTACK)
        self.assertEqual(high_player.level, 1)
        game_map.attack_spawns = [(255, 112)]
        with self.assertRaises(ValueError):
            game_map._validate_spawns()

    def test_teammate_separation_does_not_push_across_levels(self):
        teammate = self.match.teams[0].players[0]
        other = self.match.teams[1].players[0]
        other.team_index = teammate.team_index
        put(other, 241, 112)
        other.level = 1
        self.assertFalse(physics.separate_teammates([teammate, other], self.match.map, 1))


if __name__ == "__main__":
    unittest.main()
