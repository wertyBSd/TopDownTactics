"""Aegis — командный бот с приоритетом задач и поиском бомбы."""

from __future__ import annotations

import math
import random

from engine import bot_api as api, config


class Bot:
    def __init__(self) -> None:
        self.nav = api.Navigator(repath_interval=1.0)
        self.index = 0
        self.seed = 0
        self.team_size = 5
        self.round_number = 0
        self.site_name = ""
        self.search_center = None
        self.bomb_position = None
        self.guard_position = None
        self.defuse_target = None
        self.defuse_heard_at = -999.0
        self.threat_position = None
        self.threat_heard_at = -999.0
        self.last_contact = -999.0

    def setup(self, info: dict) -> None:
        self.index = info["index"]
        self.seed = info["seed"]
        self.team_size = info.get("team_size", 5)

    def on_round_start(self, state: dict) -> None:
        self.nav.reset()
        self.search_center = None
        self.bomb_position = None
        self.guard_position = None
        self.defuse_target = None
        self.defuse_heard_at = -999.0
        self.threat_position = None
        self.threat_heard_at = -999.0
        self.round_number = state["round"]["number"]
        sites = api.active_sites(state)
        offset = 0 if state["me"]["side"] == "attack" else self.index
        plan = random.Random(self.seed * 7919 + self.round_number * 131 + 113)
        self.site_name = sites[(plan.randrange(len(sites)) + offset) % len(sites)]["name"] if sites else ""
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
        items.append("he")
        return api.plan_purchase(state, items)

    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}
        bomb = state["bomb"]
        if me["side"] == "attack" and bomb["state"] == "planted":
            self._remember_postplant(state)
        enemy = api.closest_enemy(state)
        if enemy is not None:
            action = {"aim": enemy["pos"], "shoot": True, "crouch": True}
            if api.needs_reload(state):
                action["reload"] = True
            distance = api.dist(me["pos"], enemy["pos"])
            if (me.get("grenades", {}).get("he", 0) > 0
                    and 100 < distance <= config.GRENADE_RANGE):
                action["throw"] = "he"
                action["throw_at"] = enemy["pos"]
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

            if self.defuse_target is not None and state["time_total"] - self.defuse_heard_at < 5:
                if self.bomb_position is None:
                    return self._go(state, self.defuse_target)
                distance = api.dist(me["pos"], self.bomb_position)
                if 100 <= distance <= 300 and api.has_los(state, me["pos"], self.bomb_position):
                    return {"aim": self.defuse_target, "crouch": True}
                guard = self._guard_target(state)
                if guard is None:
                    return self._go(state, self.defuse_target)
                return {"move": self.nav.direction(state, guard),
                        "aim": self.defuse_target}
            if self.threat_position is not None and state["time_total"] - self.threat_heard_at < 1.5:
                return {"aim": self.threat_position}
            target = self.bomb_position or target
            if self.bomb_position is not None:
                guard = self._guard_target(state)
                if guard is not None and api.dist(me["pos"], guard) > 18:
                    return {"move": self.nav.direction(state, guard),
                            "aim": self._guard_aim(state)}
                return {"aim": self._guard_aim(state)}
            if api.dist(me["pos"], target) > 120:
                return self._go(state, target)
            return {"aim": self._guard_aim(state)}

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

    def _remember_postplant(self, state: dict) -> None:
        bomb = state["bomb"]
        if bomb.get("pos") is not None and bomb.get("knowledge", {}).get("known", True):
            position = tuple(bomb["pos"])
            if position != self.bomb_position:
                self.bomb_position = position
                self.guard_position = None
        sounds = [sound for sound in state.get("sounds", [])
                  if sound.get("team") != state["me"]["team"]]
        for sound in sounds:
            heard_at = state["time_total"] - sound["age"]
            if sound["type"] == "defuse" and heard_at > self.defuse_heard_at + 0.05:
                self.defuse_heard_at = heard_at
                self.defuse_target = (self._near_bomb(sound["pos"])
                                      if self.bomb_position is not None else sound["pos"])
            elif (sound["type"] in ("step", "shot")
                  and heard_at > self.threat_heard_at + 0.05):
                self.threat_heard_at = heard_at
                self.threat_position = sound["pos"]

    def _near_bomb(self, position):
        distance = api.dist(self.bomb_position, position)
        if distance <= 45:
            return position
        direction = api.direction(self.bomb_position, position)
        return (self.bomb_position[0] + direction[0] * 45,
                self.bomb_position[1] + direction[1] * 45)

    def _guard_target(self, state: dict):
        if (self.guard_position is None
                or not api.point_walkable(state, self.guard_position, api.PATH_CLEARANCE)
                or not api.has_los(state, self.guard_position, self.bomb_position)):
            self.guard_position = self._guard_point(state, self.bomb_position)
        return self.guard_position

    def _guard_point(self, state: dict, center):
        middle = (state["map"]["width"] / 2, state["map"]["height"] / 2)
        rng = random.Random(self.seed * 7919 + self.round_number * 131 + 557)
        base = api.angle(center, middle) + rng.uniform(-math.pi, math.pi)
        preferred = base + math.tau * self.index / self.team_size
        for radius in (250, 200, 165, 120, 105):
            for delta in (0, math.pi / 4, -math.pi / 4, math.pi / 2, -math.pi / 2, math.pi):
                angle = preferred + delta
                point = (center[0] + math.cos(angle) * radius, center[1] + math.sin(angle) * radius)
                if (api.point_walkable(state, point, api.PATH_CLEARANCE)
                        and api.has_los(state, point, center)):
                    return point
        return None

    def _guard_aim(self, state: dict):
        pos = state["me"]["pos"]
        middle = (state["map"]["width"] / 2, state["map"]["height"] / 2)
        angle = api.angle(pos, middle) + (self.index % 3 - 1) * math.pi / 9
        return (pos[0] + 250 * math.cos(angle), pos[1] + 250 * math.sin(angle))

    def _search_point(self, state: dict, center, radius=70, min_distance=0):
        phase = state["tick"] // (2 * 60) + self.index
        for offset in range(8):
            angle = ((phase + offset) % 8) * math.pi / 4
            point = (center[0] + math.cos(angle) * radius,
                     center[1] + math.sin(angle) * radius)
            if (api.dist(state["me"]["pos"], point) >= min_distance
                    and api.point_walkable(state, point, api.PATH_CLEARANCE)):
                return point
        return center
