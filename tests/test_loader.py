import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from engine.loader import TeamSpec, discover_bots, find_bot_class, instantiate_team
from engine.sandbox import BotLog, BotRunner
from engine.round import LIVE
from tests.helpers import make_match, make_spec

GOOD_BOT = '''
class Bot:
    def setup(self, info):
        self.info = info

    def on_round_start(self, state):
        pass

    def buy(self, state):
        return []

    def update(self, state):
        return {}
'''

FALLBACK_BOT = '''
class MyBot:
    def update(self, state):
        return {"ok": True}
'''

NO_CLASS = "VALUE = 1\n"

BROKEN = 'raise RuntimeError("boom at import")\n'


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "good_bot.py").write_text(GOOD_BOT, encoding="utf-8")
        (self.dir / "fallback_bot.py").write_text(FALLBACK_BOT, encoding="utf-8")
        (self.dir / "no_class.py").write_text(NO_CLASS, encoding="utf-8")
        (self.dir / "broken_import.py").write_text(BROKEN, encoding="utf-8")
        (self.dir / "template_bot.py").write_text(GOOD_BOT, encoding="utf-8")
        (self.dir / "_private.py").write_text(GOOD_BOT, encoding="utf-8")
        (self.dir / "__init__.py").write_text("", encoding="utf-8")
        (self.dir / "notes.txt").write_text("не бот", encoding="utf-8")
        self.log = BotLog(self.dir / "errors.log")

    def tearDown(self):
        self.tmp.cleanup()

    def _discover(self):
        with mock.patch("engine.loader.get_log", return_value=self.log):
            return discover_bots(self.dir)

    def test_ignores_infrastructure_files(self):
        names = [spec.name for spec in self._discover()]
        self.assertEqual(names, ["broken_import", "fallback_bot", "good_bot", "no_class"])

    def test_good_bot_loads(self):
        specs = {spec.name: spec for spec in self._discover()}
        self.assertTrue(specs["good_bot"].ok)
        self.assertFalse(specs["good_bot"].load_error)
        self.assertTrue(callable(specs["good_bot"].bot_class))

    def test_fallback_class_with_update(self):
        specs = {spec.name: spec for spec in self._discover()}
        self.assertTrue(specs["fallback_bot"].ok)
        self.assertEqual(specs["fallback_bot"].bot_class.__name__, "MyBot")

    def test_missing_class_is_reported(self):
        specs = {spec.name: spec for spec in self._discover()}
        self.assertFalse(specs["no_class"].ok)
        self.assertIn("AttributeError", specs["no_class"].load_error)

    def test_import_error_does_not_raise(self):
        specs = {spec.name: spec for spec in self._discover()}
        self.assertFalse(specs["broken_import"].ok)
        self.assertIn("RuntimeError", specs["broken_import"].load_error)
        self.assertIn("boom at import", specs["broken_import"].load_error)

    def test_missing_directory(self):
        self.assertEqual(discover_bots(self.dir / "nope"), [])

    def test_find_bot_class_prefers_bot(self):
        class Module:
            class Bot:
                def update(self, state):
                    return {}

            class Other:
                def update(self, state):
                    return {}

        self.assertEqual(find_bot_class(Module).__name__, "Bot")


class GoodBot:
    instances = []

    def __init__(self):
        self.setup_info = None
        GoodBot.instances.append(self)

    def setup(self, info):
        self.setup_info = info

    def update(self, state):
        return {}


class BadCtor:
    def __init__(self):
        raise RuntimeError("не создаётся")

    def update(self, state):
        return {}


class SlowCtor:
    def __init__(self):
        time.sleep(0.2)

    def update(self, state):
        return {}


class InstantiateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = BotLog(Path(self.tmp.name) / "errors.log")

    def tearDown(self):
        self.tmp.cleanup()

    def _instantiate(self, spec, size, timeout=0.05):
        with mock.patch("engine.sandbox.get_log", return_value=self.log), \
                mock.patch("engine.loader.get_log", return_value=self.log):
            return instantiate_team(spec, size, seed=11, timeout=timeout)

    def test_creates_requested_number_and_calls_setup(self):
        GoodBot.instances = []
        spec = TeamSpec("good", Path("good.py"), bot_class=GoodBot)
        bundle = self._instantiate(spec, 3)
        self.assertEqual(len(bundle.runners), 3)
        self.assertTrue(bundle.active)
        self.assertEqual(len(GoodBot.instances), 3)
        for index, runner in enumerate(bundle.runners):
            self.assertIsNotNone(runner.bot)
            self.assertEqual(runner.bot.setup_info["team"], "good")
            self.assertEqual(runner.bot.setup_info["index"], index)
            self.assertEqual(runner.bot.setup_info["team_size"], 3)
            self.assertEqual(runner.bot.setup_info["seed"], 11)

    def test_broken_constructor_becomes_empty_runner(self):
        spec = TeamSpec("bad", Path("bad.py"), bot_class=BadCtor)
        bundle = self._instantiate(spec, 2)
        self.assertEqual(len(bundle.runners), 2)
        self.assertTrue(all(r.bot is None for r in bundle.runners))
        self.assertFalse(bundle.active)
        self.assertEqual(len(bundle.errors), 2)
        self.assertIn("не создаётся", bundle.errors[0])

    def test_slow_constructor_times_out(self):
        spec = TeamSpec("slow", Path("slow.py"), bot_class=SlowCtor)
        bundle = self._instantiate(spec, 1, timeout=0.01)
        self.assertIsNone(bundle.runners[0].bot)
        self.assertFalse(bundle.active)
        self.assertIn("конструктор", bundle.errors[0])
        self.assertEqual(bundle.constructor_timeouts, 1)

    def test_missing_class(self):
        spec = TeamSpec("none", Path("none.py"), load_error="нет класса")
        bundle = self._instantiate(spec, 2)
        self.assertFalse(bundle.active)
        self.assertEqual(bundle.runners, [])
        self.assertIn("нет класса", bundle.errors[0])


class FailingBot:
    def __init__(self):
        self.calls = 0

    def update(self, state):
        self.calls += 1
        raise ValueError("плохой бот")


class HangingBot:
    def update(self, state):
        total = 0
        while True:               # настоящий «зависший» бот
            total += 1
            total -= 1


class EchoBot:
    def update(self, state):
        return {"echo": state}


class BotRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = BotLog(Path(self.tmp.name) / "errors.log")
        self.patches = [
            mock.patch("engine.sandbox.get_log", return_value=self.log),
            mock.patch("engine.loader.get_log", return_value=self.log),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def test_no_bot_returns_none(self):
        runner = BotRunner(None, "empty", 0)
        self.assertIsNone(runner.call("update", {}))
        self.assertFalse(runner.dead)
        runner.close()

    def test_missing_method_returns_none(self):
        runner = BotRunner(EchoBot(), "echo", 0)
        self.assertIsNone(runner.call("no_such_method"))

    def test_successful_call(self):
        runner = BotRunner(EchoBot(), "echo", 0)
        value = runner.call("update", {"a": 1})
        self.assertEqual(value, {"echo": {"a": 1}})
        self.assertFalse(runner.disabled)
        self.assertFalse(runner.dead)
        self.assertGreaterEqual(runner.last_call_duration, 0.0)
        self.assertEqual(runner.decision_calls, 1)
        self.assertEqual(runner.decision_duration, runner.last_call_duration)

    def test_decision_timing_counts_failures_but_not_missing_or_other_methods(self):
        class OtherBot:
            def other(self):
                return True

        other = BotRunner(OtherBot(), "other", 0)
        self.assertTrue(other.call("other"))
        self.assertEqual(other.decision_calls, 0)
        runner = BotRunner(FailingBot(), "boom", 0)
        runner.call("missing")
        self.assertEqual(runner.decision_calls, 0)
        runner.call("update", {})
        self.assertEqual(runner.decision_calls, 1)
        self.assertEqual(runner.decision_duration, runner.last_call_duration)
        runner.call("update", {})
        self.assertEqual(runner.decision_calls, 1)

    def test_error_disables_for_round_only(self):
        bot = FailingBot()
        runner = BotRunner(bot, "boom", 0)
        self.assertIsNone(runner.call("update", {}))
        self.assertTrue(runner.disabled)
        self.assertFalse(runner.dead)
        self.assertEqual(runner.errors, 1)
        self.assertIn("ValueError", runner.last_error)
        # Пока раунд не сменился, бот не вызывается.
        self.assertIsNone(runner.call("update", {}))
        self.assertEqual(bot.calls, 1)
        runner.new_round()
        self.assertFalse(runner.disabled)
        self.assertIsNone(runner.call("update", {}))
        self.assertEqual(bot.calls, 2)
        runner.close()

    def test_too_many_errors_kill_bot_for_match(self):
        bot = FailingBot()
        runner = BotRunner(bot, "boom", 0)
        for _ in range(8):
            runner.new_round()
            runner.call("update", {})
        self.assertTrue(runner.dead)
        calls = bot.calls
        self.assertIsNone(runner.call("update", {}))
        self.assertEqual(bot.calls, calls)
        runner.close()

    def test_timeout_marks_bot_dead(self):
        runner = BotRunner(HangingBot(), "hang", 0, timeout=0.01)
        started = time.perf_counter()
        self.assertIsNone(runner.call("update", {}))
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 0.15)
        self.assertTrue(runner.dead)
        self.assertEqual(runner.timeouts, 1)
        self.assertEqual(runner.decision_calls, 1)
        self.assertGreaterEqual(runner.decision_duration, 0.01)
        self.assertIn("лимит", runner.last_error)
        runner.close()

    def test_errors_are_logged(self):
        runner = BotRunner(FailingBot(), "logger", 0)
        runner.call("update", {})
        text = (Path(self.tmp.name) / "errors.log").read_text(encoding="utf-8")
        self.assertIn("logger::update", text)
        self.assertIn("ValueError", text)
        runner.close()

    def test_match_survives_hanging_bot(self):
        match = make_match(team_a=make_spec("hang", HangingBot))
        try:
            match.round_state.phase = LIVE
            match.round_state.time_left = 50.0
            match.tick_count = 2      # следующий тик вызовет update у pid 0
            started = time.perf_counter()
            match.tick()
            elapsed = time.perf_counter() - started
            self.assertLess(elapsed, 0.3)
            runner = match.teams[0].players[0].runner
            self.assertTrue(runner.dead)
            self.assertTrue(match.finished)
            self.assertEqual(match.winner, 1)
            self.assertIn("hang", match.forfeits)
            tick_count = match.tick_count
            match.tick()
            self.assertEqual(match.tick_count, tick_count)
        finally:
            match.close()


if __name__ == "__main__":
    unittest.main()
