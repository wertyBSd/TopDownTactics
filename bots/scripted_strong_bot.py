"""Сценарный бот с общим выбором точки и распределением защиты."""

from __future__ import annotations

import math

from engine import bot_api as api


class Bot:
    def __init__(self) -> None:
        self.nav = api.Navigator()
        self.index = 0
        self.seed = 0
        self.site_name = ""
        self.last_contact = -999.0

    def setup(self, info: dict) -> None:
        self.index = info["index"]
        self.seed = info["seed"]

    def on_round_start(self, state: dict) -> None:
        self.nav.reset()
        sites = api.active_sites(state)
        if not sites:
            self.site_name = ""
            return
        offset = 0 if state["me"]["side"] == "attack" else self.index
        self.site_name = sites[(self.seed + state["round"]["number"] + offset) % len(sites)]["name"]
        self.last_contact = -999.0

    def buy(self, state: dict) -> list:
        me = state["me"]
        if me["money"] >= 3350:
            items = ["armor", "ak47", "helmet"]
        elif me["money"] >= 1850:
            items = ["armor", "mp9", "helmet"]
        else:
            items = ["armor", "p250", "helmet"]
        if me["side"] == "defense":
            items.insert(0, "defuse_kit")
        return api.plan_purchase(state, items)

    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}
        bomb = state["bomb"]
        enemy = api.closest_enemy(state)
        if enemy is not None:
            action = {"aim": enemy["pos"], "shoot": True, "crouch": True}
            if me["ammo"] <= 0:
                action["reload"] = True
            if state["time_total"] - self.last_contact >= 3.0:
                action["radio"] = {"type": "contact", "count": len(state["enemies"])}
                self.last_contact = state["time_total"]
            return action

        if me["ammo"] == 0 and me["reserve"] > 0:
            return {"reload": True}
        if me["side"] == "attack" and me["has_bomb"] and api.in_active_site(state):
            return {"plant": True}

        target = api.site_pos(state, self.site_name)
        if bomb["state"] == "planted":
            target = bomb["pos"]
            if me["side"] == "defense" and target is not None:
                known = bomb.get("knowledge", {}).get("known", True)
                if known and api.dist(me["pos"], target) <= 40:
                    return {"defuse": True, "aim": target}
                if not known and api.dist(me["pos"], target) <= 40:
                    angle = ((state["tick"] // 180 + self.index) % 8) * math.pi / 4
                    candidate = (target[0] + math.cos(angle) * 55,
                                 target[1] + math.sin(angle) * 55)
                    if api.point_walkable(state, candidate):
                        target = candidate
        elif me["side"] == "attack" and bomb["state"] == "dropped" and bomb["pos"] is not None:
            target = bomb["pos"]
        if target is None:
            return {}
        if api.dist(me["pos"], target) > 20:
            return {"move": self.nav.direction(state, target), "aim": target}
        known = api.known_enemies(state)
        if known:
            latest = min(known, key=lambda contact: contact["age"])
            if latest["age"] < 2:
                return {"aim": latest["pos"]}
        return {"aim": (state["map"]["width"] / 2, state["map"]["height"] / 2)}
