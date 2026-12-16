import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from engine import config
from tests.helpers import IdleBot, make_spec


class TraceTests(unittest.TestCase):
    def test_cli_records_observations_actions_and_result_without_overwriting(self):
        class ActingBot(IdleBot):
            def on_round_start(self, state):
                state["bot_note"] = "changed"

            def update(self, state):
                return {"move": [1, 0]}

        specs = [make_spec("alpha", ActingBot), make_spec("beta")]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            args = ["--match", "alpha", "beta", "--seed", "12", "--trace", str(path)]
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "_save_report", return_value=Path("report.txt")), \
                 patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.05, WINS_TO_WIN=1), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(args), 0)
                original = path.read_text(encoding="utf-8")
                self.assertEqual(main.main(args), 2)
                self.assertEqual(path.read_text(encoding="utf-8"), original)
            events = [json.loads(line) for line in original.splitlines()]
            self.assertEqual(events[0]["type"], "header")
            self.assertEqual((events[0]["format_version"], events[0]["seed"]), (1, 12))
            self.assertEqual(events[0]["teams"], ["alpha", "beta"])
            self.assertEqual(events[-1]["type"], "result")
            calls = events[1:-1]
            self.assertEqual(len(calls) % 2, 0)
            for call, response in zip(calls[::2], calls[1::2]):
                self.assertEqual((call["type"], response["type"]), ("call", "return"))
                self.assertEqual((call["player"], call["method"]),
                                 (response["player"], response["method"]))
            changed = next(item for item in calls if item["type"] == "return"
                           and item["method"] == "on_round_start" and item["player"] == 0)
            self.assertEqual(changed["state_after"]["bot_note"], "changed")
            self.assertTrue(any(item["type"] == "return" and item["method"] == "update"
                                and item["value"] == {"move": [1, 0]} for item in calls))
            self.assertEqual(events[-1]["result"]["seed"], 12)

    def test_trace_requires_match(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["--trace", "unused.jsonl"]), 2)


if __name__ == "__main__":
    unittest.main()
