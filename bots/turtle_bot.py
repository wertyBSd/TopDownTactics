"""turtle_bot: занимает точку, держит позицию и стреляет без преследования."""

from __future__ import annotations

from engine import bot_api as api


class Bot:
    def __init__(self) -> None:
        self.nav = api.Navigator()
        self.index = 0
        self.site_name = ""

    def setup(self, info: dict) -> None:
        self.index = info["index"]

    def on_round_start(self, state: dict) -> None:
        self.nav.reset()
        sites = api.active_sites(state)
        self.site_name = sites[self.index % len(sites)]["name"] if sites else ""

    def buy(self, state: dict) -> list:
        return api.plan_purchase(state, ["armor", "p250"])

    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}
        enemy = api.closest_enemy(state)
        if enemy is not None:
            action = {"aim": enemy["pos"], "shoot": True}
            if me["ammo"] <= 0:
                action["reload"] = True
            return action

        bomb = state["bomb"]
        if me["side"] == "defense" and bomb["state"] == "planted":
            target = bomb["pos"]
            if (target is not None and bomb.get("knowledge", {}).get("known", True)
                    and api.dist(me["pos"], target) <= 40):
                return {"defuse": True, "aim": target}
        elif me["side"] == "attack" and me["has_bomb"]:
            if api.in_active_site(state) is not None:
                return {"plant": True}
            target = api.site_pos(state, self.site_name)
        elif me["side"] == "attack" and bomb["state"] == "dropped":
            target = bomb["pos"]
        else:
            target = api.site_pos(state, self.site_name)
        if target is None:
            return {}
        if api.dist(me["pos"], target) > 25:
            return {"move": self.nav.direction(state, target), "aim": target}
        center = (state["map"]["width"] / 2, state["map"]["height"] / 2)
        return {"aim": center}
