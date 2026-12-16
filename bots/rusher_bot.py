"""rusher_bot — агрессивный бот: быстрый рывок на плент и давление.

Уровень сложности: средний. Не любит стоять на месте, всегда идёт
к цели и стреляет по любому замеченному врагу.
"""

from __future__ import annotations

import math
import random

from engine import bot_api as api


class Bot:
    def __init__(self):
        self.rng = random.Random(7)
        self.nav = api.Navigator(repath_interval=0.8)
        self.site_name = "A"
        self.hold_point = None
        self.smoke_used = False

    def setup(self, info: dict) -> None:
        self.rng = random.Random(info.get("seed", 0) * 131 + info.get("index", 0))

    # ------------------------------------------------------------------
    def on_round_start(self, state: dict) -> None:
        self.site_name = self.rng.choice(api.active_sites(state))["name"]
        self.nav.reset()
        self.smoke_used = False
        site = api.site_pos(state, self.site_name)
        if site is not None:
            # Небольшой разброс точки сбора, чтобы боты не слипались.
            self.hold_point = (site[0] + self.rng.uniform(-45, 45),
                               site[1] + self.rng.uniform(-45, 45))

    # ------------------------------------------------------------------
    def buy(self, state: dict) -> list:
        money = state["me"]["money"]
        if money >= 3650:
            items = ["armor", "ak47", "he"]
        elif money >= 1900:
            items = ["armor", "mp9"]
        elif money >= 950:
            items = ["p250", "armor"]
        else:
            items = []
        return api.plan_purchase(state, items)

    # ------------------------------------------------------------------
    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}

        action = {"move": (0.0, 0.0)}

        # --- Бой ---------------------------------------------------------
        enemy = api.closest_enemy(state)
        if enemy is not None:
            action["aim"] = enemy["pos"]
            action["shoot"] = True
            if me["ammo"] <= 0:
                action["reload"] = True
            distance = enemy["distance"]
            if distance > 300:
                action["move"] = self.nav.direction(state, enemy["pos"])
            elif distance < 120:
                # Держим дистанцию: отступаем и стреляем.
                away = api.direction(enemy["pos"], me["pos"])
                action["move"] = away
            else:
                # Стрифим, чтобы быть сложной целью.
                direction = api.direction(me["pos"], enemy["pos"])
                sign = 1 if (state["tick"] // 30) % 2 == 0 else -1
                action["move"] = (-direction[1] * sign, direction[0] * sign)
            return action

        # --- Задача раунда ----------------------------------------------
        bomb = state["bomb"]
        if me["side"] == "attack":
            if bomb["state"] == "planted":
                point = bomb["pos"]
            elif me["has_bomb"]:
                point = api.site_pos(state, self.site_name) or self.hold_point
            else:
                point = self.hold_point
        else:
            if bomb["state"] == "planted":
                point = bomb["pos"]
            else:
                point = self.hold_point

        if point is None:
            return action

        # Закладка/разминирование.
        site = api.in_active_site(state)
        if me["side"] == "attack" and me["has_bomb"] and site is not None:
            action["plant"] = True
            action["aim"] = (me["pos"][0] + math.cos(me["angle"]) * 50,
                             me["pos"][1] + math.sin(me["angle"]) * 50)
            return action
        if me["side"] == "defense" and bomb["state"] == "planted":
            if api.dist(me["pos"], bomb["pos"]) < 45:
                action["defuse"] = True
                action["aim"] = bomb["pos"]
                return action

        if api.dist(me["pos"], point) > 18:
            action["move"] = self.nav.direction(state, point)
            action["aim"] = point
        return action
