import unittest
from unittest.mock import patch

from engine import combat, config
from engine.map import Smoke
from engine.tournament import Tournament
from tests.helpers import make_match, make_spec, player, put
import main


class EnemyMemoryTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(team_size=2, seed=12)
        self.addCleanup(self.match.close)
        self.observer = player(self.match, 0)
        self.ally = player(self.match, 0, 1)
        self.enemy = player(self.match, 1)
        put(self.observer, 1008, 144)
        put(self.enemy, 624, 400)
        self.observer.blind = 10.0
        self.match.time_total = 2.0

    def test_ally_sight_is_not_shared_in_honest_mode(self):
        self.ally.last_seen[self.enemy.pid] = (624, 400, 1.0)
        self.assertEqual(self.match.state_builder.build(self.observer)["known_enemies"], [])

    def test_legacy_mode_shares_ally_sight(self):
        self.match.honest_info = False
        self.ally.last_seen[self.enemy.pid] = (624, 400, 1.0)
        known = self.match.state_builder.build(self.observer)["known_enemies"]
        self.assertEqual(known[0]["source"], "ally")
        self.assertEqual(known[0]["pos"], (624, 400))

    def test_own_memory_becomes_less_precise_without_leaking_death(self):
        self.observer.last_seen[self.enemy.pid] = (624, 400, 1.0)
        first = self.match.state_builder.build(self.observer)["known_enemies"][0].copy()
        self.match.time_total = 3.0
        self.enemy.alive = False
        later = self.match.state_builder.build(self.observer)["known_enemies"][0].copy()
        self.assertEqual(first["source"], "seen")
        self.assertEqual(first["age"], 1.0)
        self.assertGreater(later["uncertainty"], first["uncertainty"])
        self.assertNotEqual(first["pos"], (624, 400))
        self.assertNotEqual(later["pos"], first["pos"])
        self.assertEqual(later, self.match.state_builder.build(self.observer)["known_enemies"][0])

    def test_visible_enemy_has_exact_position_and_memory_resets_each_round(self):
        self.observer.blind = 0.0
        put(self.enemy, 1072, 144)
        known = self.match.state_builder.build(self.observer)["known_enemies"]
        self.assertEqual(known[0]["pos"], self.enemy.pos)
        self.assertEqual(known[0]["uncertainty"], 0.0)
        self.match._start_round(2)
        self.observer.blind = 10.0
        self.assertEqual(self.match.state_builder.build(self.observer)["known_enemies"], [])

    def test_heard_enemy_is_anonymous_and_remains_in_memory(self):
        put(self.observer, 1008, 144)
        put(self.enemy, 1072, 144)
        self.match.add_sound(*self.enemy.pos, "shot", self.enemy.team, self.enemy.pid)
        contact = self.match.state_builder.build(self.observer)["known_enemies"][0].copy()
        self.assertEqual(contact["source"], "heard")
        self.assertLess(contact["id"], 0)
        self.assertNotEqual(contact["pos"], self.enemy.pos)
        self.match.time_total += config.SOUND_MEMORY + 0.1
        remembered = self.match.state_builder.build(self.observer)["known_enemies"][0]
        self.assertGreater(remembered["uncertainty"], contact["uncertainty"])
        self.assertEqual(remembered["id"], contact["id"])

    def test_radio_contact_is_remembered_only_after_delivery(self):
        payload = {"type": "contact", "pos": (700, 400)}
        self.assertTrue(self.match.add_radio(self.ally, payload))
        self.assertEqual(self.match.state_builder.build(self.observer)["known_enemies"], [])
        self.match.time_total += config.RADIO_DELAY
        contact = self.match.state_builder.build(self.observer)["known_enemies"][0]
        self.assertEqual(contact["source"], "radio")
        self.assertLess(contact["id"], 0)
        self.assertEqual(contact["pos"], (700.0, 400.0))


class RadioTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(team_size=2, seed=13)
        self.addCleanup(self.match.close)
        self.sender = player(self.match, 0)
        self.ally = player(self.match, 0, 1)
        self.opponent = player(self.match, 1)

    def test_delivery_is_delayed_team_only_and_unverified(self):
        self.assertTrue(self.match.add_radio(
            self.sender, {"type": "contact", "site": "A", "count": 2}
        ))
        self.assertEqual(self.match.state_builder.build(self.ally)["team_messages"], [])
        self.match.time_total = config.RADIO_DELAY
        message = self.match.state_builder.build(self.ally)["team_messages"][0]
        self.assertEqual(message["type"], "contact")
        self.assertEqual(message["data"]["count"], 2)
        self.assertEqual(self.match.state_builder.build(self.opponent)["team_messages"], [])
        self.match.time_total += config.RADIO_MEMORY + 0.01
        self.assertEqual(self.match.state_builder.build(self.ally)["team_messages"], [])

    def test_priority_and_rate_limit(self):
        self.assertTrue(self.match.add_radio(self.sender, {"type": "need_help"}))
        self.assertFalse(self.match.add_radio(self.sender, {"type": "save"}))
        for _ in range(5):
            self.match.time_total += config.RADIO_COOLDOWN + 0.01
            self.assertTrue(self.match.add_radio(self.sender, {"type": "save"}))
        self.match.time_total += config.RADIO_DELAY
        messages = self.match.state_builder.build(self.ally)["team_messages"]
        self.assertEqual(len(messages), 5)
        self.assertEqual(messages[0]["type"], "need_help")

    def test_invalid_type_is_rejected_without_exception(self):
        self.assertFalse(self.match.add_radio(self.sender, {"type": []}))

    def test_invalid_optional_fields_are_rejected_without_consuming_limit(self):
        for field in ({"site": "C"}, {"count": True}, {"count": float("inf")},
                      {"count": 10 ** 400}, {"pos": (1, float("nan"))},
                      {"pos": (10 ** 400, 1)}, {"note": 2}):
            with self.subTest(field=field):
                self.assertFalse(self.match.add_radio(
                    self.sender, {"type": "contact", **field}
                ))
        self.assertEqual(self.sender.radio_count, 0)
        self.assertEqual(self.match.radio, [])
        self.assertTrue(self.match.add_radio(self.sender, {"type": "contact"}))

    def test_rejected_radio_action_is_logged(self):
        with patch("engine.match.get_log") as get_log:
            self.match._apply_action(self.sender, {"radio": {"type": []}}, config.TICK_DT)
        get_log.return_value.write.assert_called_once()

    def test_say_is_public_but_radio_remains_team_only(self):
        self.match.add_chat(self.sender, "ложная информация")
        state = self.match.state_builder.build(self.opponent)
        self.assertEqual(state["public_messages"][0]["text"], "ложная информация")
        self.assertEqual(state["team_messages"], [])
        self.match.honest_info = False
        self.assertEqual(self.match.state_builder.build(self.opponent)["public_messages"], [])


class BombKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(seed=14)
        self.addCleanup(self.match.close)
        self.attacker = player(self.match, 0)
        self.defender = player(self.match, 1)
        put(self.attacker, 1072, 144)
        put(self.defender, 624, 400)
        self.defender.blind = 10.0
        self.match.bomb.state = "carried"
        self.match.bomb.carrier = self.attacker.pid
        self.attacker.has_bomb = True

    def test_unseen_enemy_carrier_is_hidden(self):
        bomb = self.match.state_builder.build(self.defender)["bomb"]
        self.assertEqual(bomb["state"], "unknown")
        self.assertIsNone(bomb["carrier_id"])
        self.assertIsNone(bomb["pos"])
        self.assertFalse(bomb["knowledge"]["known"])
        self.match.honest_info = False
        bomb = self.match.state_builder.build(self.defender)["bomb"]
        self.assertEqual(bomb["carrier_id"], self.attacker.pid)
        self.assertEqual(bomb["pos"], self.attacker.pos)

    def test_seen_carrier_is_known(self):
        put(self.defender, 1008, 144)
        self.defender.blind = 0.0
        bomb = self.match.state_builder.build(self.defender)["bomb"]
        self.assertEqual(bomb["carrier_id"], self.attacker.pid)
        self.assertEqual(bomb["pos"], self.attacker.pos)
        self.assertTrue(bomb["knowledge"]["known"])

    def test_planted_position_is_estimated_until_seen(self):
        site = self.match.map.site_by_name("A")
        self.match.bomb.state = "planted"
        self.match.bomb.site = "A"
        self.match.bomb.carrier = None
        self.match.bomb.x, self.match.bomb.y = site.x, site.y + 10
        self.match.bomb.planted_by = self.attacker.pid
        bomb = self.match.state_builder.build(self.defender)["bomb"]
        self.assertEqual(bomb["pos"], site.pos)
        self.assertFalse(bomb["knowledge"]["known"])
        self.assertIsNone(bomb["planted_by"])
        put(self.defender, site.x, site.y + 10)
        self.defender.blind = 0.0
        bomb = self.match.state_builder.build(self.defender)["bomb"]
        self.assertEqual(bomb["pos"], self.match.bomb.pos)
        self.assertTrue(bomb["knowledge"]["known"])

    def test_unseen_bomb_drop_and_pickup_are_not_announced_to_defender(self):
        put(self.defender, 1008, 144)
        self.match.drop_bomb(self.attacker)
        self.match._add_event("bomb_pickup", "attacker picked up bomb")
        state = self.match.state_builder.build(self.defender)
        self.assertEqual(state["bomb"]["state"], "unknown")
        self.assertIsNone(state["bomb"]["pos"])
        self.assertFalse(any(e["type"] in ("bomb_dropped", "bomb_pickup")
                             for e in state["events"]))
        self.assertFalse(any(s["type"] == "bomb_drop" for s in state["sounds"]))
        self.match.honest_info = False
        self.assertTrue(any(s["type"] == "bomb_drop"
                            for s in self.match.state_builder.build(self.defender)["sounds"]))

    def test_unseen_defuse_progress_is_not_revealed_to_attackers(self):
        self.match.bomb.state = "planted"
        self.match.bomb.site = "A"
        self.match.bomb.defuse_progress = 3.0
        self.defender.is_defusing = True
        self.attacker.blind = 10.0
        bomb = self.match.state_builder.build(self.attacker)["bomb"]
        self.assertEqual(bomb["defuse_progress"], 0.0)
        self.match.honest_info = False
        self.assertEqual(self.match.state_builder.build(self.attacker)["bomb"]["defuse_progress"], 3.0)


class SmokeDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(seed=15)
        self.addCleanup(self.match.close)
        self.observer = player(self.match, 0)
        put(self.observer, 1008, 144, angle=3.141592653589793)
        self.smoke = Smoke(1072, 144, 30, 10.0)
        self.match.smokes.append(self.smoke)

    def test_smoke_is_discovered_and_remembered_until_expiry(self):
        state = self.match.state_builder.build(self.observer)
        self.assertEqual(state["smokes"], [])
        self.observer.angle = 0.0
        self.assertEqual(self.match.state_builder.build(self.observer)["smokes"],
                         [(1072, 144, 30)])
        self.observer.angle = 3.141592653589793
        self.assertEqual(self.match.state_builder.build(self.observer)["smokes"],
                         [(1072, 144, 30)])
        self.match.time_total = 10.0
        self.assertEqual(self.match.state_builder.build(self.observer)["smokes"], [])

    def test_legacy_mode_exposes_all_active_smokes(self):
        self.match.honest_info = False
        self.assertEqual(self.match.state_builder.build(self.observer)["smokes"],
                         [(1072, 144, 30)])


class KillEventVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(team_size=2, seed=18)
        self.addCleanup(self.match.close)
        self.observer = player(self.match, 0)
        self.ally = player(self.match, 0, 1)
        self.enemy = player(self.match, 1)
        put(self.observer, 1008, 144, angle=0.0)
        put(self.ally, 1008, 144)

    def test_unseen_enemy_death_is_not_revealed_by_event(self):
        put(self.enemy, 624, 400)
        self.match.add_kill(self.ally, self.enemy, "weapon", "bullet")
        self.assertFalse(any(event["type"] == "kill" for event in
                             self.match.state_builder.build(self.observer)["events"]))
        self.match.honest_info = False
        self.assertTrue(any(event["type"] == "kill" for event in
                            self.match.state_builder.build(self.observer)["events"]))

    def test_observed_event_is_retained_after_enemy_moves(self):
        put(self.enemy, 1072, 144)
        self.match.add_kill(self.ally, self.enemy, "weapon", "bullet")
        put(self.enemy, 624, 400)
        events = self.match.state_builder.build(self.observer)["events"]
        self.assertTrue(any(event["type"] == "kill" and self.enemy.name in event["text"]
                            for event in events))

    def test_unseen_enemy_killer_is_not_named(self):
        put(self.enemy, 624, 400)
        self.match.add_kill(self.enemy, self.ally, "weapon", "bullet")
        self.assertFalse(any(event["type"] == "kill" for event in
                             self.match.state_builder.build(self.observer)["events"]))

    def test_proximity_detection_applies_to_event_visibility(self):
        put(self.enemy, 1030, 144)
        self.observer.angle = 3.141592653589793
        self.match.add_kill(self.ally, self.enemy, "weapon", "bullet")
        self.assertTrue(any(event["type"] == "kill" for event in
                            self.match.state_builder.build(self.observer)["events"]))

    def test_lethal_damage_records_visibility_at_death(self):
        put(self.enemy, 1072, 144)
        combat.apply_damage(self.match, self.enemy, 200, self.ally)
        self.assertFalse(self.enemy.alive)
        self.assertTrue(any(event["type"] == "kill" for event in
                            self.match.state_builder.build(self.observer)["events"]))


class LegacyModeTests(unittest.TestCase):
    def test_information_rules_reflect_mode(self):
        match = make_match(seed=16)
        self.addCleanup(match.close)
        state = match.state_builder.build(player(match, 0))
        self.assertEqual(state["api_version"], 2)
        self.assertTrue(state["rules"]["honest_info"])
        match.honest_info = False
        state = match.state_builder.build(player(match, 0))
        self.assertEqual(state["api_version"], 1)
        self.assertFalse(state["rules"]["honest_info"])

    def test_command_line_passes_legacy_mode_to_gui(self):
        with patch.object(main, "discover_bots", return_value=[]), \
             patch.object(main, "run_gui", return_value=0) as run_gui:
            self.assertEqual(main.main(["--legacy-info"]), 0)
        run_gui.assert_called_once_with(honest_info=False)

    def test_tournament_passes_legacy_mode_to_matches(self):
        tournament = Tournament([make_spec("alpha"), make_spec("beta")],
                                team_size=1, seed=7, honest_info=False)
        self.addCleanup(tournament.close)
        tournament._start_next()
        self.assertFalse(tournament.match.honest_info)


if __name__ == "__main__":
    unittest.main()
