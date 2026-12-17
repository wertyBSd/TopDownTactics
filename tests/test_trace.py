import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from engine import config
from engine.loader import discover_bots
from engine.map import Cover, GameMap, Ladder, Site
from engine.match import Match
from engine.replay import verify_replay
from engine.sandbox import BotRunner, BotTimeout
from engine.trace import TraceWriter
from tests.helpers import IdleBot, make_spec


def legacy_observations(entries):
    legacy_collapse(entries)
    for entry in entries:
        state = entry.get("state") if entry["type"] == "call" else (
            entry.get("state_after") if entry["type"] == "return" else None)
        if state is not None:
            for key in ("levels", "ladders", "nav_ground"):
                state.pop(key, None)
            state["me"].pop("level", None)
            for player in state["enemies"] + state["teammates"]:
                player.pop("level", None)
            for item in state["ground_weapons"]:
                item.pop("level", None)
            for site in state["sites"]:
                site.pop("level", None)
            state["bomb"].pop("level", None)
            if state["hostage"] is not None:
                state["hostage"].pop("level", None)
            for door in state["doors"]:
                door.pop("level", None)
        if entry["type"] == "world":
            for signature in entry["state"]["door_signatures"].values():
                del signature[2:]
            for item in entry["state"]["dropped_weapons"]:
                item.pop("level", None)
            entry["state"]["bomb"].pop("level", None)
            if entry["state"]["hostage"] is not None:
                entry["state"]["hostage"].pop("level", None)
            for door in entry["state"]["doors"]:
                door.pop("level", None)


def legacy_object_levels(entries):
    legacy_collapse(entries)
    for entry in entries:
        state = entry.get("state") if entry["type"] == "call" else (
            entry.get("state_after") if entry["type"] == "return" else None)
        if state is not None:
            for site in state["sites"]:
                site.pop("level", None)
            state["bomb"].pop("level", None)
            if state["hostage"] is not None:
                state["hostage"].pop("level", None)
            for door in state["doors"]:
                door.pop("level", None)
        if entry["type"] == "world":
            entry["state"]["bomb"].pop("level", None)
            if entry["state"]["hostage"] is not None:
                entry["state"]["hostage"].pop("level", None)
            for door in entry["state"]["doors"]:
                door.pop("level", None)


def legacy_collapse(entries):
    for entry in entries:
        state = entry.get("state") if entry["type"] == "call" else (
            entry.get("state_after") if entry["type"] == "return" else None)
        if state is not None:
            state.pop("rubble", None)
            state["rules"]["cover_materials"].pop("support", None)
        if entry["type"] == "world":
            entry["state"].pop("rubble", None)
            entry["state"].pop("known_rubble", None)
            for cover in entry["state"]["covers"]:
                cover.pop("collapse_cells", None)


class TraceTests(unittest.TestCase):
    def test_trace_replays_version_nine_with_legacy_action_order(self):
        class DuelBot(IdleBot):
            def update(self, state):
                target = (1080, 115) if state["me"]["team"] == "alpha" else (1030, 115)
                return {"aim": target, "shoot": True}

        game_map = GameMap(attack_spawns=[(1030, 115)], defense_spawns=[(1080, 115)])
        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=10, WINS_TO_WIN=1):
            path = Path(directory) / "legacy.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha", DuelBot), make_spec("beta", DuelBot),
                              team_size=1, seed=12, game_map=game_map, trace=trace)
                match._legacy_action_order = True
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            entries[0]["world_snapshots"] = 9
            calls = [entry for entry in entries if entry["type"] == "call"
                     and entry["method"] == "update"]
            self.assertTrue(any(entry["player"] == 0 for entry in calls))
            self.assertTrue(any(entry["player"] == 1 for entry in calls))
            self.assertTrue(any(entry["type"] == "world"
                                and any(not player["alive"] for player in entry["state"]["players"])
                                for entry in entries))
            path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
            self.assertEqual(verify_replay(path)["score"], list(result.score))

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
                self.assertEqual(main.main(["--verify-trace", str(path)]), 0)
                entries = [json.loads(line) for line in original.splitlines()]
                entries[0]["world_snapshots"] = 1
                legacy_observations(entries)
                for entry in entries:
                    if entry["type"] == "world":
                        entry["state"].pop("levels")
                        entry["state"].pop("ladders")
                        for player in entry["state"]["players"]:
                            player.pop("level")
                path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
                self.assertEqual(main.main(["--verify-trace", str(path)]), 0)
                entries = [json.loads(line) for line in original.splitlines()]
                entries[0]["world_snapshots"] = 2
                legacy_observations(entries)
                for entry in entries:
                    if entry["type"] == "world":
                        for player in entry["state"]["players"]:
                            player.pop("level")
                path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
                self.assertEqual(main.main(["--verify-trace", str(path)]), 0)
                entries = [json.loads(line) for line in original.splitlines()]
                legacy_observations(entries)
                entries[0].pop("initial_failures")
                entries[0].pop("world_snapshots")
                entries = [entry for entry in entries if entry["type"] != "world"]
                for entry in entries:
                    if entry["type"] == "return":
                        for key in ("runner_errors", "last_error", "dead", "disabled"):
                            entry.pop(key)
                path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
                self.assertEqual(main.main(["--verify-trace", str(path)]), 0)
                entries = [json.loads(line) for line in original.splitlines()]
                call = next(entry for entry in entries if entry["type"] == "call")
                call["state"]["me"]["hp"] = -1
                path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
                self.assertEqual(main.main(["--verify-trace", str(path)]), 2)
                entries = [json.loads(line) for line in original.splitlines()]
                world = next(entry for entry in entries if entry["type"] == "world")
                world["state"]["players"][0]["hp"] = -1
                path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
                self.assertEqual(main.main(["--verify-trace", str(path)]), 2)
                entries = [json.loads(line) for line in original.splitlines()]
                entries[-1]["result"]["score"] = [999, 999]
                path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
                self.assertEqual(main.main(["--verify-trace", str(path)]), 2)
                path.write_text("\n".join(original.splitlines()[:-1]) + "\n", encoding="utf-8")
                self.assertEqual(main.main(["--verify-trace", str(path)]), 2)
            events = [json.loads(line) for line in original.splitlines()]
            self.assertEqual(events[0]["type"], "header")
            self.assertEqual((events[0]["format_version"], events[0]["seed"]), (1, 12))
            self.assertEqual(events[0]["teams"], ["alpha", "beta"])
            self.assertEqual(events[-1]["type"], "result")
            self.assertTrue(any(event["type"] == "world" for event in events))
            calls = [event for event in events if event["type"] in ("call", "return")]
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
            self.assertEqual(main.main(["--verify-trace", "unused.jsonl", "--seed", "1"]), 2)

    def test_trace_replays_setup_failure(self):
        class BadBot(IdleBot):
            def setup(self, info):
                raise ValueError("failed")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            specs = [make_spec("broken", BadBot), make_spec("idle")]
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "_save_report", return_value=Path("report.txt")), \
                 contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(["--match", "broken", "idle", "--trace", str(path)]), 0)
                self.assertEqual(main.main(["--verify-trace", str(path)]), 0)

    def test_trace_replays_constructor_failure(self):
        class BadBot(IdleBot):
            def __init__(self):
                raise ValueError("constructor failed")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            specs = [make_spec("broken", BadBot), make_spec("idle")]
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "_save_report", return_value=Path("report.txt")), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(["--match", "broken", "idle", "--trace", str(path)]), 0)
                self.assertEqual(main.main(["--verify-trace", str(path)]), 0)

    def test_trace_replays_update_failures_and_timeouts(self):
        class BadBot(IdleBot):
            def update(self, state):
                raise ValueError("update failed")

        original_call = BotRunner.call

        def late_timeout(runner, method, *args, **kwargs):
            if runner.team == "broken" and method == "update":
                runner.timed_out = True
                runner.last_error = "timeout"
                raise BotTimeout()
            return original_call(runner, method, *args, **kwargs)

        for bot, timeout in ((BadBot, False), (IdleBot, True)):
            with self.subTest(timeout=timeout), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "trace.jsonl"
                specs = [make_spec("broken", bot), make_spec("idle")]
                with patch.object(main, "discover_bots", return_value=specs), \
                     patch.object(main, "_save_report", return_value=Path("report.txt")), \
                     patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2, WINS_TO_WIN=1), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    if timeout:
                        with patch.object(BotRunner, "call", late_timeout):
                            self.assertEqual(main.main(["--match", "broken", "idle", "--trace", str(path)]), 0)
                    else:
                        self.assertEqual(main.main(["--match", "broken", "idle", "--trace", str(path)]), 0)
                    self.assertEqual(main.main(["--verify-trace", str(path)]), 0)

    def test_trace_replays_real_bots_with_random_active_site(self):
        specs = [spec for spec in discover_bots() if spec.name in ("greedy_bot", "turtle_bot")]
        self.assertEqual(len(specs), 2)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            with patch.object(main, "discover_bots", return_value=specs), \
                 patch.object(main, "_save_report", return_value=Path("report.txt")), \
                 patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2, WINS_TO_WIN=1), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main.main(["--match", "greedy_bot", "turtle_bot", "--seed", "8",
                                            "--site-policy", "random", "--trace", str(path)]), 0)
                self.assertEqual(main.main(["--verify-trace", str(path)]), 0)

    def test_trace_preserves_elevated_map_metadata(self):
        levels = [[0] * 40 for _ in range(24)]
        levels[3][8] = 1
        game_map = GameMap(levels=levels, ladders=[Ladder("stairs", (7, 3), (8, 3))])
        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.05, WINS_TO_WIN=1):
            path = Path(directory) / "trace.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                              seed=12, game_map=game_map, trace=trace)
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            self.assertEqual(verify_replay(path)["score"], list(result.score))

    def test_trace_replays_ladder_transition(self):
        class ClimbingBot(IdleBot):
            def __init__(self):
                self.climbed = False

            def update(self, state):
                if not self.climbed:
                    self.climbed = True
                    return {"climb": "stairs"}
                return {}

        levels = [[0] * 40 for _ in range(24)]
        levels[3][8] = 1
        game_map = GameMap(levels=levels, ladders=[Ladder("stairs", (7, 3), (8, 3))],
                           attack_spawns=[(240, 112)], defense_spawns=[(57.6, 611.2)])
        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2, WINS_TO_WIN=1):
            path = Path(directory) / "trace.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha", ClimbingBot), make_spec("beta"), team_size=1,
                              seed=12, game_map=game_map, trace=trace)
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(event["type"] == "world" and
                                any(player["level"] == 1 for player in event["state"]["players"])
                                for event in entries))
            self.assertEqual(verify_replay(path)["score"], list(result.score))

    def test_trace_replays_legacy_surface_movement(self):
        class WalkingBot(IdleBot):
            def update(self, state):
                return {"move": (1, 0)}

        levels = [[0] * 40 for _ in range(24)]
        levels[3][8] = 1
        game_map = GameMap(levels=levels, attack_spawns=[(240, 112)],
                           defense_spawns=[(57.6, 611.2)])
        game_map._legacy_surface = True
        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2, WINS_TO_WIN=1):
            path = Path(directory) / "trace.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha", WalkingBot), make_spec("beta"), team_size=1,
                              seed=12, game_map=game_map, trace=trace)
                match._legacy_action_order = True
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            entries[0]["world_snapshots"] = 3
            legacy_observations(entries)
            entries[0]["map"].pop("attack_spawn_levels")
            entries[0]["map"].pop("defense_spawn_levels")
            path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
            self.assertEqual(verify_replay(path)["score"], list(result.score))

    def test_trace_replays_legacy_dropped_weapon(self):
        class DroppingBot(IdleBot):
            def update(self, state):
                return {"drop": True}

        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.1, WINS_TO_WIN=1):
            path = Path(directory) / "trace.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha", DroppingBot), make_spec("beta"), team_size=1,
                              seed=12, trace=trace)
                match._legacy_interactions = True
                match._legacy_action_order = True
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            entries[0]["world_snapshots"] = 5
            legacy_object_levels(entries)
            found = False
            for entry in entries:
                if entry["type"] == "world":
                    for item in entry["state"]["dropped_weapons"]:
                        found = True
                        item.pop("level")
            self.assertTrue(found)
            path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
            self.assertEqual(verify_replay(path)["score"], list(result.score))

    def test_trace_replays_bomb_on_upper_floor(self):
        class Planter(IdleBot):
            def update(self, state):
                return {"plant": True}

        levels = [[0] * 40 for _ in range(24)]
        levels[3][8] = 1
        game_map = GameMap(levels=levels, attack_spawns=[(272, 112)], attack_spawn_levels=[1],
                           defense_spawns=[(57.6, 611.2)],
                           sites=[Site("A", 272, 112, 40, 1)])
        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.2,
                            PLANT_TIME=0.03, BOMB_TIMER=0.1, WINS_TO_WIN=1):
            path = Path(directory) / "trace.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha", Planter), make_spec("beta"), team_size=1,
                              seed=12, game_map=game_map, trace=trace)
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(event["type"] == "world" and
                                event["state"]["bomb"]["state"] == "planted" and
                                event["state"]["bomb"]["level"] == 1 for event in entries))
            self.assertTrue(any(event["type"] == "world" and
                                any("visible_to" in item for item in event["state"]["events"])
                                for event in entries))
            self.assertEqual(verify_replay(path)["score"], list(result.score))

    def test_trace_replays_pre_door_level_observations(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=0.05, WINS_TO_WIN=1):
            path = Path(directory) / "trace.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha"), make_spec("beta"), team_size=1,
                              seed=12, honest_info=False, trace=trace)
                match._legacy_action_order = True
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            original = path.read_text(encoding="utf-8")
            entries = [json.loads(line) for line in original.splitlines()]
            entries[0]["world_snapshots"] = 8
            legacy_collapse(entries)
            path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
            self.assertEqual(verify_replay(path)["score"], list(result.score))
            entries = [json.loads(line) for line in original.splitlines()]
            entries[0]["world_snapshots"] = 7
            legacy_collapse(entries)
            for entry in entries:
                if entry["type"] == "world":
                    doors = entry["state"]["doors"]
                elif entry["type"] in ("call", "return"):
                    state = entry["state"] if entry["type"] == "call" else entry["state_after"]
                    doors = state["doors"]
                else:
                    continue
                for door in doors:
                    door.pop("level")
            path.write_text("".join(json.dumps(entry) + "\n" for entry in entries),
                            encoding="utf-8")
            self.assertEqual(verify_replay(path)["score"], list(result.score))

    def test_trace_replays_collapse_and_relocated_bomb(self):
        class Shooter(IdleBot):
            def update(self, state):
                return {"aim": (720, 80), "shoot": True}

        game_map = GameMap(covers=[Cover("support", 21, 2, "support", ((22, 2),))],
                           attack_spawns=[(720, 80)], defense_spawns=[(656, 80)])
        with tempfile.TemporaryDirectory() as directory, \
             patch.multiple(config, BUY_TIME=0.01, ROUND_TIME=3, WINS_TO_WIN=1):
            path = Path(directory) / "trace.jsonl"
            with path.open("w", encoding="utf-8") as stream:
                trace = TraceWriter(stream)
                match = Match(make_spec("alpha"), make_spec("beta", Shooter), team_size=1,
                              seed=12, game_map=game_map, trace=trace)
                try:
                    result = match.run_to_end()
                    trace.write("result", result=result.to_dict(), bot_failures=match.bot_failures)
                finally:
                    match.close()
            entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(event["type"] == "world" and
                                event["state"]["rubble"] == [[22, 2]] for event in entries))
            self.assertTrue(any(event["type"] == "world" and
                                event["state"]["bomb"]["state"] == "dropped" and
                                [event["state"]["bomb"]["x"], event["state"]["bomb"]["y"]] != [720, 80]
                                for event in entries))
            self.assertEqual(verify_replay(path)["score"], list(result.score))


if __name__ == "__main__":
    unittest.main()
