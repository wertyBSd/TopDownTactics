"""greedy_bot: преследует ближайшего видимого противника и цель раунда."""

from __future__ import annotations

from engine import bot_api as api


class Bot:
    def __init__(self) -> None:
        self.nav = api.Navigator()

    def on_round_start(self, state: dict) -> None:
        self.nav.reset()

    def buy(self, state: dict) -> list:
        items = ["armor", "ak47"] if state["me"]["money"] >= 3350 else ["armor", "p250"]
        return api.plan_purchase(state, items)

    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}
        enemy = api.closest_enemy(state)
        if enemy is not None:
            action = {"aim": enemy["pos"], "shoot": True}
            if me["ammo"] <= 0:
                action["reload"] = True
            if api.dist(me["pos"], enemy["pos"]) > 180:
                action["move"] = self.nav.direction(state, enemy["pos"])
            return action

        bomb = state["bomb"]
        point = None
        if me["side"] == "defense" and bomb["state"] == "planted":
            point = bomb["pos"]
            if (point is not None and bomb.get("knowledge", {}).get("known", True)
                    and api.dist(me["pos"], point) <= 40):
                return {"defuse": True, "aim": point}
        elif me["side"] == "attack" and me["has_bomb"]:
            if api.in_active_site(state) is not None:
                return {"plant": True}
            sites = api.active_sites(state)
            if sites:
                point = min(sites, key=lambda site: api.dist(me["pos"], site["pos"]))["pos"]
        elif me["side"] == "attack" and bomb["state"] == "dropped":
            point = bomb["pos"]
        elif bomb["state"] == "planted":
            point = bomb["pos"]
        else:
            sites = api.active_sites(state)
            if sites:
                point = min(sites, key=lambda site: api.dist(me["pos"], site["pos"]))["pos"]
        if point is None:
            return {}
        return {"move": self.nav.direction(state, point), "aim": point}
