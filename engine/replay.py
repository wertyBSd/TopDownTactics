"""Проверка воспроизведения JSONL-журнала без запуска исходных ботов."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TextIO

from .loader import TeamSpec
from .map import TILE, Cover, Door, GameMap, Ladder, Site
from .match import Match
from .scenarios import ScenarioBomb, ScenarioLoadout
from .trace import WORLD_SNAPSHOT_VERSION, world_snapshot


class ReplayError(ValueError):
    """Журнал повреждён или симуляция не совпадает с записью."""


class _Playback:
    def __init__(self, stream: TextIO) -> None:
        self.stream = stream
        self.line = 0

    def next(self) -> dict:
        line = self.stream.readline()
        self.line += 1
        if not line:
            raise ReplayError(f"неожиданный конец журнала на строке {self.line}")
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ReplayError(f"неверный JSON на строке {self.line}: {exc}") from exc
        if not isinstance(event, dict):
            raise ReplayError(f"строка {self.line}: ожидался объект")
        return event

    def call(self, player, method: str, state: dict) -> tuple[object, dict]:
        call = self.next()
        if call.get("type") == "result":
            raise ReplayError("воспроизведение технических поражений пока не поддерживается")
        if (call.get("type") != "call" or call.get("player") != player.pid or
                call.get("method") != method or call.get("tick") != state["tick"] or
                call.get("round") != state["round"]["number"]):
            raise ReplayError(f"строка {self.line}: неожиданный вызов {player.name}::{method}")
        actual = json.loads(json.dumps(state, ensure_ascii=False, allow_nan=False))
        if call.get("state") != actual:
            raise ReplayError(f"строка {self.line}: наблюдение {player.name}::{method} отличается")
        response = self.next()
        if (response.get("type") != "return" or response.get("player") != player.pid or
                response.get("method") != method or response.get("tick") != call["tick"] or
                response.get("round") != call["round"]):
            raise ReplayError(f"строка {self.line}: ответ не соответствует вызову")
        after = response.get("state_after")
        if (not isinstance(after, dict) or "value" not in response or
                type(response.get("errors")) is not int or
                type(response.get("timeouts")) is not int or
                type(response.get("timed_out")) is not bool):
            raise ReplayError(f"строка {self.line}: неполный ответ")
        if after != actual:
            state.clear()
            state.update(after)
        return response["value"], response

    def check_world(self, match: Match, version: int) -> None:
        event = self.next()
        if event.get("type") != "world":
            raise ReplayError(f"строка {self.line}: ожидался снимок мира")
        actual = json.loads(json.dumps(world_snapshot(match, version), ensure_ascii=False, allow_nan=False))
        if event.get("state") != actual:
            raise ReplayError(f"строка {self.line}: состояние мира отличается")


class _ReplayBot:
    def setup(self, info: dict) -> None:
        pass


class _ReplayMatch(Match):
    def __init__(self, playback: _Playback, initial_failures, world_snapshots, *args, **kwargs) -> None:
        self.playback = playback
        self.initial_failures = initial_failures
        self.world_snapshots = world_snapshots
        self._legacy_observations = world_snapshots is None or world_snapshots < 5
        self._legacy_interactions = world_snapshots is None or world_snapshots < 6
        self._legacy_object_levels = world_snapshots is None or world_snapshots < 7
        self._legacy_door_levels = world_snapshots is None or world_snapshots < 8
        self._legacy_collapse_observations = world_snapshots is None or world_snapshots < 9
        self._legacy_action_order = world_snapshots is None or world_snapshots < 10
        super().__init__(*args, **kwargs)
        if self.world_snapshots:
            self.playback.check_world(self, self.world_snapshots)

    def _create_players(self, team_a, team_b) -> None:
        super()._create_players(team_a, team_b)
        if self.initial_failures is None:
            return
        if len(self.initial_failures) != len(self.teams):
            raise ReplayError("неверное число команд в initial_failures")
        for team, saved in zip(self.teams, self.initial_failures):
            team.bundle.errors = list(saved["bundle_errors"])
            team.bundle.constructor_timeouts = saved["constructor_timeouts"]
            if len(saved["players"]) != len(team.players):
                raise ReplayError("неверное число игроков в initial_failures")
            for player, status in zip(team.players, saved["players"]):
                if status is None:
                    player.runner = None
                else:
                    for key in ("errors", "total_errors", "timeouts", "timed_out",
                                "last_error", "dead", "disabled"):
                        setattr(player.runner, key, status[key])

    def _call_bot(self, player, method: str, *args, timeout=None):
        value, response = self.playback.call(player, method, args[0])
        if response.get("errors") or response.get("timeouts") or response.get("timed_out"):
            required = ("runner_errors", "last_error", "dead", "disabled")
            if any(key not in response for key in required):
                raise ReplayError("в журнале отсутствует состояние неисправного бота")
        runner = player.runner
        runner.total_errors = response["errors"]
        runner.timeouts = response["timeouts"]
        runner.timed_out = response["timed_out"]
        runner.errors = response.get("runner_errors", runner.errors)
        runner.last_error = response.get("last_error", runner.last_error)
        runner.dead = response.get("dead", runner.dead)
        runner.disabled = response.get("disabled", runner.disabled)
        return value

    def tick(self) -> None:
        if self.finished:
            return
        super().tick()
        if self.world_snapshots:
            self.playback.check_world(self, self.world_snapshots)


def verify_replay(path: Path) -> dict:
    """Повторяет матч из журнала и проверяет наблюдения и итог."""
    with Path(path).open("r", encoding="utf-8") as stream:
        playback = _Playback(stream)
        header = playback.next()
        if header.get("type") != "header" or type(header.get("format_version")) is not int \
                or header["format_version"] != 1:
            raise ReplayError("ожидался заголовок JSONL версии 1")
        if header.get("kind") not in (None, "replay"):
            raise ReplayError("журнал содержит решения ботов, а не полный реплей")
        world_version = header.get("world_snapshots")
        if world_version is not None and (
                type(world_version) is not int or not 1 <= world_version <= WORLD_SNAPSHOT_VERSION):
            raise ReplayError("неизвестная версия снимков мира")
        try:
            map_data = header["map"]
            map_options = {}
            if "levels" in map_data:
                map_options["levels"] = map_data["levels"]
            if "ladders" in map_data:
                map_options["ladders"] = [
                    Ladder(item["id"], tuple(item["lower"]), tuple(item["upper"]))
                    for item in map_data["ladders"]
                ]
            for side in ("attack", "defense"):
                key = f"{side}_spawn_levels"
                if key in map_data:
                    map_options[key] = map_data[key]
                elif world_version == 3 and "levels" in map_data:
                    map_options[key] = [
                        map_data["levels"][int(y // TILE)][int(x // TILE)]
                        for x, y in map_data[f"{side}_spawns"]
                    ]
            game_map = GameMap(
                tiles=map_data["tiles"],
                attack_spawns=[tuple(pos) for pos in map_data["attack_spawns"]],
                defense_spawns=[tuple(pos) for pos in map_data["defense_spawns"]],
                sites=[Site(**site) for site in map_data["sites"]],
                doors=[Door(**door) for door in map_data["doors"]],
                covers=[Cover(cover["id"], cover["c"], cover["r"], cover["material"],
                              tuple(tuple(cell) for cell in cover.get("collapse_cells", ())))
                        for cover in map_data["covers"]],
                **map_options,
            )
            game_map._legacy_surface = world_version == 3 and "attack_spawn_levels" not in map_data
            teams = [TeamSpec(name, Path(name + ".py"), _ReplayBot) for name in header["teams"]]
            if len(teams) != 2 or teams[0].name == teams[1].name:
                raise ReplayError("в заголовке должны быть две разные команды")
            bomb = header["planted_bomb"]
            planted = (ScenarioBomb(bomb["site"], tuple(bomb["pos"]), bomb["timer"])
                       if bomb is not None else None)
            loadouts = header["loadouts"]
            loadouts = tuple(ScenarioLoadout(**item) for item in loadouts) if loadouts else None
            match = _ReplayMatch(
                playback, header.get("initial_failures"), world_version, teams[0], teams[1],
                team_size=header["team_size"],
                team_sizes=tuple(header["team_sizes"]), seed=header["seed"], game_map=game_map,
                honest_info=header["honest_info"], mode=header["mode"],
                site_policy=header["site_policy"], team_separation=header["team_separation"],
                planted_bomb=planted, loadouts=loadouts,
            )
        except (KeyError, TypeError, IndexError) as exc:
            raise ReplayError(f"неполный или некорректный заголовок: {exc}") from exc
        try:
            actual_result = match.run_to_end().to_dict()
        finally:
            match.close()
        expected = playback.next()
        if expected.get("type") != "result":
            raise ReplayError(f"строка {playback.line}: ожидался итог матча")
        if expected.get("result") != json.loads(json.dumps(actual_result, allow_nan=False)):
            raise ReplayError("итог воспроизведения отличается от записи")
        if stream.read(1):
            raise ReplayError("после итога обнаружены лишние данные")
        return actual_result
