"""Проверка воспроизведения JSONL-журнала без запуска исходных ботов."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TextIO

from .loader import TeamSpec
from .map import Cover, Door, GameMap, Site
from .match import Match
from .scenarios import ScenarioBomb, ScenarioLoadout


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

    def call(self, player, method: str, state: dict) -> object:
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
        if response.get("errors") or response.get("timeouts") or response.get("timed_out"):
            raise ReplayError("воспроизведение ошибок и таймаутов ботов пока не поддерживается")
        after = response.get("state_after")
        if not isinstance(after, dict) or "value" not in response:
            raise ReplayError(f"строка {self.line}: неполный ответ")
        if after != actual:
            state.clear()
            state.update(after)
        return response["value"]


class _ReplayBot:
    def setup(self, info: dict) -> None:
        pass


class _ReplayMatch(Match):
    def __init__(self, playback: _Playback, *args, **kwargs) -> None:
        self.playback = playback
        super().__init__(*args, **kwargs)

    def _call_bot(self, player, method: str, *args, timeout=None):
        return self.playback.call(player, method, args[0])


def verify_replay(path: Path) -> dict:
    """Повторяет матч из журнала и проверяет наблюдения и итог."""
    with Path(path).open("r", encoding="utf-8") as stream:
        playback = _Playback(stream)
        header = playback.next()
        if header.get("type") != "header" or type(header.get("format_version")) is not int \
                or header["format_version"] != 1:
            raise ReplayError("ожидался заголовок JSONL версии 1")
        try:
            map_data = header["map"]
            game_map = GameMap(
                tiles=map_data["tiles"],
                attack_spawns=[tuple(pos) for pos in map_data["attack_spawns"]],
                defense_spawns=[tuple(pos) for pos in map_data["defense_spawns"]],
                sites=[Site(**site) for site in map_data["sites"]],
                doors=[Door(**door) for door in map_data["doors"]],
                covers=[Cover(**cover) for cover in map_data["covers"]],
            )
            teams = [TeamSpec(name, Path(name + ".py"), _ReplayBot) for name in header["teams"]]
            if len(teams) != 2 or teams[0].name == teams[1].name:
                raise ReplayError("в заголовке должны быть две разные команды")
            bomb = header["planted_bomb"]
            planted = (ScenarioBomb(bomb["site"], tuple(bomb["pos"]), bomb["timer"])
                       if bomb is not None else None)
            loadouts = header["loadouts"]
            loadouts = tuple(ScenarioLoadout(**item) for item in loadouts) if loadouts else None
            match = _ReplayMatch(
                playback, teams[0], teams[1], team_size=header["team_size"],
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
        if expected.get("bot_failures"):
            raise ReplayError("воспроизведение технических поражений пока не поддерживается")
        if expected.get("result") != json.loads(json.dumps(actual_result, allow_nan=False)):
            raise ReplayError("итог воспроизведения отличается от записи")
        if stream.read(1):
            raise ReplayError("после итога обнаружены лишние данные")
        return actual_result
