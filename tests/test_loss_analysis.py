import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import main
from engine.loss_analysis import analyze_losses, save_loss_analysis


class LossAnalysisTests(unittest.TestCase):
    def write_trace(self, directory, entries):
        path = Path(directory) / "match.jsonl"
        path.write_text("".join(json.dumps(entry) + "\n" for entry in entries),
                        encoding="utf-8")
        return path

    def entries(self):
        entries = [{"type": "header", "format_version": 1, "teams": ["alpha", "beta"]}]
        state = {
            "me": {"alive": True, "side": "defense", "team": "beta",
                   "name": "beta-1", "pos": [100, 100]},
            "bomb": {"state": "planted", "pos": [200, 200],
                     "knowledge": {"known": False}},
            "enemies": [],
        }
        for tick in (0, 60, 120, 180):
            entries.append({"type": "call", "tick": tick, "round": 1, "player": 1,
                            "method": "update", "state": state})
            entries.append({"type": "return", "tick": tick, "round": 1, "player": 1,
                            "method": "update", "value": {"move": [0, 0]}})
        return entries

    def test_completed_loss_and_sampled_observation(self):
        entries = self.entries()
        entries.append({"type": "result",
                        "result": {"winner": "alpha", "forfeits": {},
                                   "round_history": [
                                       {"round": 1, "winner": "alpha",
                                        "reason": "bomb_exploded"}]},
                        "bot_failures": []})
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_trace(directory, entries)
            report = analyze_losses(path)
            output = save_loss_analysis(path)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["match"]["winner"],
                             "alpha")
            with self.assertRaises(FileExistsError):
                save_loss_analysis(path)
        beta = report["teams"]["beta"]
        self.assertTrue(report["complete"])
        self.assertEqual(beta["round_end_reasons"], {"bomb_exploded": 1})
        self.assertEqual(beta["observations"][0]["category"], "defender_stationary")
        self.assertFalse(beta["observations"][0]["bomb_position_known"])
        self.assertEqual(report["teams"]["alpha"]["rounds_lost"], 0)

    def test_interrupted_world_reports_only_completed_rounds(self):
        entries = self.entries()
        entries.append({"type": "world", "state": {
            "round_results": [{"number": 1, "winner_team": 0, "reason": "bomb_exploded",
                               "duration": 12, "bomb_planted": True}]}})
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_trace(directory, entries)
            report = analyze_losses(path)
        self.assertFalse(report["complete"])
        self.assertIsNone(report["match"])
        self.assertEqual(report["teams"]["beta"]["rounds_lost"], 1)
        self.assertEqual(len(report["teams"]["beta"]["observations"]), 1)

    def test_interrupted_decision_log_does_not_invent_losses(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_trace(directory, self.entries())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main.main(["--analyze-losses", str(path)]), 0)
            report = json.loads(path.with_suffix(".losses.json").read_text(encoding="utf-8"))
        self.assertFalse(report["complete"])
        self.assertEqual(report["teams"]["beta"]["rounds_lost"], 0)
        self.assertEqual(report["teams"]["beta"]["observations"], [])

    def test_invalid_moves_are_not_reported_as_movement(self):
        entries = self.entries()
        for entry in entries:
            if entry["type"] == "return":
                entry["value"]["move"] = "invalid"
        entries.append({"type": "result", "result": {
            "round_history": [{"round": 1, "winner": "alpha", "reason": "time"}]},
            "bot_failures": []})
        with tempfile.TemporaryDirectory() as directory:
            report = analyze_losses(self.write_trace(directory, entries))
        self.assertEqual(report["teams"]["beta"]["observations"], [])

    def test_conflicting_cli_modes_are_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["--analyze-losses", "x", "--feedback-report", "x"]), 2)


if __name__ == "__main__":
    unittest.main()
