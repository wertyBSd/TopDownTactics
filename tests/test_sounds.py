import math
import unittest
from unittest.mock import patch

from engine import combat, config
from engine.geometry import angle_diff, angle_to
from tests.helpers import make_match, player, put


class SoundObservationTests(unittest.TestCase):
    def setUp(self):
        self.match = make_match(seed=123)
        self.addCleanup(self.match.close)
        self.listener = player(self.match, 0)
        self.source = player(self.match, 1)

    def hear(self, listener_pos, source_pos, kind="shot"):
        put(self.listener, *listener_pos)
        put(self.source, *source_pos)
        self.match.sounds.clear()
        self.match.add_sound(*source_pos, kind, self.source.team, self.source.pid)
        return self.match.state_builder.build(self.listener)["sounds"]

    def test_sound_is_noisy_stable_and_does_not_consume_match_rng(self):
        source_pos = (1072, 144)
        rng_state = self.match.rng.getstate()
        sound = self.hear((1008, 144), source_pos)[0].copy()
        self.assertNotEqual(sound["pos"], source_pos)
        self.assertEqual(sound["distance_band"], "near")
        self.assertFalse(sound["occluded"])
        self.assertLessEqual(
            abs(angle_diff(sound["bearing"], angle_to(self.listener.pos, source_pos))),
            math.radians(sound["uncertainty_deg"]),
        )
        self.assertEqual(sound, self.match.state_builder.build(self.listener)["sounds"][0])
        self.assertEqual(self.match.rng.getstate(), rng_state)

    def test_wall_reduces_range_and_direction_accuracy(self):
        clear = self.hear((1008, 144), (1072, 144), "step")[0]
        blocked = self.hear((624, 400), (752, 400), "step")[0]
        self.assertTrue(blocked["occluded"])
        self.assertGreater(blocked["uncertainty_deg"], clear["uncertainty_deg"])
        self.assertEqual(self.hear((560, 400), (752, 400), "step"), [])

    def test_distance_bands_use_hearing_radius(self):
        with patch.object(self.match.map, "los_clear", return_value=True):
            for distance, band in ((100, "near"), (450, "mid"), (800, "far")):
                with self.subTest(distance=distance):
                    sound = self.hear((100, 400), (100 + distance, 400))[0]
                    self.assertEqual(sound["distance_band"], band)
            self.assertEqual(self.hear((100, 400), (1051, 400)), [])

    def test_quieter_step_has_shorter_range(self):
        put(self.listener, 1008, 144)
        with patch.object(self.match.map, "los_clear", return_value=True):
            self.match.add_sound(1200, 144, "step", self.source.team, self.source.pid,
                                 volume=0.6)
            self.assertEqual(self.match.state_builder.build(self.listener)["sounds"], [])
            self.match.sounds.clear()
            self.match.add_sound(1200, 144, "step", self.source.team, self.source.pid)
            self.assertEqual(len(self.match.state_builder.build(self.listener)["sounds"]), 1)

    def test_silent_sound_at_listener_is_ignored(self):
        put(self.listener, 1008, 144)
        self.match.add_sound(1008, 144, "step", self.source.team, self.source.pid,
                             volume=0.0)
        self.assertEqual(self.match.state_builder.build(self.listener)["sounds"], [])

    def test_legacy_sound_keeps_exact_position_and_range(self):
        self.match.honest_info = False
        sound = self.hear((560, 400), (752, 400), "step")[0]
        self.assertEqual(sound["pos"], (752, 400))
        self.assertEqual(set(sound), {"pos", "type", "team", "age"})

    def test_step_volume_depends_on_actual_speed(self):
        dt = config.STEP_INTERVAL
        with patch("engine.physics.move_player", return_value=config.BASE_SPEED * dt):
            self.match._apply_action(self.source, {"move": (1, 0)}, dt)
        full_volume = self.match.sounds[-1]["volume"]
        self.match.sounds.clear()
        with patch("engine.physics.move_player", return_value=config.BASE_SPEED * 0.6 * dt):
            self.match._apply_action(self.source, {"move": (1, 0)}, dt)
        self.assertLess(self.match.sounds[-1]["volume"], full_volume)
        self.match.sounds.clear()
        with patch("engine.physics.move_player", return_value=config.BASE_SPEED * 0.3 * dt):
            self.match._apply_action(self.source, {"move": (1, 0)}, dt)
        self.assertEqual(self.match.sounds, [])

    def test_walk_and_crouch_affect_speed_spread_and_steps(self):
        distance = {}
        spread = {}
        sounds = {}
        for stance, flags in (("run", {}), ("walk", {"walk": True}),
                              ("crouch", {"crouch": True, "walk": True})):
            with self.subTest(stance=stance):
                put(self.source, 1030, 115)
                self.source.step_timer = 0.0
                self.match.sounds.clear()
                start = self.source.pos
                self.match._apply_action(self.source, {"move": (1, 0), **flags},
                                         config.STEP_INTERVAL)
                state = self.match.state_builder.build(self.source)
                distance[stance] = self.source.pos[0] - start[0]
                spread[stance] = state["me"]["spread_deg"]
                sounds[stance] = list(self.match.sounds)
                self.assertEqual(state["me"]["crouching"], stance == "crouch")
                self.assertEqual(state["me"]["walking"], stance == "walk")
                self.assertAlmostEqual(state["me"]["move_speed"], self.source.speed)
                self.assertAlmostEqual(combat.spread_preview(self.source), spread[stance])
        self.assertAlmostEqual(distance["walk"] / distance["run"], config.WALK_SPEED_MULT)
        self.assertAlmostEqual(distance["crouch"] / distance["run"], config.CROUCH_SPEED_MULT)
        self.assertGreater(spread["run"], spread["walk"])
        self.assertGreater(spread["walk"], spread["crouch"])
        self.assertLess(sounds["walk"][0]["volume"], sounds["run"][0]["volume"])
        self.assertEqual(sounds["crouch"], [])

    def test_stances_reset_and_apply_to_actual_shots(self):
        from engine.weapons import current_spread

        with patch("engine.combat.current_spread", wraps=current_spread) as spread:
            self.match._apply_action(self.source, {"crouch": True, "shoot": True}, 0.01)
        self.assertTrue(spread.call_args.args[3])
        self.match._start_round(2)
        self.assertFalse(self.source.crouching)
        self.assertFalse(self.source.walking)
        self.match._apply_action(self.source, {"walk": True}, 0.01)
        self.match._apply_action(self.source, {}, 0.01)
        self.assertFalse(self.source.walking)

    def test_stance_persists_between_bot_decisions(self):
        self.source.runner.bot.update = lambda state: {"walk": True, "move": (1, 0)}
        self.match.tick_count = (-self.source.index) % config.BOT_THINK_INTERVAL
        self.match._update_players(0.01)
        self.assertTrue(self.source.walking)
        self.source.runner.bot.update = lambda state: {}
        self.match.tick_count += 1
        self.match._update_players(0.01)
        self.assertTrue(self.source.walking)


if __name__ == "__main__":
    unittest.main()
