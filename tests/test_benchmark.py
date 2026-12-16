import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from engine.benchmark import run_benchmark
from tests.helpers import make_spec
import main


class BenchmarkTests(unittest.TestCase):
    def test_seed_schedule_sides_and_summary(self):
        created = []

        class FakeMatch:
            def __init__(self, first, second, team_size, seed, honest_info):
                self.first = first
                self.second = second
                self.seed = seed
                self.honest_info = honest_info
                self.closed = False
                runner = SimpleNamespace(total_errors=0, timeouts=0)
                self.teams = [
                    SimpleNamespace(name=team.name, players=[SimpleNamespace(runner=runner)],
                                    bundle=SimpleNamespace(errors=[], constructor_timeouts=0))
                    for team in (first, second)
                ]
                self.buy_log = [{"team": first.name, "item": " ARMOR ", "ok": True}]
                created.append(self)

            def run_to_end(self):
                result = {"teams": [self.first.name, self.second.name],
                          "score": [11, 5], "winner": self.first.name, "draw": False}
                return SimpleNamespace(to_dict=lambda: result)

            def close(self):
                self.closed = True

        with patch("engine.benchmark.Match", FakeMatch):
            report = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 10, 2, False)
        self.assertEqual([(m.first.name, m.seed) for m in created],
                         [("alpha", 10), ("beta", 10), ("alpha", 11), ("beta", 11)])
        self.assertTrue(all(m.closed and not m.honest_info for m in created))
        self.assertEqual(report["summary"]["alpha"]["wins"], 2)
        self.assertEqual(report["summary"]["alpha"]["win_rate"], 0.5)
        self.assertEqual(report["summary"]["alpha"]["win_rate_ci95"], [0.5, 0.5])
        self.assertEqual(report["summary"]["alpha"]["round_diff_median"], 0)
        self.assertEqual(report["summary"]["alpha"]["spending"], 2 * 650)
        with patch("engine.benchmark.Match", FakeMatch):
            single = run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 10, 1)
        self.assertIsNone(single["summary"]["alpha"]["win_rate_ci95"])

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 1, 0)
        with self.assertRaises(ValueError):
            run_benchmark(make_spec("alpha"), make_spec("alpha"), 3, 1, 1)

    def test_cli_passes_benchmark_arguments(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        with patch.object(main, "discover_bots", return_value=specs), \
             patch.object(main, "run_headless_benchmark", return_value=0) as run:
            self.assertEqual(main.main(["--bench", "alpha", "beta", "--seed", "4",
                                        "--bench-seeds", "20", "--legacy-info"]), 0)
        self.assertEqual(run.call_args.args[1].bench, ["alpha", "beta"])
        self.assertEqual(run.call_args.args[1].seed, 4)
        self.assertTrue(run.call_args.args[1].legacy_info)

    def test_cli_writes_new_reports_without_overwriting(self):
        specs = [make_spec("alpha"), make_spec("beta")]
        report = {"summary": {"alpha": {"wins": 1}}}
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "run_benchmark", return_value=report), \
                 patch.object(main.config, "REPORTS_DIR", Path(directory)), \
                 patch.object(main.time, "strftime", return_value="fixed"), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main.main(["--bench", "alpha", "beta"]), 0)
                self.assertEqual(main.main(["--bench", "alpha", "beta"]), 0)
            paths = sorted(Path(directory).glob("*.json"))
            self.assertEqual(len(paths), 2)
            self.assertEqual(json.loads(paths[0].read_text(encoding="utf-8")), report)

    def test_match_is_closed_if_simulation_fails(self):
        with patch("engine.benchmark.Match") as match:
            match.return_value.run_to_end.side_effect = RuntimeError("failed")
            with self.assertRaises(RuntimeError):
                run_benchmark(make_spec("alpha"), make_spec("beta"), 3, 1, 1)
            match.return_value.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
