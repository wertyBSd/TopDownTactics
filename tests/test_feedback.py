import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from engine import config
from engine.feedback import FeedbackReportError, build_feedback_report, save_feedback_report
from engine.match import Match
from engine.trace import DecisionLogWriter
from tests.helpers import make_spec


class FeedbackReportTests(unittest.TestCase):
    def write_trace(self, directory, entries):
        path = Path(directory) / "match.jsonl"
        path.write_text(
            "".join(json.dumps(entry) + "\n" for entry in entries),
            encoding="utf-8",
        )
        return path

    @staticmethod
    def sample_entries():
        observation = {
            "me": {
                "id": 0, "name": "alpha-1", "team_index": 0, "side": "attack",
            },
            "known_enemies": [{"id": -1, "source": "heard"}],
            "sounds": [{"bearing": 0.4, "distance_band": "mid"}],
        }
        return [
            {
                "type": "header", "format_version": 1, "seed": 17,
                "teams": ["alpha", "beta"], "team_size": 1,
                "mode": "bomb", "honest_info": True,
                "map": {"tiles": [[0]], "sites": [{"name": "A"}]},
            },
            {
                "type": "call", "tick": 9, "round": 1, "player": 0,
                "method": "update", "state": observation,
            },
            {
                "type": "return", "tick": 9, "round": 1, "player": 0,
                "method": "update",
                "value": {"move": [1, 0], "radio": {"type": "contact"}},
                "errors": 0, "timeouts": 1, "timed_out": False,
                "runner_errors": 0, "last_error": None, "dead": False,
                "disabled": False, "duration_ms": 12.5,
            },
            {
                "type": "result",
                "result": {
                    "teams": ["alpha", "beta"], "score": [1, 0],
                    "winner": "alpha", "seed": 17, "round_history": [],
                },
                "bot_failures": [],
            },
        ]

    def test_build_report_preserves_observations_and_reports_only_available_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            trace = self.write_trace(directory, self.sample_entries())
            report = build_feedback_report(trace)

        self.assertEqual(report["match"]["seed"], 17)
        self.assertEqual(report["match"]["map"]["sites"][0]["name"], "A")
        self.assertEqual(report["match"]["result"]["winner"], "alpha")
        self.assertEqual(report["decisions"][0]["observation"]["sounds"][0]["bearing"], 0.4)
        self.assertEqual(report["decisions"][0]["action"]["move"], [1, 0])
        self.assertEqual(report["decisions"][0]["player"]["team"], "alpha")
        self.assertEqual(report["decisions"][0]["runner_status"]["timeouts"], 1)
        self.assertEqual(report["team_metrics"]["alpha"]["radio_attempts"], 1)
        self.assertEqual(report["team_metrics"]["beta"]["decision_calls"], 0)
        self.assertEqual(report["decisions"][0]["runner_status"]["duration_ms"], 12.5)
        self.assertEqual(report["team_metrics"]["alpha"]["update_duration_mean_ms"], 12.5)
        self.assertEqual(report["team_metrics"]["alpha"]["update_duration_p95_ms"], 12.5)
        self.assertIsNone(report["team_metrics"]["beta"]["update_duration_max_ms"])
        self.assertIn("decision_quality", report["metric_limits"])

    def test_save_uses_feedback_suffix_and_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            trace = self.write_trace(directory, self.sample_entries())
            output = save_feedback_report(trace)
            self.assertEqual(output.name, "match.feedback.json")
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["format_version"], 1)
            with self.assertRaises(FileExistsError):
                save_feedback_report(trace)

    def test_incomplete_or_unpaired_trace_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            entries = self.sample_entries()[:-1]
            trace = self.write_trace(directory, entries)
            with self.assertRaisesRegex(FeedbackReportError, "не содержит результата"):
                build_feedback_report(trace)

            entries = self.sample_entries()
            entries.pop(2)
            trace = self.write_trace(directory, entries)
            with self.assertRaisesRegex(FeedbackReportError, "незакрытыми вызовами"):
                build_feedback_report(trace)

    def test_cli_builds_report_without_loading_or_running_bots(self):
        with tempfile.TemporaryDirectory() as directory:
            trace = self.write_trace(directory, self.sample_entries())
            with contextlib.redirect_stdout(io.StringIO()), \
                    patch.object(main, "discover_bots") as discover:
                self.assertEqual(main.main(["--feedback-report", str(trace)]), 0)
            discover.assert_not_called()
            self.assertTrue(trace.with_suffix(".feedback.json").exists())

    def test_feedback_report_cannot_be_combined_with_match(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["--feedback-report", "trace.jsonl",
                                        "--match", "alpha", "beta"]), 2)

    def test_decision_log_records_observations_without_world_snapshots(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "decisions.jsonl"
            stream = path.open("x", encoding="utf-8")
            trace = DecisionLogWriter(stream, close_stream=True)
            match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                          seed=17, trace=trace)
            try:
                with patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.01,
                                    ROUND_END_TIME=0.01, WINS_TO_WIN=1):
                    match.run_to_end()
                match.write_trace_result()
            finally:
                match.close()

            entries = [json.loads(line) for line in path.read_text(
                encoding="utf-8").splitlines()]
            self.assertEqual(entries[0]["kind"], "decisions")
            self.assertEqual(entries[0]["world_snapshots"], 0)
            self.assertFalse(any(entry["type"] == "world" for entry in entries))
            update_returns = [
                entry for entry in entries
                if entry["type"] == "return" and entry["method"] == "update"
            ]
            self.assertTrue(update_returns)
            self.assertTrue(all(isinstance(entry["duration_ms"], (int, float))
                                for entry in update_returns))
            self.assertTrue(any(entry["type"] == "call" for entry in entries))
            report = build_feedback_report(path)
            self.assertEqual(report["match"]["result"]["seed"], 17)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(["--verify-trace", str(path)]), 2)

if __name__ == "__main__":
    unittest.main()
