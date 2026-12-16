"""sniper_bot — снайпер: покупает AWP, занимает длинный угол и держит его.

Уровень сложности: средний/высокий. Экономит на винтовку, плохо играет
вблизи, но на дальней дистанции чрезвычайно опасен.
"""

from __future__ import annotations

import math
import random

from engine import bot_api as api

HOLD_POINTS = {
    "attack": [(930.0, 100.0), (700.0, 80.0), (1120.0, 300.0)],
    "defense": [(560.0, 400.0), (420.0, 300.0), (980.0, 430.0)],
}


class Bot:
    def __init__(self):
        self.rng = random.Random(11)
        self.nav = api.Navigator(repath_interval=1.5)
        self.hold = None
        self.pending_say = ""
        self.site_name = "A"

    def setup(self, info: dict) -> None:
        self.rng = random.Random(info.get("seed", 0) * 313 + info.get("index", 0))

    # ------------------------------------------------------------------
    def on_round_start(self, state: dict) -> None:
        self.nav.reset()
        self.site_name = self.rng.choice(api.active_sites(state))["name"]
        points = list(HOLD_POINTS[state["me"]["side"]])
        self.rng.shuffle(points)
        valid = [p for p in points if api.point_walkable(state, p)]
        self.hold = valid[0] if valid else state["sites"][0]["pos"]
        self.pending_say = "Держу дальний угол"

    # ------------------------------------------------------------------
    def buy(self, state: dict) -> list:
        money = state["me"]["money"]
        if money >= 5400:
            items = ["armor", "awp"]
        elif money >= 3400:
            items = ["armor", "ak47"]
        elif money >= 1950:
            items = ["armor", "mp9"]
        elif state["me"]["armor"] < 40 and money >= 700:
            items = ["armor"]
        else:
            items = []  # копим на AWP
        return api.plan_purchase(state, items)

    # ------------------------------------------------------------------
    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}

        action = {"move": (0.0, 0.0)}
        if self.pending_say:
            action["say"] = self.pending_say
            self.pending_say = ""

        bomb = state["bomb"]
        if me["side"] == "attack" and me["has_bomb"] and api.in_active_site(state) is not None:
            action["plant"] = True
            return action
        if me["side"] == "defense" and bomb["state"] == "planted":
            if api.dist(me["pos"], bomb["pos"]) <= 40:
                action["defuse"] = True
                action["aim"] = bomb["pos"]
                return action

        enemy = api.closest_enemy(state)
        if enemy is not None:
            action["aim"] = enemy["pos"]
            action["shoot"] = True
            if me["ammo"] <= 0:
                action["reload"] = True
            if enemy["distance"] < 220:
                # Вблизи AWP проигрывает — отходим и стреляем.
                action["move"] = api.direction(enemy["pos"], me["pos"])
            else:
                action["move"] = (0.0, 0.0)
            return action

        # Без видимых врагов: держим угол, смотрим на известные контакты.
        target = self.hold
        if me["side"] == "attack" and me["has_bomb"]:
            target = api.site_pos(state, self.site_name) or self.hold
        elif me["side"] == "defense" and bomb["state"] == "planted":
            target = bomb["pos"]
        elif me["side"] == "attack" and bomb["state"] == "planted":
            target = bomb["pos"]
        if target is not None:
            if api.dist(me["pos"], target) > 26:
                action["move"] = self.nav.direction(state, target)
                action["aim"] = target
                return action

        known = api.known_enemies(state)
        if known:
            freshest = min(known, key=lambda e: e["age"])
            action["aim"] = freshest["pos"]
        else:
            center = (state["map"]["width"] / 2, state["map"]["height"] / 2)
            action["aim"] = center
        return action
