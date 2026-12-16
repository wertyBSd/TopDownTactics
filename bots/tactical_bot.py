"""tactical_bot — тактический бот: держит угол, использует гранаты и отступает.

Уровень сложности: высокий. Экономит деньги, покупает броню и винтовку,
задымляет подходы, отступает при низком HP и работает по задаче раунда.
"""

from __future__ import annotations

import math
import random

from engine import bot_api as api


class Bot:
    def __init__(self):
        self.rng = random.Random(3)
        self.nav = api.Navigator(repath_interval=1.0)
        self.site_name = "A"
        self.hold_point = None
        self.smoke_used = False
        self.he_used_at = -99.0
        self.smoke_used_at = -99.0
        self.last_chat_at = -99.0
        self.pending_say = ""
        self.said_planted = False

    def setup(self, info: dict) -> None:
        self.rng = random.Random(info.get("seed", 0) * 733 + info.get("index", 0))

    # ------------------------------------------------------------------
    def on_round_start(self, state: dict) -> None:
        self.site_name = self.rng.choice(api.active_sites(state))["name"]
        self.nav.reset()
        self.smoke_used = False
        self.said_planted = False
        self.pending_say = f"Иду на {self.site_name}"
        site = api.site_pos(state, self.site_name)
        center = (state["map"]["width"] / 2, state["map"]["height"] / 2)
        if site is not None:
            direction = api.direction(site, center)
            candidates = [
                (site[0] + direction[0] * 60, site[1] + direction[1] * 60),
                (site[0] + self.rng.uniform(-55, 55), site[1] + self.rng.uniform(-55, 55)),
                site,
            ]
            self.hold_point = next(
                (p for p in candidates if api.point_walkable(state, p)), site
            )
    # ------------------------------------------------------------------
    def buy(self, state: dict) -> list:
        me = state["me"]
        money = me["money"]
        if money >= 4100:
            items = ["armor", "ak47", "smoke", "he"]
        elif money >= 3400:
            items = ["armor", "ak47"]
        elif money >= 2400:
            items = ["armor", "m4a1"]
        elif money >= 1950:
            items = ["armor", "mp9"]
        elif me["armor"] < 40 and money >= 700:
            items = ["armor"]
        else:
            items = []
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
        enemy = api.closest_enemy(state)

        if bomb["state"] == "planted" and not self.said_planted:
            self.said_planted = True
            action["say"] = f"Бомба на {bomb['site']}, держим"

        # --- Приоритет: бомба -------------------------------------------
        if me["side"] == "attack" and me["has_bomb"]:
            if api.in_active_site(state) is not None:
                action["plant"] = True
                return action
        if me["side"] == "defense" and bomb["state"] == "planted":
            if api.dist(me["pos"], bomb["pos"]) <= 40:
                action["defuse"] = True
                action["aim"] = bomb["pos"]
                return action

        # --- Бой ---------------------------------------------------------
        if enemy is not None:
            action["aim"] = enemy["pos"]
            action["shoot"] = True
            if me["ammo"] <= 0:
                action["reload"] = True
            distance = enemy["distance"]

            # Отход при низком HP и задымление.
            if me["hp"] <= 35 and distance < 420 and me["grenades"].get("smoke", 0) > 0:
                if not self._recent(self.smoke_used_at, state, 12.0):
                    self.smoke_used_at = state["time_total"]
                    action["throw"] = "smoke"
                    action["throw_at"] = me["pos"]
            if me["hp"] <= 30 and distance < 320:
                action["move"] = api.direction(enemy["pos"], me["pos"])
                action["shoot"] = True
                return action

            # HE по кучке/укрытию, если враг рядом и давно не кидали.
            if (me["grenades"].get("he", 0) > 0 and distance < 290
                    and not self._recent(self.he_used_at, state, 9.0)):
                self.he_used_at = state["time_total"]
                action["throw"] = "he"
                action["throw_at"] = enemy["pos"]

            # На средней дистанции точнее стрелять стоя.
            if 170 < distance < 600:
                action["move"] = (0.0, 0.0)
            else:
                action["move"] = self._strafe(state, enemy)
            return action

        # --- Задымление подхода -----------------------------------------
        if (me["side"] == "attack" and not self.smoke_used
                and me["grenades"].get("smoke", 0) > 0):
            target = api.site_pos(state, self.site_name)
            if target is not None and api.dist(me["pos"], target) < 330:
                action["throw"] = "smoke"
                action["throw_at"] = target
                self.smoke_used = True

        # --- Движение по задаче -----------------------------------------
        if me["side"] == "attack":
            target = bomb["pos"] if bomb["state"] == "planted" else self.hold_point
        else:
            target = bomb["pos"] if bomb["state"] == "planted" else self.hold_point

        if target is not None:
            if api.dist(me["pos"], target) > 24:
                action["move"] = self.nav.direction(state, target)
                action["aim"] = target
            else:
                # Держим угол в сторону центра карты.
                center = (state["map"]["width"] / 2, state["map"]["height"] / 2)
                action["aim"] = center
                known = api.known_enemies(state)
                if known:
                    freshest = min(known, key=lambda e: e["age"])
                    if freshest["age"] < 1.5:
                        action["aim"] = freshest["pos"]
        return action

    # ------------------------------------------------------------------
    def _strafe(self, state: dict, enemy: dict):
        direction = api.direction(state["me"]["pos"], enemy["pos"])
        sign = 1 if (state["tick"] // 25) % 2 == 0 else -1
        return (-direction[1] * sign * 0.9, direction[0] * sign * 0.9)

    def _recent(self, when: float, state: dict, window: float) -> bool:
        return (state["time_total"] - when) < window
