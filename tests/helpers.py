"""Общие помощники для unit-тестов (не является тестом)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

from engine.entities import Player
from engine.loader import TeamSpec
from engine.match import Match


class IdleBot:
    """Бот, который ничего не делает: удобная детерминированная основа."""

    def __init__(self) -> None:
        self.info = {}

    def setup(self, info: dict) -> None:
        self.info = dict(info)

    def on_round_start(self, state: dict) -> None:
        return None

    def buy(self, state: dict) -> list:
        return []

    def update(self, state: dict) -> dict:
        return {}


class PairBot(IdleBot):
    """Бот, который идёт в одну точку и стреляет, если видит врага."""

    def update(self, state: dict) -> dict:
        me = state["me"]
        action = {"move": (0.0, 0.0)}
        enemy = state["enemies"][0] if state["enemies"] else None
        if enemy is not None:
            action["aim"] = enemy["pos"]
            action["shoot"] = True
            return action
        target = state["sites"][0]["pos"]
        dx = target[0] - me["pos"][0]
        dy = target[1] - me["pos"][1]
        length = math.hypot(dx, dy)
        if length > 1:
            action["move"] = (dx / length, dy / length)
        action["aim"] = target
        return action


def make_spec(name: str, bot_class: type = IdleBot) -> TeamSpec:
    return TeamSpec(name=name, path=Path(f"{name}.py"), bot_class=bot_class)


def make_match(team_size: int = 1, seed: int = 1,
               bot_class: type = IdleBot,
               team_a: Optional[TeamSpec] = None,
               team_b: Optional[TeamSpec] = None) -> Match:
    team_a = team_a or make_spec("alpha", bot_class)
    team_b = team_b or make_spec("beta", bot_class)
    return Match(team_a, team_b, team_size=team_size, seed=seed)


def player(match: Match, team_index: int, index: int = 0) -> Player:
    return match.teams[team_index].players[index]


def put(player_obj: Player, x: float, y: float, angle: float = 0.0) -> None:
    player_obj.x = float(x)
    player_obj.y = float(y)
    player_obj.angle = float(angle)
    player_obj.alive = True
    player_obj.hp = 100
