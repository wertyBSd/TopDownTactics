"""Правила раунда: фазы, бомба, условия победы."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

from . import config
from .entities import Player

BUY = "buy"
LIVE = "live"
ENDED = "ended"
MATCH_END = "match_end"

REASON_LABELS = {
    "elimination": "уничтожение",
    "time": "время истекло",
    "bomb_exploded": "бомба взорвана",
    "bomb_defused": "бомба разминирована",
    "hostage_rescued": "заложник спасён",
    "vip_extracted": "VIP эвакуирован",
    "vip_killed": "VIP убит",
}


@dataclass
class RoundResult:
    number: int
    winner_team: Optional[int]
    winner_side: Optional[str]
    reason: str
    score: Tuple[int, int]
    duration: float
    active_sites: Tuple[str, ...] = ()
    attacking_team: Optional[int] = None
    bomb_planted: bool = False
    first_contacts: Tuple[Optional[float], Optional[float]] = (None, None)

    @property
    def reason_label(self) -> str:
        return REASON_LABELS.get(self.reason, self.reason)


@dataclass
class RoundState:
    number: int = 1
    phase: str = BUY
    time_left: float = config.ROUND_TIME
    buy_left: float = config.BUY_TIME
    end_left: float = 0.0
    duration: float = 0.0
    result: Optional[RoundResult] = None


def reset_round_timers(state: RoundState, number: int) -> None:
    state.number = number
    state.phase = BUY
    state.time_left = config.ROUND_TIME
    state.buy_left = config.BUY_TIME
    state.end_left = 0.0
    state.duration = 0.0
    state.result = None


# ---------------------------------------------------------------------------
# Бомба
# ---------------------------------------------------------------------------
def plant_bomb(match, player: Player, site) -> None:
    bomb = match.bomb
    bomb.state = "planted"
    bomb.carrier = None
    bomb.x, bomb.y = player.pos
    bomb.level = player.level
    bomb.site = site.name
    bomb.timer = config.BOMB_TIMER
    bomb.defuse_progress = 0.0
    bomb.planted_by = player.pid
    bomb.planted_by_name = player.name
    player.has_bomb = False
    player.plant_progress = 0.0
    player.is_planting = False
    player.give_money(config.PLANT_REWARD)
    player.planted_bombs = getattr(player, "planted_bombs", 0) + 1
    match.add_sound(player.x, player.y, "plant", player.team, player.pid)
    match.add_bomb_event("planted", player, site.name)


def defuse_bomb(match, player: Player) -> None:
    bomb = match.bomb
    bomb.state = "defused"
    bomb.defused_by = player.pid
    bomb.defused_by_name = player.name
    bomb.defuse_progress = config.DEFUSE_TIME
    player.is_defusing = False
    player.defuse_progress = 0.0
    player.give_money(config.DEFUSE_REWARD)
    player.defused_bombs = getattr(player, "defused_bombs", 0) + 1
    match.add_sound(player.x, player.y, "defuse", player.team, player.pid)
    match.add_bomb_event("defused", player, bomb.site or "")


def update_plant(match, player: Player, want: bool, dt: float) -> None:
    """Прогресс закладки. Сбрасывается при движении/отмене/смерти."""
    if not want:
        player.plant_progress = 0.0
        player.is_planting = False
        return
    if (not player.alive or player.side != config.ATTACK or not player.has_bomb
            or match.bomb.state != "carried" or player.moving):
        player.plant_progress = 0.0
        player.is_planting = False
        return
    from .geometry import v_dist
    site = next((item for item in match.active_sites
                 if v_dist(player.pos, item.pos) <= item.radius and
                 (player.level == item.level or getattr(match, "_legacy_object_levels", False))), None)
    if site is None:
        player.plant_progress = 0.0
        player.is_planting = False
        return
    if not player.is_planting:
        match.add_sound(player.x, player.y, "plant", player.team, player.pid)
    player.is_planting = True
    player.plant_progress = min(config.PLANT_TIME, player.plant_progress + dt)
    if player.plant_progress >= config.PLANT_TIME:
        plant_bomb(match, player, site)


def update_defuse(match, player: Player, want: bool, dt: float) -> None:
    """Прогресс разминирования (общий для бомбы)."""
    bomb = match.bomb
    if not want:
        player.defuse_progress = 0.0
        player.is_defusing = False
        bomb.defuse_progress = 0.0
        return
    if (not player.alive or player.side != config.DEFENSE or bomb.state != "planted"
            or player.moving):
        player.defuse_progress = 0.0
        player.is_defusing = False
        bomb.defuse_progress = 0.0
        return
    from .geometry import v_dist
    if (v_dist(player.pos, bomb.pos) > config.BOMB_DEFUSE_RADIUS or
            (player.level != bomb.level and not getattr(match, "_legacy_object_levels", False))):
        player.defuse_progress = 0.0
        player.is_defusing = False
        bomb.defuse_progress = 0.0
        return
    if not player.is_defusing:
        match.add_sound(player.x, player.y, "defuse", player.team, player.pid)
    player.is_defusing = True
    rate = config.DEFUSE_KIT_MULT if player.has_defuse_kit else 1.0
    bomb.defuse_progress = min(config.DEFUSE_TIME, bomb.defuse_progress + dt * rate)
    player.defuse_progress = bomb.defuse_progress
    if bomb.defuse_progress >= config.DEFUSE_TIME:
        defuse_bomb(match, player)


def tick_bomb(match, dt: float) -> None:
    bomb = match.bomb
    if bomb.state != "planted":
        return
    bomb.timer -= dt
    if bomb.timer <= 0:
        bomb.timer = 0.0
        bomb.state = "exploded"
        match.add_bomb_event("exploded", None, bomb.site or "")
        match.explode_bomb(bomb.x, bomb.y)


def resolve_winner(match, state: RoundState) -> Optional[Tuple[str, str]]:
    """Возвращает ``(сторона-победитель, причина)`` или ``None``."""
    if match.mode == "vip":
        vip = match.player_by_id(match.vip_id)
        if vip is None:
            raise RuntimeError("VIP не назначен")
        if not vip.alive:
            return config.DEFENSE, "vip_killed"
        from .geometry import v_dist
        destination = match.map.sites[0].pos
        if (v_dist(vip.pos, destination) <= config.VIP_EXTRACT_RADIUS and
                (vip.level == match.map.sites[0].level or
                 getattr(match, "_legacy_object_levels", False)) and
                match.map.los_clear(vip.pos, destination)):
            return config.ATTACK, "vip_extracted"
        if not any(p.alive and p.side == config.DEFENSE for p in match.players):
            return config.ATTACK, "elimination"
        if state.time_left <= 0:
            return config.DEFENSE, "time"
        return None
    if match.mode == "hostage":
        if match.hostage is None:
            raise RuntimeError("Заложник не создан")
        if match.hostage.rescued:
            return config.DEFENSE, "hostage_rescued"
        attackers = sum(1 for p in match.players if p.side == config.ATTACK and p.alive)
        defenders = sum(1 for p in match.players if p.side == config.DEFENSE and p.alive)
        if defenders == 0:
            return config.ATTACK, "elimination"
        if attackers == 0:
            return config.DEFENSE, "elimination"
        if state.time_left <= 0:
            return config.ATTACK, "time"
        return None
    bomb = match.bomb
    if bomb.state == "exploded":
        return config.ATTACK, "bomb_exploded"
    if bomb.state == "defused":
        return config.DEFENSE, "bomb_defused"

    attackers = sum(1 for p in match.players if p.side == config.ATTACK and p.alive)
    defenders = sum(1 for p in match.players if p.side == config.DEFENSE and p.alive)

    if defenders == 0:
        return config.ATTACK, "elimination"
    if attackers == 0 and not bomb.planted:
        return config.DEFENSE, "elimination"
    if state.time_left <= 0 and not bomb.planted:
        return config.DEFENSE, "time"
    return None
