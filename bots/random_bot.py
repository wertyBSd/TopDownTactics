"""random_bot — простейший бот: бродит по карте, стреляет по видимым врагам.

Уровень сложности: лёгкий. Отлично подходит как первый пример.
"""

from __future__ import annotations

import math
import random

from engine import bot_api as api


class Bot:
    def __init__(self):
        self.rng = random.Random(1)
        self.nav = api.Navigator()
        self.goal = None
        self.next_goal_at = 0.0
        self.site_name = "A"

    # ------------------------------------------------------------------
    def setup(self, info: dict) -> None:
        self.rng = random.Random(info.get("seed", 0) * 97 + info.get("index", 0))

    def on_round_start(self, state: dict) -> None:
        self.site_name = self.rng.choice(api.active_sites(state))["name"]
        self.goal = None
        self.nav.reset()

    # ------------------------------------------------------------------
    def buy(self, state: dict) -> list:
        money = state["me"]["money"]
        items = []
        if money >= 3650:
            items = ["armor", "ak47", "he"]
        elif money >= 1900:
            items = ["armor", "mp9"]
        elif money >= 950:
            items = ["p250", "armor"]
        return api.plan_purchase(state, items)

    # ------------------------------------------------------------------
    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}

        action = {"move": (0.0, 0.0)}
        enemy = api.closest_enemy(state)
        if enemy is not None:
            # Простейший прицел: стреляем в текущую позицию врага.
            action["aim"] = enemy["pos"]
            action["shoot"] = True
            if me["ammo"] <= 0:
                action["reload"] = True
            # Не стоим на месте под огнём.
            if self.rng.random() < 0.6:
                action["move"] = self._strafe(state, enemy)
            return action

        # Врагов не видно — занимаемся бомбой или исследуем карту.
        bomb = state["bomb"]
        if me["side"] == "attack" and me["has_bomb"]:
            site = api.site_pos(state, self.site_name)
            if api.in_active_site(state) is not None:
                action["plant"] = True
                action["aim"] = (me["pos"][0] + math.cos(me["angle"]) * 60,
                                 me["pos"][1] + math.sin(me["angle"]) * 60)
                return action
            if site is not None:
                action["move"] = self.nav.direction(state, site)
                action["aim"] = site
                return action
        if me["side"] == "defense" and bomb["state"] == "planted":
            if api.dist(me["pos"], bomb["pos"]) < 45:
                action["defuse"] = True
                action["aim"] = bomb["pos"]
                return action
            action["move"] = self.nav.direction(state, bomb["pos"])
            action["aim"] = bomb["pos"]
            return action

        now = state["time_total"]
        if self.goal is None or now >= self.next_goal_at or api.dist(me["pos"], self.goal) < 40:
            self.goal = self._random_point(state)
            self.next_goal_at = now + self.rng.uniform(2.0, 5.0)
            self.nav.reset()
        if self.goal is not None:
            action["move"] = self.nav.direction(state, self.goal)
        action["aim"] = (me["pos"][0] + math.cos(me["angle"]) * 100,
                         me["pos"][1] + math.sin(me["angle"]) * 100)
        return action

    # ------------------------------------------------------------------
    def _random_point(self, state: dict):
        nav = state["nav"]
        tile = state["map"]["tile"]
        for _ in range(40):
            r = self.rng.randrange(len(nav))
            c = self.rng.randrange(len(nav[0]))
            if nav[r][c]:
                return ((c + 0.5) * tile, (r + 0.5) * tile)
        return state["sites"][0]["pos"]

    def _strafe(self, state: dict, enemy: dict):
        direction = api.direction(state["me"]["pos"], enemy["pos"])
        sign = self.rng.choice((-1, 1))
        # Перпендикуляр к направлению на врага.
        return (-direction[1] * sign * 0.8, direction[0] * sign * 0.8)
