import math
import unittest
from unittest.mock import patch

from engine import bot_api, combat, config
from engine.map import Cover, Door, GameMap, TILE
from engine.match import Match
from tests.helpers import make_match, make_spec, player, put
from ui.renderer import ray_end


class DoorTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match()
        self.addCleanup(self.match.close)
        self.actor = player(self.match, 0)
        self.other = player(self.match, 1)
        self.door = next(door for door in self.match.map.doors if door.id == "long")
        put(self.actor, 650, 80, 0)
        put(self.other, 736, 80, math.pi)

    def test_door_changes_collision_vision_bullets_and_navigation(self):
        game_map = self.match.map
        self.assertTrue(game_map.los_clear(self.actor.pos, self.other.pos))
        self.assertTrue(game_map.walkable_circle(*self.door.pos))
        self.assertTrue(self.match._act_on_door(self.actor, "long", "close_door"))
        self.assertFalse(game_map.los_clear(self.actor.pos, self.other.pos))
        self.assertFalse(game_map.walkable_circle(*self.door.pos))
        self.assertEqual(game_map.nav_grid()[self.door.r][self.door.c], 0)
        self.assertEqual(game_map.tile_at(*self.door.pos), 1)
        self.assertEqual(ray_end(game_map, *self.actor.pos, 0, 100), (21 * TILE, 80))
        self.assertEqual(game_map.first_wall(self.actor.pos, self.other.pos)[1].rect,
                         self.door.rect)
        with patch.object(self.match.rng, "uniform", return_value=0):
            combat.fire_weapon(self.match, self.actor)
        self.assertEqual(self.other.hp, 100)
        self.assertTrue(self.match._act_on_door(self.actor, "long", "open_door"))
        self.assertTrue(game_map.los_clear(self.actor.pos, self.other.pos))
        self.assertEqual(game_map.nav_grid()[self.door.r][self.door.c], 1)
        self.actor.fire_timer = 0
        with patch.object(self.match.rng, "uniform", return_value=0):
            combat.fire_weapon(self.match, self.actor)
        self.assertLess(self.other.hp, 100)

    def test_grenade_bounces_when_door_closes_during_flight(self):
        self.actor.grenades["smoke"] = 1
        self.assertTrue(combat.throw_grenade(self.match, self.actor, "smoke", (730, 80)))
        grenade = self.match.grenades[0]
        combat.update_grenades(self.match, 0.15)
        self.assertLess(grenade.x, self.door.rect[0] - config.GRENADE_RADIUS)
        self.assertTrue(self.match._act_on_door(self.actor, "long", "close_door"))
        combat.update_grenades(self.match, 0.6)
        self.assertEqual(self.match.grenades, [])
        self.assertLess(self.match.smokes[0].x, self.door.rect[0])
        self.assertTrue(any(sound["kind"] == "grenade_bounce" for sound in self.match.sounds))

    def test_closed_door_cannot_trap_player_and_breach_is_permanent_for_round(self):
        put(self.other, *self.door.pos)
        self.assertFalse(self.match._act_on_door(self.actor, "long", "close_door"))
        self.assertEqual(self.door.state, "open")
        put(self.other, 736, 80)
        self.assertTrue(self.match._act_on_door(self.actor, "long", "close_door"))
        self.assertTrue(self.match._act_on_door(self.actor, "long", "breach"))
        self.assertEqual(self.door.state, "broken")
        self.assertFalse(self.match._act_on_door(self.actor, "long", "close_door"))
        self.assertEqual([sound["kind"] for sound in self.match.sounds], ["door", "breach"])
        self.match._start_round(2)
        self.assertEqual(self.door.state, "open")

    def test_visibility_and_geometry_keep_stale_personal_knowledge(self):
        put(self.actor, 688, 145, -math.pi / 2)
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"][0]["state"], "open")
        revision = state["map_revision"]
        self.actor.angle = math.pi / 2
        self.assertTrue(self.match._act_on_door(self.other, "long", "close_door"))
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"][0]["state"], "open")
        self.assertEqual(state["nav"][self.door.r][self.door.c], 1)
        self.assertEqual(state["map_revision"], revision)
        self.actor.angle = -math.pi / 2
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"][0]["state"], "closed")
        self.assertEqual(state["nav"][self.door.r][self.door.c], 0)
        self.assertGreater(state["map_revision"], revision)
        self.actor.angle = math.pi / 2
        self.assertTrue(self.match._act_on_door(self.other, "long", "open_door"))
        self.assertEqual(self.match.state_builder.build(self.actor)["doors"][0]["state"], "closed")
        self.match.honest_info = False
        self.assertEqual(self.match.state_builder.build(self.actor)["doors"][0]["state"], "open")

    def test_unseen_door_does_not_leak_through_nav_or_walls(self):
        self.actor.blind = 1
        self.assertTrue(self.match._act_on_door(self.other, "long", "close_door"))
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"], [])
        self.assertEqual(state["nav"][self.door.r][self.door.c], 1)
        self.assertFalse(any((w["x"], w["y"], w["w"], w["h"]) == self.door.rect
                             for w in state["walls"]))

    def test_teammate_door_knowledge_is_not_shared(self):
        match = make_match(team_size=2)
        self.addCleanup(match.close)
        actor = player(match, 0)
        teammate = player(match, 0, 1)
        put(actor, 650, 80)
        teammate.blind = 1
        self.assertTrue(match._act_on_door(actor, "long", "close_door"))
        state = match.state_builder.build(teammate)
        self.assertEqual(state["doors"], [])
        self.assertEqual(state["nav"][2][21], 1)

    def test_door_memory_resets_between_rounds(self):
        self.assertTrue(self.match._act_on_door(self.actor, "long", "close_door"))
        self.assertEqual(self.match.state_builder.build(self.actor)["doors"][0]["state"], "closed")
        self.match._start_round(2)
        self.actor.blind = 1
        self.assertEqual(self.match.state_builder.build(self.actor)["doors"], [])
        self.assertEqual(self.door.state, "open")

    def test_shooting_closed_door_breaks_it_without_hitting_target_that_shot(self):
        self.assertTrue(self.match._act_on_door(self.actor, "long", "close_door"))
        with patch.object(self.match.rng, "uniform", return_value=0):
            for _ in range(10):
                self.actor.fire_timer = 0
                combat.fire_weapon(self.match, self.actor)
                self.assertEqual(self.other.hp, 100)
                if self.door.state == "broken":
                    break
            self.assertEqual(self.door.state, "broken")
            self.assertEqual(self.door.health, 0)
            self.actor.fire_timer = 0
            combat.fire_weapon(self.match, self.actor)
        self.assertLess(self.other.hp, 100)
        self.assertEqual(sum(sound["kind"] == "breach" for sound in self.match.sounds), 1)
        self.match._start_round(2)
        self.assertEqual(self.door.health, config.DOOR_HEALTH)

    def test_target_in_front_of_door_stops_bullet_before_door(self):
        self.match.map.set_door_state(self.door, "closed")
        put(self.actor, 688, 132, -math.pi / 2)
        put(self.other, 688, 108)
        with patch.object(self.match.rng, "uniform", return_value=0):
            combat.fire_weapon(self.match, self.actor)
        self.assertLess(self.other.hp, 100)
        self.assertEqual(self.door.health, config.DOOR_HEALTH)

    def test_breaking_unseen_door_does_not_update_memory(self):
        self.assertTrue(self.match._act_on_door(self.actor, "long", "close_door"))
        self.match.state_builder.build(self.actor)
        self.actor.blind = 1
        self.actor.set_weapon("awp")
        with patch.object(self.match.rng, "uniform", return_value=0):
            combat.fire_weapon(self.match, self.actor)
        self.assertEqual(self.door.state, "broken")
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"][0]["state"], "closed")
        self.assertEqual(state["nav"][self.door.r][self.door.c], 0)
        self.actor.blind = 0
        self.assertEqual(self.match.state_builder.build(self.actor)["doors"][0]["state"], "broken")

    def test_invalid_action_is_logged_without_changing_map(self):
        with patch("engine.match.get_log") as log:
            self.match._apply_action(self.actor, {"close_door": "missing"}, 0.01)
        log.return_value.write.assert_called_once()
        self.assertEqual(self.door.state, "open")

    def test_navigator_replans_only_when_known_geometry_changes(self):
        state = self.match.state_builder.build(self.actor)
        navigator = bot_api.Navigator(repath_interval=100)
        with patch("engine.bot_api.find_path", return_value=[(900, 80)]) as find:
            navigator.direction(state, (900, 80))
            navigator.direction(state, (900, 80))
            self.assertEqual(find.call_count, 1)
            self.assertTrue(self.match._act_on_door(self.other, "long", "close_door"))
            self.match.state_builder.build(self.actor)
            navigator.direction(state, (900, 80))
            self.assertEqual(find.call_count, 2)

    def test_invalid_door_geometry_rejected(self):
        with self.assertRaises(ValueError):
            GameMap(doors=[Door("bad", 0, 0)])
        with self.assertRaises(ValueError):
            GameMap(doors=[Door("same", 21, 2), Door("same", 31, 14)])
        with self.assertRaises(ValueError):
            Door("bad", True, 2)

    def test_map_can_start_with_closed_door_and_reset_it(self):
        door = Door("custom", 21, 2, "closed")
        game_map = GameMap(doors=[door])
        self.assertFalse(game_map.tile_walkable(21, 2))
        game_map.set_door_state(door, "broken")
        self.assertTrue(game_map.tile_walkable(21, 2))
        game_map.reset_doors()
        self.assertEqual(door.state, "closed")
        self.assertFalse(game_map.tile_walkable(21, 2))


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.window = Door("glass", 21, 2, "closed", "window")
        self.match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                           seed=1, game_map=GameMap(doors=[self.window]))
        self.addCleanup(self.match.close)
        self.actor = player(self.match, 0)
        self.other = player(self.match, 1)
        put(self.actor, 650, 80)
        put(self.other, 736, 80, math.pi)

    def test_closed_window_blocks_movement_but_not_vision(self):
        game_map = self.match.map
        self.assertFalse(game_map.walkable_circle(*self.window.pos))
        self.assertTrue(game_map.los_clear(self.actor.pos, self.other.pos))
        self.assertEqual(ray_end(game_map, *self.actor.pos, 0, 100), (750, 80))
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"][0]["kind"], "window")
        self.assertEqual(state["nav"][2][21], 0)
        self.assertTrue(bot_api.has_los(state, self.actor.pos, self.other.pos))
        self.assertFalse(bot_api.point_walkable(state, self.window.pos))
        self.assertTrue(state["enemies"])

    def test_shot_penetrates_and_breaks_glass_with_damage_penalty(self):
        self.other.has_helmet = True
        with patch.object(self.match.rng, "uniform", return_value=0), \
             patch("engine.combat.apply_damage", wraps=combat.apply_damage) as damage:
            combat.fire_weapon(self.match, self.actor)
            glass_damage = damage.call_args.args[2]
            self.assertEqual(self.window.state, "broken")
            self.assertTrue(self.match.map.tile_walkable(21, 2))
            self.actor.fire_timer = 0
            self.other.hp = 100
            combat.fire_weapon(self.match, self.actor)
        self.assertAlmostEqual(glass_damage, damage.call_args.args[2] * config.WINDOW_DAMAGE_MULT)
        self.assertEqual(sum(sound["kind"] == "breach" for sound in self.match.sounds), 1)
        self.match._start_round(2)
        self.assertEqual(self.window.state, "closed")
        self.assertEqual(self.window.health, config.WINDOW_HEALTH)

    def test_window_behind_target_is_not_damaged(self):
        put(self.other, 660, 80)
        with patch.object(self.match.rng, "uniform", return_value=0):
            combat.fire_weapon(self.match, self.actor)
        self.assertEqual(self.window.health, config.WINDOW_HEALTH)
        self.assertEqual(self.window.state, "closed")

    def test_unseen_break_preserves_personal_geometry_until_observed(self):
        self.match.state_builder.build(self.actor)
        self.actor.blind = 1
        with patch.object(self.match.rng, "uniform", return_value=0):
            combat.fire_weapon(self.match, self.actor)
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"][0]["state"], "closed")
        self.assertEqual(state["nav"][2][21], 0)
        self.actor.blind = 0
        state = self.match.state_builder.build(self.actor)
        self.assertEqual(state["doors"][0]["state"], "broken")
        self.assertEqual(state["nav"][2][21], 1)


class CoverTests(unittest.TestCase):
    def make_cover_match(self, material):
        cover = Cover("cover", 21, 2, material)
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                      seed=1, game_map=GameMap(covers=[cover]))
        self.addCleanup(match.close)
        actor, other = player(match, 0), player(match, 1)
        put(actor, 650, 80)
        put(other, 736, 80, math.pi)
        other.has_helmet = True
        return match, cover, actor, other

    def test_cover_materials_block_vision_and_motion_but_can_be_shot_through(self):
        for material in ("wood", "plaster"):
            with self.subTest(material=material):
                match, cover, actor, other = self.make_cover_match(material)
                self.assertFalse(match.map.los_clear(actor.pos, other.pos))
                self.assertFalse(match.map.walkable_circle(*cover.pos))
                state = match.state_builder.build(actor)
                self.assertEqual(state["covers"][0]["material"], material)
                self.assertFalse(bot_api.has_los(state, actor.pos, other.pos))
                with patch.object(match.rng, "uniform", return_value=0), \
                     patch("engine.combat.apply_damage", wraps=combat.apply_damage) as damage:
                    combat.fire_weapon(match, actor)
                    initial_damage = damage.call_args.args[2]
                    self.assertLess(other.hp, 100)
                    for _ in range(10):
                        if cover.broken:
                            break
                        actor.fire_timer = 0
                        other.hp = 100
                        combat.fire_weapon(match, actor)
                    self.assertTrue(cover.broken)
                    self.assertTrue(match.map.los_clear(actor.pos, other.pos))
                    self.assertTrue(match.map.walkable_circle(*cover.pos))
                    actor.fire_timer = 0
                    other.hp = 100
                    combat.fire_weapon(match, actor)
                    direct_damage = damage.call_args.args[2]
                self.assertAlmostEqual(initial_damage, direct_damage *
                                       config.COVER_MATERIALS[material]["damage_mult"])
                self.assertEqual(sum(sound["kind"] == "breach" for sound in match.sounds), 1)
                match._start_round(2)
                self.assertFalse(cover.broken)
                self.assertEqual(cover.health, config.COVER_MATERIALS[material]["health"])

    def test_unseen_cover_changes_do_not_leak_into_geometry(self):
        match, cover, actor, _ = self.make_cover_match("wood")
        state = match.state_builder.build(actor)
        revision = state["map_revision"]
        self.assertFalse(state["covers"][0]["broken"])
        actor.blind = 1
        match.map.destroy_cover(cover)
        state = match.state_builder.build(actor)
        self.assertFalse(state["covers"][0]["broken"])
        self.assertEqual(state["nav"][2][21], 0)
        self.assertEqual(state["map_revision"], revision)
        match.honest_info = False
        state = match.state_builder.build(actor)
        self.assertTrue(state["covers"][0]["broken"])
        self.assertEqual(state["nav"][2][21], 1)
        match.honest_info = True
        actor.blind = 0
        self.assertTrue(match.state_builder.build(actor)["covers"][0]["broken"])

    def test_grenade_bounces_off_intact_cover(self):
        match, cover, actor, _ = self.make_cover_match("wood")
        actor.grenades["smoke"] = 1
        self.assertTrue(combat.throw_grenade(match, actor, "smoke", (730, 80)))
        combat.update_grenades(match, config.GRENADE_TRAVEL)
        self.assertLess(match.smokes[0].x, cover.rect[0])
        self.assertTrue(any(sound["kind"] == "grenade_bounce" for sound in match.sounds))

    def test_cover_behind_target_is_not_damaged(self):
        match, cover, actor, other = self.make_cover_match("wood")
        put(other, 660, 80)
        with patch.object(match.rng, "uniform", return_value=0):
            combat.fire_weapon(match, actor)
        self.assertEqual(cover.health, config.COVER_MATERIALS["wood"]["health"])

    def test_shootable_objects_block_bullets_and_trigger_their_effect(self):
        for material in ("barrel", "gas", "alarm"):
            with self.subTest(material=material):
                match, cover, actor, other = self.make_cover_match(material)
                self.assertFalse(match.map.first_wall(actor.pos, other.pos)[1].penetrable)
                with patch.object(match.rng, "uniform", return_value=0):
                    for _ in range(10):
                        actor.fire_timer = 0
                        combat.fire_weapon(match, actor)
                        if cover.broken:
                            break
                        self.assertEqual(other.hp, 100)
                self.assertTrue(cover.broken)
                self.assertTrue(match.map.tile_walkable(21, 2))
                sound = "alarm" if material == "alarm" else "explosion"
                self.assertTrue(any(event["kind"] == sound for event in match.sounds))
                if material == "alarm":
                    self.assertEqual(other.hp, 100)
                else:
                    self.assertLess(other.hp, 100)
                self.assertEqual(actor.hp, 100)

    def test_explosion_chains_between_nearby_objects_once(self):
        first = Cover("first", 21, 2, "barrel")
        second = Cover("second", 22, 2, "barrel")
        match = Match(make_spec("alpha"), make_spec("beta"), team_size=1, seed=1,
                      game_map=GameMap(covers=[first, second]))
        self.addCleanup(match.close)
        actor, other = player(match, 0), player(match, 1)
        put(actor, 650, 80)
        put(other, 760, 80)
        with patch.object(match.rng, "uniform", return_value=0):
            for _ in range(3):
                actor.fire_timer = 0
                combat.fire_weapon(match, actor)
                if first.broken:
                    break
        self.assertTrue(first.broken)
        self.assertTrue(second.broken)
        self.assertEqual(sum(sound["kind"] == "explosion" for sound in match.sounds), 2)
        self.assertLess(other.hp, 100)
        self.assertEqual(actor.hp, 100)


if __name__ == "__main__":
    unittest.main()
