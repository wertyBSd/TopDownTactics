"""Aegis — командный бот с приоритетом задач и поиском бомбы."""

from __future__ import annotations

import math

from engine import bot_api as api


class Bot:
    def __init__(self) -> None:
        self.nav = api.Navigator(repath_interval=1.0)
        self.index = 0
        self.seed = 0
        self.site_name = ""
        self.search_center = None
        self.last_contact = -999.0

    def setup(self, info: dict) -> None:
        self.index = info["index"]
        self.seed = info["seed"]

    def on_round_start(self, state: dict) -> None:
        self.nav.reset()
        self.search_center = None
        sites = api.active_sites(state)
        offset = 0 if state["me"]["side"] == "attack" else self.index
        self.site_name = (sites[(self.seed + state["round"]["number"] + offset) % len(sites)]["name"]
                          if sites else "")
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
            if api.needs_reload(state):
                action["reload"] = True
            if state["time_total"] - self.last_contact >= 3:
                action["radio"] = {"type": "contact", "count": len(state["enemies"])}
                self.last_contact = state["time_total"]
            return action

        if me["side"] == "attack" and me["has_bomb"]:
            if api.in_active_site(state) is not None:
                return {"plant": True}
            return self._go(state, api.site_pos(state, self.site_name))

        if bomb["state"] == "planted":
            target = bomb.get("pos")
            if target is None:
                return {}
            known = bomb.get("knowledge", {}).get("known", True)
            if me["side"] == "defense":
                if known and api.dist(me["pos"], target) <= 40:
                    return {"defuse": True, "aim": target}
                if not known and (self.search_center == tuple(target)
                                  or api.dist(me["pos"], target) <= 55):
                    self.search_center = tuple(target)
                    target = self._search_point(state, target)
                return self._go(state, target)

            defuse_sounds = [
                sound for sound in state.get("sounds", [])
                if sound.get("type") == "defuse" and sound.get("team") != me["team"]
            ]
            if defuse_sounds:
                sound = min(defuse_sounds, key=lambda item: item["age"])
                return self._go(state, sound["pos"])
            if api.dist(me["pos"], target) > 120:
                return self._go(state, target)
            return {"aim": target}

        if me["side"] == "attack" and bomb["state"] == "dropped" and bomb.get("pos"):
            return self._go(state, bomb["pos"])
        if api.needs_reload(state):
            return {"reload": True}
        target = api.site_pos(state, self.site_name)
        if target is not None and api.dist(me["pos"], target) > 25:
            return self._go(state, target)
        known = [contact for contact in api.known_enemies(state) if contact["age"] < 2]
        if known:
            return {"aim": min(known, key=lambda item: item["age"])["pos"]}
        return {"aim": (state["map"]["width"] / 2, state["map"]["height"] / 2)}

    def _go(self, state: dict, target) -> dict:
        if target is None:
            return {}
        return {"move": self.nav.direction(state, target), "aim": target}

    def _search_point(self, state: dict, center):
        phase = state["tick"] // (2 * 60) + self.index
        for offset in range(8):
            angle = ((phase + offset) % 8) * math.pi / 4
            point = (center[0] + math.cos(angle) * 70,
                     center[1] + math.sin(angle) * 70)
            if api.point_walkable(state, point, api.PATH_CLEARANCE):
                return point
        return center
