"""Экономика: покупки, награды за киллы и исход раунда."""

from __future__ import annotations

from typing import Iterable, Tuple

from . import config
from .entities import Player
from .weapons import ARMOR_NAME, BUYABLE_WEAPONS, GRENADES, WEAPONS


def item_price(item: str) -> int:
    if item == "armor":
        return config.ARMOR_PRICE
    if item == "helmet":
        return config.HELMET_PRICE
    if item == "defuse_kit":
        return config.DEFUSE_KIT_PRICE
    if item in GRENADES:
        return int(GRENADES[item]["price"])
    if item in WEAPONS:
        return int(WEAPONS[item].price)
    return -1


def item_label(item: str) -> str:
    if item == "armor":
        return ARMOR_NAME
    if item == "helmet":
        return "шлем"
    if item == "defuse_kit":
        return "набор для разминирования"
    if item in GRENADES:
        return GRENADES[item]["name"]
    if item in WEAPONS:
        return WEAPONS[item].name
    return item


def purchase(player: Player, item: str) -> Tuple[bool, str]:
    """Покупает предмет. Возвращает ``(успех, причина_отказа)``."""
    if not isinstance(item, str):
        return False, "неизвестный предмет"
    key = item.strip().lower()
    price = item_price(key)
    if price < 0:
        return False, f"неизвестный предмет: {item}"
    if price > player.money:
        return False, f"не хватает денег на {item_label(key)}"

    if key == "armor":
        if player.armor >= config.ARMOR_POINTS:
            return False, "броня уже надета"
        player.money -= price
        player.armor = config.ARMOR_POINTS
        return True, ""

    if key == "helmet":
        if player.has_helmet:
            return False, "шлем уже надет"
        player.money -= price
        player.has_helmet = True
        return True, ""

    if key == "defuse_kit":
        if player.side != config.DEFENSE:
            return False, "набор доступен только защите"
        if player.has_defuse_kit:
            return False, "набор уже есть"
        player.money -= price
        player.has_defuse_kit = True
        return True, ""

    if key in GRENADES:
        if ((key == "molotov" and player.side != config.ATTACK) or
                (key == "incendiary" and player.side != config.DEFENSE)):
            return False, "граната недоступна этой стороне"
        if key in ("molotov", "incendiary") and any(
                player.grenades.get(kind, 0) for kind in ("molotov", "incendiary")):
            return False, "зажигательная граната уже есть"
        if player.grenades.get(key, 0) >= 1:
            return False, f"уже есть {item_label(key)}"
        if sum(player.grenades.values()) >= config.GRENADE_LIMIT:
            return False, "достигнут лимит гранат"
        player.money -= price
        player.grenades[key] = player.grenades.get(key, 0) + 1
        return True, ""

    if key in WEAPONS:
        if key not in BUYABLE_WEAPONS:
            return False, "это оружие нельзя купить"
        if player.weapon_key == key:
            return False, "оружие уже в руках"
        player.money -= price
        player.set_weapon(key)
        return True, ""

    return False, "неизвестный предмет"


def loss_bonus(loss_streak: int) -> int:
    """Бонус за поражение: 1400, 1900, 2400, 2900, далее 3400."""
    if loss_streak <= 0:
        return 0
    index = min(loss_streak, len(config.LOSS_REWARDS)) - 1
    return int(config.LOSS_REWARDS[index])


def award_kill(killer: Player) -> None:
    killer.give_money(config.KILL_REWARD)


def award_win(players: Iterable[Player]) -> None:
    for player in players:
        player.give_money(config.WIN_REWARD)


def award_loss(players: Iterable[Player], loss_streak: int) -> int:
    bonus = loss_bonus(loss_streak)
    for player in players:
        player.give_money(bonus)
    return bonus
