"""Арсенал: характеристики оружия, брони и гранат."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List

from . import config


#: Во сколько раз растёт разброс, если игрок двигается.
#: Значение зафиксировано и доступно ботам через ``state["spread_rules"]``.
MOVE_SPREAD_MULT = 1.55
#: Добавка к разбросу в градусах, пока игрок ослеплён вспышкой.
BLIND_SPREAD_BONUS = 12.0


@dataclass(frozen=True)
class Weapon:
    key: str
    name: str
    category: str
    price: int
    damage: float
    rpm: int                 # выстрелов в минуту
    spread: float            # половина угла разброса в градусах
    range: float             # максимальная дистанция попадания
    move_mult: float         # множитель скорости передвижения
    mag: int                 # патронов в магазине
    reserve: int             # запасных патронов
    reload: float            # время перезарядки, сек
    armor_pen: float = 0.0   # доля игнорируемой брони (0..1)
    penetration: float = 0.55  # остаток урона после прострела стены
    kill_reward: int = 300
    pellets: int = 1

    @property
    def cooldown(self) -> float:
        return 60.0 / self.rpm

    def dps(self) -> float:
        return self.damage * self.rpm / 60.0


WEAPONS: Dict[str, Weapon] = {
    # Бесплатный стартовый пистолет.
    "glock": Weapon(
        key="glock", name="Glock-18", category="Пистолет", price=0,
        damage=22, rpm=400, spread=3.2, range=900, move_mult=1.0,
        mag=20, reserve=60, reload=1.5, armor_pen=0.0, penetration=0.5,
    ),
    # Улучшенный пистолет.
    "p250": Weapon(
        key="p250", name="P250", category="Пистолет", price=300,
        damage=30, rpm=400, spread=2.4, range=1000, move_mult=1.0,
        mag=13, reserve=52, reload=1.6, armor_pen=0.1, penetration=0.5,
    ),
    # Дешёвый ПП с высокой скорострельностью и большим разбросом.
    "mp9": Weapon(
        key="mp9", name="MP9", category="Пистолет-пулемёт", price=1250,
        damage=18, rpm=850, spread=5.6, range=750, move_mult=1.05,
        mag=30, reserve=90, reload=1.9, armor_pen=0.05, penetration=0.5,
    ),
    # Штурмовая винтовка.
    "ak47": Weapon(
        key="ak47", name="AK-47", category="Штурмовая винтовка", price=2700,
        damage=30, rpm=600, spread=2.6, range=1500, move_mult=0.92,
        mag=30, reserve=90, reload=2.4, armor_pen=0.15, penetration=0.62,
    ),
    "m4a1": Weapon(
        key="m4a1", name="M4A1", category="Штурмовая винтовка", price=3100,
        damage=27, rpm=666, spread=2.1, range=1500, move_mult=0.93,
        mag=30, reserve=90, reload=2.3, armor_pen=0.1, penetration=0.6,
    ),
    # Снайперская винтовка.
    "awp": Weapon(
        key="awp", name="AWP", category="Снайперская винтовка", price=4750,
        damage=100, rpm=41, spread=0.35, range=2200, move_mult=0.78,
        mag=5, reserve=25, reload=3.2, armor_pen=0.5, penetration=0.75,
        kill_reward=100,
    ),
}

DEFAULT_WEAPON = "glock"

#: Оружие, которое можно купить (без стартового пистолета).
BUYABLE_WEAPONS: List[str] = ["p250", "mp9", "ak47", "m4a1", "awp"]

#: Гранаты: ключ -> (название, цена).
GRENADES: Dict[str, dict] = {
    "he": {"name": "Осколочная граната", "price": 300, "short": "HE"},
    "smoke": {"name": "Дымовая граната", "price": 300, "short": "SMK"},
    "flash": {"name": "Световая граната", "price": 200, "short": "FLS"},
    "decoy": {"name": "Ложная граната", "price": 50, "short": "DCY"},
    "molotov": {"name": "Коктейль Молотова", "price": 400, "short": "MOL"},
    "incendiary": {"name": "Зажигательная граната", "price": 600, "short": "INC"},
}

ARMOR_NAME = "Кевларовая броня"


def get_weapon(key: str) -> Weapon:
    return WEAPONS.get(key, WEAPONS[DEFAULT_WEAPON])


def is_weapon(item: str) -> bool:
    return item in WEAPONS


def weapon_short(key: str) -> str:
    weapon = WEAPONS.get(key)
    return weapon.name if weapon else key


# ---------------------------------------------------------------------------
# Математика разброса
# ---------------------------------------------------------------------------
def current_spread(weapon: Weapon, moving: bool = False, blind: float = 0.0,
                   crouching: bool = False, walking: bool = False,
                   scoped: bool = False) -> float:
    """Текущий радиус конуса разброса в градусах.

    Выстрел отклоняется на случайный угол из ``[-spread, +spread]``.
    Формула одинакова для движка и для подсказок ботам, поэтому бот может
    заранее посчитать, насколько может промахнуться на дистанции.
    """
    spread = weapon.spread * (MOVE_SPREAD_MULT if moving and not (walking or crouching) else 1.0)
    if crouching:
        spread *= config.CROUCH_SPREAD_MULT
    if scoped and weapon.key == "awp":
        spread *= config.SCOPE_SPREAD_MULT
    if blind > 0.0:
        spread += BLIND_SPREAD_BONUS
    return spread


def cone_radius(spread_deg: float, distance: float) -> float:
    """Радиус пятна разброса в пикселях на данной дистанции."""
    return math.tan(math.radians(max(0.0, spread_deg))) * max(0.0, distance)


def hit_probability(spread_deg: float, distance: float,
                    target_radius: float, aim_error_deg: float = 0.0) -> float:
    """Вероятность попасть в круг цели при равномерном разбросе.

    ``aim_error_deg`` — насколько прицел уже смещён от центра цели.
    Модель та же, что в ``combat.fire_weapon``: угол выстрела равномерно
    распределён в ``[-spread, +spread]`` вокруг прицела.
    """
    if distance <= 0.0:
        return 1.0
    half = math.atan2(target_radius, distance)  # угловой радиус цели
    spread = math.radians(max(0.0, spread_deg))
    if spread <= 1e-9:
        return 1.0 if abs(aim_error_deg) <= math.degrees(half) else 0.0
    error = math.radians(aim_error_deg)
    lo = max(-spread, error - half)
    hi = min(spread, error + half)
    if hi <= lo:
        return 0.0
    return max(0.0, min(1.0, (hi - lo) / (2.0 * spread)))
