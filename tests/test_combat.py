import math
import types
import unittest
from unittest.mock import patch

from engine import combat, config, economy, physics
from engine.entities import FireZone
from engine.map import Wall
from engine.match import Match
from engine.weapons import current_spread
from tests.helpers import IdleBot, make_match, player, put


def no_spread(match: Match) -> None:
    match.rng = types.SimpleNamespace(uniform=lambda a, b: 0.0)


class DamageTests(unittest.TestCase):
    def test_equal_lethal_shots_do_not_always_favor_first_team(self):
        match = make_match(seed=37)
        self.addCleanup(match.close)
        first, second = match.teams[0].players[0], match.teams[1].players[0]
        winners = []
        with patch.object(config, "BOT_THINK_INTERVAL", 1), \
                patch.object(match.rng, "uniform", return_value=0), \
                patch.object(match.map, "ray_hits", return_value=[]), \
                patch.object(match, "_call_bot",
                             side_effect=lambda p, *args: {
                                 "aim": second.pos if p is first else first.pos,
                                 "shoot": True}):
            for tick in range(1, 21):
                put(first, 200, 400)
                put(second, 300, 400)
                for fighter in (first, second):
                    fighter.set_weapon("ak47")
                    fighter.hp = 1
                    fighter.armor = 0
                    fighter.fire_timer = 0
                match.tick_count = tick
                match._update_players(config.TICK_DT)
                self.assertNotEqual(first.alive, second.alive)
                winners.append(0 if first.alive else 1)
        self.assertIn(0, winners)
        self.assertIn(1, winners)
        self.assertGreaterEqual(winners.count(0), 5)
        self.assertGreaterEqual(winners.count(1), 5)

    def test_opponents_with_same_index_think_on_same_ticks(self):
        for size in (1, 3, 5):
            with self.subTest(team_size=size):
                match = make_match(team_size=size)
                self.addCleanup(match.close)
                calls = []

                def decide(player, method, state):
                    calls.append((player.team_index, player.index))
                    return {}

                with patch.object(match, "_call_bot", side_effect=decide):
                    for tick in range(config.BOT_THINK_INTERVAL):
                        calls.clear()
                        match.tick_count = tick
                        match._update_players(config.TICK_DT)
                        self.assertEqual(
                            {index for team, index in calls if team == 0},
                            {index for team, index in calls if team == 1})

    def test_trade_kills_respect_window_and_round_boundary(self):
        match = make_match(team_size=2)
        self.addCleanup(match.close)
        a0, a1 = match.teams[0].players
        b0, b1 = match.teams[1].players
        combat.apply_damage(match, b0, 1000, a0)
        match.time_total += config.TRADE_WINDOW
        combat.apply_damage(match, a0, 1000, b1)
        self.assertEqual(match.trade_kills, [0, 1])
        self.assertEqual(match.trade_deaths, [1, 0])
        match._start_round(2)
        combat.apply_damage(match, a1, 1000, b0)
        match.time_total += config.TRADE_WINDOW + 0.01
        combat.apply_damage(match, b0, 1000, a0)
        self.assertEqual(match.trade_kills, [0, 1])
        self.assertEqual(match.trade_deaths, [1, 0])
        match._start_round(3)
        combat.apply_damage(match, b1, 1000, a1)
        match._start_round(4)
        combat.apply_damage(match, a1, 1000, b0)
        self.assertEqual(match.trade_kills, [0, 1])

    def test_default_grenade_lands_at_target_when_unobstructed(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        put(attacker, 1030, 115)
        attacker.grenades["smoke"] = 1
        self.assertTrue(combat.throw_grenade(match, attacker, "smoke", (1080, 115)))
        self.assertEqual(match.grenades_thrown, [1, 0])
        combat.update_grenades(match, config.GRENADE_TRAVEL / 2)
        self.assertAlmostEqual(match.grenades[0].x, 1055)
        self.assertFalse(match.smokes)
        combat.update_grenades(match, config.GRENADE_TRAVEL)
        self.assertAlmostEqual(match.smokes[0].x, 1080)

    def test_grenade_force_angle_and_fuse_control_landing(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        put(attacker, 1030, 115)
        attacker.grenades["smoke"] = 1
        self.assertTrue(combat.throw_grenade(match, attacker, "smoke", (1030, 200),
                                             force=0.25, angle=0, fuse=0.3))
        combat.update_grenades(match, 0.3)
        self.assertEqual(len(match.smokes), 1)
        self.assertAlmostEqual(match.smokes[0].x,
                               1030 + 0.25 * config.GRENADE_RANGE / config.GRENADE_TRAVEL * 0.3)
        self.assertAlmostEqual(match.smokes[0].y, 115)

    def test_grenade_invalid_parameters_are_logged_and_do_not_consume_inventory(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        attacker.grenades["he"] = 1
        for field in ({"throw_force": 1.1}, {"throw_force": True},
                      {"throw_angle": float("inf")}, {"throw_fuse": 0.01},
                      {"throw_at": (float("nan"), 1)}, {"throw_at": {}}):
            with self.subTest(field=field), patch("engine.match.get_log") as log:
                match._apply_action(attacker, {"throw": "he", **field}, 0.01)
                log.return_value.write.assert_called_once()
                self.assertEqual(attacker.grenades["he"], 1)
                self.assertEqual(match.grenades, [])
                self.assertEqual(match.grenades_thrown, [0, 0])

    def test_grenade_fuse_can_outlast_maximum_travel_distance(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        put(attacker, 1030, 115)
        attacker.grenades["he"] = 1
        self.assertTrue(combat.throw_grenade(match, attacker, "he", force=1.0, fuse=3.0))
        grenade = match.grenades[0]
        with patch.object(match.map, "walkable_circle", return_value=True):
            combat.update_grenades(match, 2.0)
        self.assertEqual(len(match.grenades), 1)
        self.assertAlmostEqual(grenade.distance_travelled, config.GRENADE_RANGE)
        self.assertAlmostEqual(grenade.x, attacker.x + config.GRENADE_RANGE)
        combat.update_grenades(match, 1.0)
        self.assertEqual(match.grenades, [])

    def test_penetrable_wall_behind_target_does_not_reduce_damage(self):
        match = make_match()
        self.addCleanup(match.close)
        attacker = player(match, 0)
        target = player(match, 1)
        put(attacker, 300, 400, 0)
        put(target, 400, 400)
        with patch.object(match.rng, "uniform", return_value=0), \
             patch.object(match.map, "ray_hits", return_value=[]):
            combat.fire_weapon(match, attacker)
        direct_damage = 100 - target.hp
        target.hp = 100
        attacker.fire_timer = 0
        with patch.object(match.rng, "uniform", return_value=0), \
             patch.object(match.map, "ray_hits",
                          return_value=[(0.5, Wall(700, 390, 32, 32, True))]):
            combat.fire_weapon(match, attacker)
        self.assertEqual(100 - target.hp, direct_damage)

    def test_awp_scope_changes_vision_speed_and_actual_spread(self):
        match = make_match()
        self.addCleanup(match.close)
        shooter = player(match, 0)
        target = player(match, 1)
        put(shooter, 100, 100, 0)
        put(target, 1100, 100)
        match._apply_action(shooter, {"scope": True}, 0.01)
        self.assertFalse(shooter.scoped)
        shooter.set_weapon("awp")
        with patch.object(match.map, "los_clear", return_value=True):
            self.assertFalse(match.state_builder._can_see(shooter, target))
            base_speed = shooter.speed
            match._apply_action(shooter, {"scope": True}, 0.01)
            self.assertTrue(match.state_builder._can_see(shooter, target))
            self.assertAlmostEqual(shooter.speed, base_speed * config.SCOPE_SPEED_MULT)
            state = match.state_builder.build(shooter)
            self.assertTrue(state["me"]["scoped"])
            self.assertEqual(state["fov"], config.SCOPE_FOV)
            self.assertEqual(state["view_range"], config.SCOPE_VIEW_RANGE)
            self.assertAlmostEqual(state["me"]["spread_deg"],
                                   shooter.weapon.spread * config.SCOPE_SPREAD_MULT)
            self.assertEqual(combat.spread_preview(shooter), state["me"]["spread_deg"])
            with patch("engine.combat.current_spread", wraps=current_spread) as spread:
                match._apply_action(shooter, {"scope": True, "shoot": True}, 0.01)
            self.assertTrue(spread.call_args.args[5])
            put(target, 450, 450)
            self.assertFalse(match.state_builder._can_see(shooter, target))
            match._apply_action(shooter, {}, 0.01)
            self.assertTrue(match.state_builder._can_see(shooter, target))
        match._apply_action(shooter, {"scope": True}, 0.01)
        self.assertTrue(match.drop_weapon(shooter))
        self.assertFalse(shooter.scoped)

    def test_scope_persists_between_decisions_and_resets_each_round(self):
        match = make_match()
        self.addCleanup(match.close)
        shooter = player(match, 0)
        shooter.set_weapon("awp")
        shooter.runner.bot.update = lambda state: {"scope": True}
        match.tick_count = 0
        match._update_players(0.01)
        match.tick_count = 1
        match._update_players(0.01)
        self.assertTrue(shooter.scoped)
        match._start_round(2)
        self.assertFalse(shooter.scoped)

    def test_fire_damages_enemies_blocks_entry_and_allows_escape(self):
        match = make_match()
        self.addCleanup(match.close)
        owner = player(match, 0)
        enemy = player(match, 1)
        put(owner, 1030, 115)
        put(enemy, 1070, 115)
        self.assertTrue(economy.purchase(owner, "molotov")[0])
        self.assertTrue(combat.throw_grenade(match, owner, "molotov", enemy.pos))
        match.time = 1.0
        combat.update_grenades(match, config.GRENADE_TRAVEL)
        self.assertEqual(len(match.fires), 1)
        self.assertEqual(enemy.hp, 100)
        match.time += config.FIRE_DAMAGE_INTERVAL
        combat.update_grenades(match, config.FIRE_DAMAGE_INTERVAL)
        self.assertEqual(enemy.hp, 95)
        self.assertEqual(owner.hp, 100)
        physics.move_player(enemy, match.map, (1, 0), 0.2, match.fires)
        self.assertGreater(enemy.x, 1070)
        put(enemy, 1200, 115)
        physics.move_player(enemy, match.map, (-1, 0), 0.5, match.fires)
        self.assertGreaterEqual(math.dist(enemy.pos, (1070, 115)),
                                config.FIRE_RADIUS + config.PLAYER_RADIUS - 1e-6)
        match.time = 1.0 + config.FIRE_DURATION
        combat.update_grenades(match, config.FIRE_DURATION)
        self.assertEqual(match.fires, [])

    def test_fire_visibility_and_round_reset(self):
        match = make_match()
        self.addCleanup(match.close)
        owner = player(match, 0)
        observer = player(match, 1)
        put(owner, 1030, 115)
        put(observer, 1170, 115, 0)
        self.assertTrue(economy.purchase(owner, "molotov")[0])
        self.assertTrue(combat.throw_grenade(match, owner, "molotov", (1070, 115)))
        combat.update_grenades(match, config.GRENADE_TRAVEL)
        self.assertEqual(match.state_builder.build(observer)["fires"], [])
        observer.angle = math.pi
        self.assertEqual(match.state_builder.build(observer)["fires"][0]["pos"], (1070, 115))
        match._start_round(2)
        self.assertEqual(match.fires, [])

    def test_wall_blocks_fire_damage_and_fire_movement_barrier(self):
        match = make_match()
        self.addCleanup(match.close)
        owner = player(match, 0)
        enemy = player(match, 1)
        put(owner, 624, 400)
        put(enemy, 752, 400)
        fire = FireZone(624, 400, 200, 5, 0.25, owner.pid, owner.side)
        match.fires.append(fire)
        match.time = 0.25
        combat.update_grenades(match, 0.25)
        self.assertEqual(enemy.hp, 100)
        self.assertEqual(physics.move_circle(match.map, 752, 400, -2, 0,
                                             fires=match.fires), (750, 400))

    def test_tap_fire_fires_only_on_decision_tick(self):
        match = make_match()
        self.addCleanup(match.close)
        shooter = player(match, 0)
        shooter.runner.bot.update = lambda state: {"tap_fire": True}
        match.tick_count = 0
        match._update_players(config.TICK_DT)
        self.assertEqual(shooter.shots_fired, 1)
        shooter.fire_timer = 0
        match.tick_count = 1
        match._update_players(config.TICK_DT)
        self.assertEqual(shooter.shots_fired, 1)

    def test_decoy_emits_observable_fake_sounds_and_expires(self):
        match = make_match()
        self.addCleanup(match.close)
        owner = player(match, 0)
        observer = player(match, 1)
        put(owner, 1030, 115)
        put(observer, 1170, 115, 0)
        self.assertTrue(economy.purchase(owner, "decoy")[0])
        self.assertTrue(combat.throw_grenade(match, owner, "decoy", (1070, 115)))
        self.assertEqual(owner.grenades["decoy"], 0)
        match.time = 1.0
        combat.update_grenades(match, config.GRENADE_TRAVEL)
        self.assertEqual([sound["kind"] for sound in match.sounds], ["shot"])
        self.assertEqual(owner.shots_fired, 0)
        state = match.state_builder.build(observer)
        self.assertEqual(state["decoys"], [])
        self.assertEqual(state["sounds"][0]["type"], "shot")
        observer.angle = math.pi
        self.assertEqual(match.state_builder.build(observer)["decoys"][0]["pos"], (1070, 115))
        match.time += config.DECOY_SOUND_INTERVAL
        combat.update_grenades(match, config.DECOY_SOUND_INTERVAL)
        self.assertEqual(match.sounds[-1]["kind"], "step")
        match.time = 1.0 + config.DECOY_DURATION
        combat.update_grenades(match, config.DECOY_DURATION)
        self.assertEqual(len(match.sounds), 10)
        self.assertEqual(match.decoys, [])

    def test_decoys_are_removed_between_rounds(self):
        match = make_match()
        self.addCleanup(match.close)
        owner = player(match, 0)
        self.assertTrue(economy.purchase(owner, "decoy")[0])
        self.assertTrue(combat.throw_grenade(match, owner, "decoy", owner.pos))
        combat.update_grenades(match, config.GRENADE_TRAVEL)
        self.assertEqual(len(match.decoys), 1)
        match._start_round(2)
        self.assertEqual(match.decoys, [])

    def test_decoy_inventory_does_not_persist_in_cached_state_after_death(self):
        match = make_match()
        self.addCleanup(match.close)
        owner = player(match, 0)
        self.assertTrue(economy.purchase(owner, "decoy")[0])
        self.assertEqual(match.state_builder.build(owner)["me"]["grenades"]["decoy"], 1)
        owner.strip_gear()
        self.assertNotIn("decoy", match.state_builder.build(owner)["me"]["grenades"])

    def test_falloff(self):
        self.assertAlmostEqual(combat.damage_falloff(0, 1000), 1.0)
        self.assertAlmostEqual(combat.damage_falloff(1000, 1000), 0.7)
        self.assertAlmostEqual(combat.damage_falloff(5000, 1000), 0.7)

    def test_armor_absorbs(self):
        match = make_match()
        victim = player(match, 1)
        victim.armor = 100
        victim.hp = 100
        dealt = combat.apply_damage(match, victim, 50)
        self.assertEqual(dealt, 25)
        self.assertEqual(victim.hp, 75)
        self.assertEqual(victim.armor, 75)
        match.close()

    def test_armor_penetration(self):
        match = make_match()
        victim = player(match, 1)
        victim.armor = 100
        combat.apply_damage(match, victim, 50, armor_pen=1.0)
        self.assertEqual(victim.hp, 50)
        self.assertEqual(victim.armor, 100)
        match.close()

    def test_kill_registers_everything(self):
        match = make_match()
        attacker = player(match, 0)
        victim = player(match, 1)
        attacker.weapon_key = "glock"
        attacker.money = 800
        victim.weapon_key = "mp9"
        victim.armor = 100
        victim.grenades = {"he": 1, "smoke": 0, "flash": 0}
        victim.has_bomb = True
        match.bomb.state = "carried"
        match.bomb.carrier = victim.pid

        dealt = combat.apply_damage(match, victim, 999, attacker, "Glock-18")
        self.assertEqual(dealt, 100)
        self.assertFalse(victim.alive)
        self.assertEqual(victim.deaths, 1)
        self.assertEqual(victim.weapon_key, "glock")
        self.assertEqual(victim.armor, 0)
        self.assertEqual(victim.grenades["he"], 0)
        self.assertFalse(victim.has_bomb)
        self.assertEqual(match.bomb.state, "dropped")
        self.assertEqual(attacker.kills, 1)
        self.assertEqual(attacker.money, config.START_MONEY + config.KILL_REWARD)
        self.assertEqual(match.killfeed[-1]["killer"], attacker.name)
        self.assertEqual(match.killfeed[-1]["victim"], victim.name)
        match.close()

    def test_awp_kill_reward(self):
        match = make_match()
        attacker = player(match, 0)
        victim = player(match, 1)
        attacker.weapon_key = "awp"
        attacker.money = 0
        combat.apply_damage(match, victim, 500, attacker, "AWP")
        self.assertEqual(attacker.money, 100)
        match.close()

    def test_damage_on_dead_is_ignored(self):
        match = make_match()
        victim = player(match, 1)
        victim.alive = False
        self.assertEqual(combat.apply_damage(match, victim, 50), 0)
        match.close()


class ShootingTests(unittest.TestCase):
    def test_helmet_protects_head_but_not_body_hits(self):
        def hp_after_shot(has_helmet, offset):
            match = make_match()
            self.addCleanup(match.close)
            no_spread(match)
            attacker = player(match, 0)
            victim = player(match, 1)
            put(attacker, 1040, 112, math.atan2(offset, 100))
            put(victim, 1140, 112)
            victim.has_helmet = has_helmet
            combat.fire_weapon(match, attacker)
            self.assertTrue(match.tracers[-1]["hit"])
            return victim.hp

        unprotected_head = hp_after_shot(False, 0)
        protected_head = hp_after_shot(True, 0)
        body = hp_after_shot(False, 8)
        protected_body = hp_after_shot(True, 8)
        self.assertLess(unprotected_head, protected_head)
        self.assertEqual(body, protected_body)
        self.assertEqual(protected_head, body)

    def test_hit_deals_damage_and_tracer(self):
        match = make_match()
        no_spread(match)
        attacker = player(match, 0)
        victim = player(match, 1)
        put(attacker, 624, 400)
        put(victim, 752, 400)
        victim.hp = 100
        combat.fire_weapon(match, attacker)
        self.assertEqual(attacker.ammo, attacker.weapon.mag - 1)
        self.assertLess(victim.hp, 100)
        self.assertTrue(match.tracers[-1]["hit"])
        self.assertEqual(attacker.shots_hit, 1)
        match.close()

    def test_penetrable_wall_reduces_damage(self):
        match = make_match()
        no_spread(match)
        attacker = player(match, 0)
        victim = player(match, 1)
        put(attacker, 624, 400)
        put(victim, 752, 400)
        victim.hp = 100
        combat.fire_weapon(match, attacker)
        hp_through_wood = victim.hp

        clean_match = make_match()
        no_spread(clean_match)
        clean_attacker = player(clean_match, 0)
        clean_victim = player(clean_match, 1)
        put(clean_attacker, 1008, 144)
        put(clean_victim, 1136, 144)
        clean_victim.hp = 100
        combat.fire_weapon(clean_match, clean_attacker)
        hp_in_open = clean_victim.hp
        self.assertGreater(hp_through_wood, hp_in_open)
        self.assertLess(hp_through_wood, 100)
        clean_match.close()
        match.close()

    def test_solid_wall_stops_bullet(self):
        match = make_match()
        no_spread(match)
        attacker = player(match, 0)
        victim = player(match, 1)
        put(attacker, 368, 368)
        put(victim, 464, 368)
        victim.hp = 100
        combat.fire_weapon(match, attacker)
        self.assertEqual(victim.hp, 100)
        self.assertFalse(match.tracers[-1]["hit"])
        self.assertEqual(match.impacts[-1]["kind"], "wall")
        match.close()

    def test_no_friendly_fire(self):
        match = make_match(team_size=2)
        no_spread(match)
        attacker = player(match, 0, 0)
        mate = player(match, 0, 1)
        put(attacker, 624, 400)
        put(mate, 752, 400)
        combat.fire_weapon(match, attacker)
        self.assertEqual(mate.hp, 100)
        match.close()

    def test_auto_reload_when_empty(self):
        match = make_match()
        attacker = player(match, 0)
        attacker.ammo = 0
        attacker.reserve = 50
        combat.fire_weapon(match, attacker)
        self.assertTrue(attacker.reloading)
        self.assertEqual(attacker.shots_fired, 0)
        match.close()

    def test_reload_completes(self):
        player_obj = player(make_match(), 0)
        player_obj.ammo = 3
        player_obj.reserve = 30
        combat.start_reload(player_obj)
        self.assertTrue(player_obj.reloading)
        combat.complete_reload(player_obj)
        self.assertEqual(player_obj.ammo, player_obj.weapon.mag)
        self.assertFalse(player_obj.reloading)


class KnifeTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match()
        self.attacker = player(self.match, 0)
        self.victim = player(self.match, 1)

    def tearDown(self):
        self.match.close()

    def test_empty_ammo_falls_back_to_knife(self):
        put(self.attacker, 1008, 144, angle=0.0)
        put(self.victim, 1048, 144)
        self.attacker.ammo = 0
        self.attacker.reserve = 0
        combat.fire_weapon(self.match, self.attacker)
        self.assertLess(self.victim.hp, 100)
        self.assertEqual(self.attacker.ammo, 0)
        self.assertEqual(self.match.sounds[-1]["kind"], "knife")

    def test_knife_has_limited_range(self):
        put(self.attacker, 1008, 144, angle=0.0)
        put(self.victim, 1100, 144)
        self.attacker.ammo = 0
        self.attacker.reserve = 0
        combat.fire_weapon(self.match, self.attacker)
        self.assertEqual(self.victim.hp, 100)

    def test_knife_works_with_full_magazine(self):
        put(self.attacker, 1008, 144, angle=0.0)
        put(self.victim, 1048, 144)
        ammo = self.attacker.ammo
        self.assertTrue(combat.melee_attack(self.match, self.attacker))
        self.assertLess(self.victim.hp, 100)
        self.assertEqual(self.attacker.ammo, ammo)

    def test_knife_cancels_reload(self):
        self.attacker.ammo = 0
        self.attacker.reserve = 30
        combat.start_reload(self.attacker)
        self.assertTrue(self.attacker.reloading)
        put(self.attacker, 1008, 144, angle=0.0)
        put(self.victim, 1048, 144)
        combat.melee_attack(self.match, self.attacker)
        self.assertFalse(self.attacker.reloading)

    def test_knife_respects_cooldown(self):
        put(self.attacker, 1008, 144, angle=0.0)
        put(self.victim, 1048, 144)
        self.assertTrue(combat.melee_attack(self.match, self.attacker))
        hp_after_first = self.victim.hp
        self.assertFalse(combat.melee_attack(self.match, self.attacker))
        self.assertEqual(self.victim.hp, hp_after_first)

    def test_knife_action_is_applied_by_match(self):
        put(self.attacker, 1008, 144, angle=0.0)
        put(self.victim, 1048, 144)
        self.match._apply_action(self.attacker, {"aim": self.victim.pos, "knife": True}, 1 / 60)
        self.assertLess(self.victim.hp, 100)

    def test_knife_kill_uses_knife_reward(self):
        put(self.attacker, 1008, 144, angle=0.0)
        put(self.victim, 1048, 144)
        self.attacker.weapon_key = "awp"
        self.attacker.money = 0
        self.victim.hp = 10
        combat.melee_attack(self.match, self.attacker)
        self.assertEqual(self.attacker.money, config.KNIFE_REWARD)


class GrenadeTests(unittest.TestCase):
    def test_he_damages_enemy(self):
        match = make_match()
        attacker = player(match, 0)
        victim = player(match, 1)
        put(victim, 760, 400)
        put(attacker, 600, 400)
        combat.explode_he(match, 760, 400, attacker)
        self.assertLess(victim.hp, 100)
        self.assertTrue(match.blasts)
        match.close()

    def test_he_ignores_team(self):
        match = make_match(team_size=2)
        attacker = player(match, 0, 0)
        mate = player(match, 0, 1)
        put(attacker, 600, 400)
        put(mate, 760, 400)
        combat.explode_he(match, 760, 400, attacker)
        self.assertEqual(mate.hp, 100)
        match.close()

    def test_smoke_blocks_vision(self):
        match = make_match()
        combat.explode_smoke(match, 1040, 144)
        self.assertEqual(len(match.smokes), 1)
        self.assertFalse(match.map.los_clear((1008, 144), (1072, 144), match.smokes))
        match.close()

    def test_flash_blinds(self):
        match = make_match()
        attacker = player(match, 0)
        victim = player(match, 1)
        put(attacker, 600, 432)
        put(victim, 700, 432, angle=0.0)
        combat.explode_flash(match, 700, 432, attacker)
        self.assertGreater(victim.blind, 1.0)
        match.close()

    def test_throw_respects_inventory(self):
        match = make_match()
        attacker = player(match, 0)
        self.assertFalse(combat.throw_grenade(match, attacker, "he", (700, 400)))
        attacker.grenades["he"] = 1
        self.assertTrue(combat.throw_grenade(match, attacker, "he", (700, 400)))
        self.assertEqual(attacker.grenades["he"], 0)
        self.assertEqual(len(match.grenades), 1)
        match.close()

    def test_bomb_explosion_kills(self):
        match = make_match()
        victim = player(match, 1)
        put(victim, 760, 400)
        combat.explode_bomb(match, 760, 400)
        self.assertFalse(victim.alive)
        match.close()


if __name__ == "__main__":
    unittest.main()
