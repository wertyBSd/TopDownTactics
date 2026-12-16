"""Сущности симуляции: игрок, бомба, летящая граната."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Set, Tuple

from . import config
from .weapons import DEFAULT_WEAPON, WEAPONS, Weapon


@dataclass
class Player:
    pid: int
    name: str
    team: str
    team_index: int
    index: int
    side: str = config.ATTACK
    x: float = 0.0
    y: float = 0.0
    angle: float = 0.0
    hp: int = config.PLAYER_HP
    armor: int = 0
    has_helmet: bool = False
    money: int = config.START_MONEY
    alive: bool = True
    weapon_key: str = DEFAULT_WEAPON
    has_weapon: bool = True
    ammo: int = 20
    reserve: int = 60
    reloading: bool = False
    reload_timer: float = 0.0
    fire_timer: float = 0.0
    grenades: Dict[str, int] = field(default_factory=lambda: {"he": 0, "smoke": 0, "flash": 0})
    has_bomb: bool = False
    kills: int = 0
    deaths: int = 0
    damage_dealt: int = 0
    shots_fired: int = 0
    shots_hit: int = 0
    blind: float = 0.0
    plant_progress: float = 0.0
    defuse_progress: float = 0.0
    is_planting: bool = False
    is_defusing: bool = False
    runner: Any = None
    last_seen: Dict[int, Tuple[float, float, float]] = field(default_factory=dict)
    step_timer: float = 0.0
    chat_count: int = 0
    radio_count: int = 0
    radio_time: float = -999.0
    buy_intent: Optional[str] = None
    last_attacker: Optional[int] = None
    match_disabled: bool = False
    moving: bool = False
    crouching: bool = False
    walking: bool = False
    scoped: bool = False
    planted_bombs: int = 0
    defused_bombs: int = 0
    last_action: Dict[str, Any] = field(default_factory=dict)
    has_defuse_kit: bool = False
    intel_contacts: Dict[int, Tuple[float, float, float, str, float]] = field(default_factory=dict)
    known_smokes: Set[Tuple[float, float, float, float]] = field(default_factory=set)
    level: int = 0

    # ------------------------------------------------------------------
    @property
    def weapon(self) -> Weapon:
        return WEAPONS.get(self.weapon_key, WEAPONS[DEFAULT_WEAPON])

    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)

    @property
    def alive_and_well(self) -> bool:
        return self.alive and self.hp > 0

    @property
    def speed(self) -> float:
        weight_mult = 1.0 - config.GRENADE_SPEED_PENALTY * sum(self.grenades.values())
        stance_mult = (config.CROUCH_SPEED_MULT if self.crouching else
                       config.WALK_SPEED_MULT if self.walking else 1.0)
        scope_mult = config.SCOPE_SPEED_MULT if self.scoped else 1.0
        return config.BASE_SPEED * self.weapon.move_mult * weight_mult * stance_mult * scope_mult

    @property
    def view_range(self) -> float:
        return config.SCOPE_VIEW_RANGE if self.scoped else config.VIEW_RANGE

    @property
    def view_fov(self) -> float:
        return config.SCOPE_FOV if self.scoped else config.VIEW_FOV

    # ------------------------------------------------------------------
    def set_weapon(self, key: str) -> None:
        if key not in WEAPONS:
            return
        self.weapon_key = key
        self.has_weapon = True
        self.scoped = False
        weapon = WEAPONS[key]
        self.ammo = weapon.mag
        self.reserve = weapon.reserve
        self.reloading = False
        self.reload_timer = 0.0
        self.fire_timer = 0.0

    def give_money(self, amount: int) -> None:
        self.money = max(0, min(config.MAX_MONEY, self.money + int(amount)))

    def spawn_at(self, pos: Tuple[float, float], angle: float = 0.0) -> None:
        self.x, self.y = float(pos[0]), float(pos[1])
        self.angle = angle
        self.hp = config.PLAYER_HP
        self.alive = True
        self.blind = 0.0
        self.plant_progress = 0.0
        self.defuse_progress = 0.0
        self.is_planting = False
        self.is_defusing = False
        self.last_seen.clear()
        self.intel_contacts.clear()
        self.known_smokes.clear()
        self.step_timer = 0.0
        self.chat_count = 0
        self.radio_count = 0
        self.radio_time = -999.0
        self.buy_intent = None
        self.moving = False
        self.crouching = False
        self.walking = False
        self.scoped = False
        self.last_action = {}
        self.reloading = False
        self.reload_timer = 0.0
        self.fire_timer = 0.0
        self.last_attacker = None
        if not self.has_weapon:
            self.set_weapon(DEFAULT_WEAPON)
        # Патроны пополняются каждый раунд, но оружие и броня
        # сохраняются только если игрок выжил (см. Match._start_round).
        self.ammo = self.weapon.mag
        self.reserve = self.weapon.reserve

    def strip_gear(self) -> None:
        """Сброс снаряжения после смерти."""
        self.weapon_key = DEFAULT_WEAPON
        self.has_weapon = True
        self.scoped = False
        self.ammo = WEAPONS[DEFAULT_WEAPON].mag
        self.reserve = WEAPONS[DEFAULT_WEAPON].reserve
        self.armor = 0
        self.has_helmet = False
        self.has_defuse_kit = False
        self.grenades = {"he": 0, "smoke": 0, "flash": 0}
        self.has_bomb = False
        self.reloading = False
        self.reload_timer = 0.0

    def to_info(self) -> dict:
        return {
            "id": self.pid,
            "name": self.name,
            "team": self.team,
            "side": self.side,
            "pos": (round(self.x, 2), round(self.y, 2)),
            "hp": self.hp,
            "armor": self.armor,
            "alive": self.alive,
            "weapon": self.weapon_key,
            "weapon_name": self.weapon.name,
        }


@dataclass(frozen=True)
class DroppedWeapon:
    id: int
    x: float
    y: float
    weapon_key: str
    ammo: int
    reserve: int
    level: int = 0

    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)


@dataclass
class Hostage:
    x: float
    y: float
    carrier: Optional[int] = None
    rescued: bool = False
    level: int = 0

    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)


@dataclass
class Bomb:
    """Состояние бомбы в раунде."""

    state: str = "carried"       # carried | dropped | planted | defused | exploded
    carrier: Optional[int] = None
    x: float = 0.0
    y: float = 0.0
    site: Optional[str] = None
    timer: float = config.BOMB_TIMER
    defuse_progress: float = 0.0
    planted_by: Optional[int] = None
    planted_by_name: Optional[str] = None
    defused_by: Optional[int] = None
    defused_by_name: Optional[str] = None
    explode_tick: int = 0
    level: int = 0

    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)

    @property
    def planted(self) -> bool:
        return self.state == "planted"

    def reset(self, carrier: Optional[int], pos: Tuple[float, float] = (0.0, 0.0),
              level: int = 0) -> None:
        self.state = "carried" if carrier is not None else "dropped"
        self.carrier = carrier
        self.x, self.y = pos
        self.level = level
        self.site = None
        self.timer = config.BOMB_TIMER
        self.defuse_progress = 0.0
        self.planted_by = None
        self.planted_by_name = None
        self.defused_by = None
        self.defused_by_name = None
        self.explode_tick = 0


@dataclass
class FireZone:
    x: float
    y: float
    radius: float
    until: float
    next_damage: float
    owner_pid: int
    side: str

    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)


@dataclass
class Decoy:
    x: float
    y: float
    team: str
    until: float
    next_sound: float
    sounds_emitted: int = 0

    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)


@dataclass
class Grenade:
    kind: str
    x: float
    y: float
    tx: float
    ty: float
    travel: float
    elapsed: float
    owner_pid: int
    owner_name: str
    team: str
    side: str
    vx: float = 0.0
    vy: float = 0.0
    distance_travelled: float = 0.0

    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)

    @property
    def done(self) -> bool:
        return self.elapsed >= self.travel
