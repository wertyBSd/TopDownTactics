"""Арсенал: характеристики оружия, брони и гранат."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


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
}

ARMOR_NAME = "Кевларовая броня"


def get_weapon(key: str) -> Weapon:
    return WEAPONS.get(key, WEAPONS[DEFAULT_WEAPON])


def is_weapon(item: str) -> bool:
    return item in WEAPONS


def weapon_short(key: str) -> str:
    weapon = WEAPONS.get(key)
    return weapon.name if weapon else key
