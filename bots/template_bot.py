"""template_bot — полностью прокомментированный шаблон бота.

Файл начинается с ``template``, поэтому загрузчик его игнорирует: он не
участвует в матчах и турнирах. Чтобы сделать своего бота, скопируйте файл,
переименуйте (имя файла станет именем команды) и меняйте логику.

Минимальный контракт:
    class Bot:
        def setup(self, info): ...
        def on_round_start(self, state): ...
        def buy(self, state): ...
        def update(self, state) -> dict: ...

Все методы, кроме ``update``, необязательны. Документация по состоянию и
действиям — в BOT_API_DOCS.md.
"""

from __future__ import annotations

import math
import random

# Публичное API движка: геометрия, поиск пути, информация о состоянии,
# покупки. Импортировать внутренние модули engine.* не нужно и не стоит.
from engine import bot_api as api


class Bot:
    def __init__(self) -> None:
        # Свои поля живут весь матч. Здесь нельзя обращаться к состоянию:
        # конструктор вызывается до первого раунда.
        self.nav = api.Navigator(repath_interval=1.0)
        self.site_name = "A"
        self.hold_point = None
        self.strafe_sign = 1.0
        self.last_smoke_at = -99.0

    # ------------------------------------------------------------------
    # setup — вызывается один раз при создании бота.
    # info = {"team": имя_файла, "index": номер_в_команде,
    #         "team_size": 3|5, "seed": seed_матча}
    # ------------------------------------------------------------------
    def setup(self, info: dict) -> None:
        self.index = info["index"]
        # Все случайные решения лучше привязывать к seed: тогда матч
        # воспроизводим. Глобальный random использовать не стоит.
        self.rng = random.Random(info["seed"] * 977 + info["index"])

    # ------------------------------------------------------------------
    # on_round_start — новый раунд, закупка ещё не прошла.
    # Здесь хорошо сбросить память, выбрать точку и сбросить путь.
    # ------------------------------------------------------------------
    def on_round_start(self, state: dict) -> None:
        self.nav.reset()
        self.hold_point = None
        self.last_smoke_at = -99.0
        # Атакующие выбирают точку, защитники держат свою.
        self.site_name = self.rng.choice(api.active_sites(state))["name"]
        site = api.site_pos(state, self.site_name)
        if site is None:
            return
        # Встаём чуть в стороне от центра плента, чтобы не стоять в куче.
        offset = (self.rng.uniform(-55, 55), self.rng.uniform(-55, 55))
        candidate = (site[0] + offset[0], site[1] + offset[1])
        self.hold_point = candidate if api.point_walkable(state, candidate) else site

    # ------------------------------------------------------------------
    # buy — вызывается сразу после on_round_start, до фазы боя.
    # Верните список предметов; движок купит их по порядку, пока хватает
    # денег. Неизвестные/дорогие предметы просто игнорируются.
    # ------------------------------------------------------------------
    def buy(self, state: dict) -> list:
        me = state["me"]
        money = me["money"]
        if money >= 4100:
            items = ["armor", "ak47", "smoke", "he"]
        elif money >= 2700:
            items = ["armor", "ak47"]
        elif money >= 1900:
            items = ["armor", "mp9"]
        elif money >= 950:
            items = ["p250", "armor"]
        else:
            items = []
        # plan_purchase учитывает уже надетую броню и гранаты.
        return api.plan_purchase(state, items)

    # ------------------------------------------------------------------
    # update — вызывается ~20 раз в секунду (каждые 3 тика).
    # Верните словарь действий. Между вызовами движок продолжает
    # применять последние move/aim/shoot/reload/plant/defuse.
    # ------------------------------------------------------------------
    def update(self, state: dict) -> dict:
        me = state["me"]
        if not me["alive"]:
            return {}

        action: dict = {"move": (0.0, 0.0)}

        # 1. Бой: видимый враг имеет приоритет.
        enemy = api.closest_enemy(state)
        if enemy is not None:
            action["aim"] = enemy["pos"]
            action["shoot"] = True
            if api.needs_reload(state):
                action["reload"] = True
            # На близкой дистанции стрейфим, на средней — стоим точнее.
            if enemy["distance"] < 170 or enemy["distance"] > 600:
                action["move"] = self._strafe(me, enemy)
            # Дым под себя, если нас сильно потрепали.
            if (me["hp"] <= 35 and me["grenades"].get("smoke", 0) > 0
                    and state["time_total"] - self.last_smoke_at > 12.0):
                self.last_smoke_at = state["time_total"]
                action["throw"] = "smoke"
                action["throw_at"] = me["pos"]
            return action

        bomb = state["bomb"]

        # 2. Бомба: атакующий с C4 идёт на плент и закладывает.
        if me["side"] == "attack" and me["has_bomb"]:
            if api.in_active_site(state) is not None:
                action["plant"] = True
                action["aim"] = (me["pos"][0] + math.cos(me["angle"]) * 80,
                                 me["pos"][1] + math.sin(me["angle"]) * 80)
                return action
            target = api.site_pos(state, self.site_name)
            if target is not None:
                action["move"] = self.nav.direction(state, target)
                action["aim"] = target
                return action

        # 3. Бомба: защитник бежит разминировать.
        if me["side"] == "defense" and bomb["state"] == "planted":
            if api.dist(me["pos"], bomb["pos"]) <= 40:
                action["defuse"] = True
                action["aim"] = bomb["pos"]
                return action
            action["move"] = self.nav.direction(state, bomb["pos"])
            action["aim"] = bomb["pos"]
            return action

        # 4. Свободная фаза: держим выбранную точку / идём к пленту.
        target = bomb["pos"] if bomb["state"] == "planted" else self.hold_point
        if target is not None:
            if api.dist(me["pos"], target) > 24:
                action["move"] = self.nav.direction(state, target)
            action["aim"] = target
        return action

    # ------------------------------------------------------------------
    def _strafe(self, me: dict, enemy: dict):
        """Перпендикулярное движение относительно врага."""
        direction = api.direction(me["pos"], enemy["pos"])
        self.strafe_sign = -self.strafe_sign
        return (-direction[1] * self.strafe_sign * 0.9,
                direction[0] * self.strafe_sign * 0.9)
