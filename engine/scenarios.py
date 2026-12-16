"""Загрузка внешних карт и стартовых позиций для бенчмарка."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config
from .map import COLS, ROWS, TILE, Cover, Door, GameMap, Ladder, Site, default_covers, default_doors
from .weapons import WEAPONS


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}: ожидалось число")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label}: число должно быть конечным")
    return result


def _point(value: Any, label: str) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{label}: ожидалась пара координат")
    x, y = (_number(value[0], label), _number(value[1], label))
    if not (0 <= x < COLS * TILE and 0 <= y < ROWS * TILE):
        raise ValueError(f"{label}: координаты вне карты")
    return x, y


@dataclass(frozen=True)
class ScenarioDoor:
    id: str
    c: int
    r: int
    state: str
    kind: str = "door"
    level: int = 0


@dataclass(frozen=True)
class ScenarioCover:
    id: str
    c: int
    r: int
    material: str
    collapse_cells: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class ScenarioBomb:
    site: str
    pos: tuple[float, float]
    timer: float


@dataclass(frozen=True)
class ScenarioLoadout:
    weapon: str
    ammo: int
    reserve: int
    armor: int
    helmet: bool
    money: int
    defuse_kit: bool

    def __post_init__(self) -> None:
        if not isinstance(self.weapon, str) or self.weapon not in WEAPONS:
            raise ValueError("loadouts: неизвестное оружие")
        weapon = WEAPONS[self.weapon]
        if (type(self.ammo) is not int or not 0 <= self.ammo <= weapon.mag or
                type(self.reserve) is not int or not 0 <= self.reserve <= weapon.reserve or
                type(self.armor) is not int or not 0 <= self.armor <= config.ARMOR_POINTS or
                type(self.money) is not int or not 0 <= self.money <= config.MAX_MONEY or
                type(self.helmet) is not bool or type(self.defuse_kit) is not bool):
            raise ValueError("loadouts: некорректные боезапас, броня или деньги")


@dataclass(frozen=True)
class Scenario:
    name: str
    tiles: tuple[tuple[int, ...], ...]
    attack_spawns: tuple[tuple[float, float], ...]
    defense_spawns: tuple[tuple[float, float], ...]
    sites: tuple[Site, ...]
    digest: str
    doors: tuple[ScenarioDoor, ...] = ()
    covers: tuple[ScenarioCover, ...] = ()
    team_sizes: tuple[int, int] | None = None
    planted_bomb: ScenarioBomb | None = None
    loadouts: tuple[ScenarioLoadout, ScenarioLoadout] | None = None
    levels: tuple[tuple[int, ...], ...] | None = None
    ladders: tuple[Ladder, ...] = ()
    attack_spawn_levels: tuple[int, ...] | None = None
    defense_spawn_levels: tuple[int, ...] | None = None

    def create_map(self, team_size: int) -> GameMap:
        if self.team_sizes is not None:
            team_size = max(self.team_sizes)
        if min(len(self.attack_spawns), len(self.defense_spawns)) < team_size:
            raise ValueError(f"{self.name}: недостаточно точек спавна для состава {team_size}")
        game_map = GameMap(
            tiles=[list(row) for row in self.tiles],
            sites=list(self.sites),
            attack_spawns=list(self.attack_spawns),
            defense_spawns=list(self.defense_spawns),
            doors=[Door(door.id, door.c, door.r, door.state, door.kind, door.level)
                   for door in self.doors],
            covers=[Cover(cover.id, cover.c, cover.r, cover.material, cover.collapse_cells)
                    for cover in self.covers],
            levels=[list(row) for row in self.levels] if self.levels is not None
                   else [[0] * COLS for _ in range(ROWS)],
            ladders=list(self.ladders),
            attack_spawn_levels=(list(self.attack_spawn_levels)
                                 if self.attack_spawn_levels is not None else None),
            defense_spawn_levels=(list(self.defense_spawn_levels)
                                  if self.defense_spawn_levels is not None else None),
        )
        if self.planted_bomb is not None:
            site = game_map.site_by_name(self.planted_bomb.site)
            if site is None or not game_map.walkable_circle(
                    *self.planted_bomb.pos, config.PLAYER_RADIUS, site.level):
                raise ValueError(f"{self.name}: позиция бомбы недоступна")
        return game_map


def _parse_scenario(raw: Any) -> Scenario:
    if not isinstance(raw, dict):
        raise ValueError("сценарий должен быть объектом")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("у сценария должно быть непустое имя")
    tiles = raw.get("tiles")
    if not isinstance(tiles, list) or len(tiles) != ROWS:
        raise ValueError(f"{name}: карта должна содержать {ROWS} строк")
    for row in tiles:
        if (not isinstance(row, list) or len(row) != COLS or
                any(type(tile) is not int or tile not in (0, 1, 2) for tile in row)):
            raise ValueError(f"{name}: каждая строка карты должна содержать {COLS} тайлов 0, 1 или 2")
    raw_levels = raw.get("levels")
    if "levels" in raw and (
            not isinstance(raw_levels, list) or len(raw_levels) != ROWS or
            any(not isinstance(row, list) or len(row) != COLS or
                any(type(level) is not int or level not in (0, 1) for level in row)
                for row in raw_levels)):
        raise ValueError(f"{name}: levels должен содержать {ROWS} строк по {COLS} значений 0 или 1")
    raw_ladders = raw.get("ladders", [])
    if not isinstance(raw_ladders, list):
        raise ValueError(f"{name}: ladders должен быть списком")
    ladders = []
    for item in raw_ladders:
        if (not isinstance(item, dict) or set(item) != {"id", "lower", "upper"} or
                not isinstance(item["id"], str) or not item["id"].strip() or
                any(not isinstance(item[key], list) or len(item[key]) != 2 or
                    any(type(value) is not int for value in item[key]) for key in ("lower", "upper"))):
            raise ValueError(f"{name}: некорректное описание лестницы")
        ladders.append(Ladder(item["id"], tuple(item["lower"]), tuple(item["upper"])))
    spawns = []
    for key in ("attack_spawns", "defense_spawns"):
        points = raw.get(key)
        if not isinstance(points, list) or not points:
            raise ValueError(f"{name}: {key} должен быть непустым списком")
        spawns.append(tuple(_point(point, f"{name}: {key}") for point in points))
    spawn_levels = []
    for key, points in zip(("attack_spawn_levels", "defense_spawn_levels"), spawns):
        values = raw.get(key)
        if key in raw and (
                not isinstance(values, list) or len(values) != len(points) or
                any(type(level) is not int or level not in (0, 1) for level in values)):
            raise ValueError(f"{name}: {key} должен содержать уровень 0 или 1 для каждого спавна")
        spawn_levels.append(tuple(values) if values is not None else None)
    raw_sites = raw.get("sites")
    if not isinstance(raw_sites, list) or len(raw_sites) < 2:
        raise ValueError(f"{name}: нужны как минимум точки A и B")
    sites = []
    for item in raw_sites:
        if (not isinstance(item, dict) or not isinstance(item.get("name"), str) or
                len(item["name"]) != 1 or item["name"] not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            raise ValueError(f"{name}: некорректная точка")
        x, y = _point(item.get("pos"), f"{name}: точка {item['name']}")
        radius = _number(item.get("radius"), f"{name}: радиус точки {item['name']}")
        level = item.get("level", 0)
        if radius <= 0:
            raise ValueError(f"{name}: радиус точки должен быть положительным")
        if type(level) is not int or level not in (0, 1):
            raise ValueError(f"{name}: уровень точки должен быть 0 или 1")
        sites.append(Site(item["name"], x, y, radius, level))
    names = {site.name for site in sites}
    if not {"A", "B"}.issubset(names) or len(names) != len(sites):
        raise ValueError(f"{name}: нужны уникальные точки, включая A и B")
    raw_doors = raw.get("doors", [])
    if not isinstance(raw_doors, list):
        raise ValueError(f"{name}: doors должен быть списком")
    doors = []
    for entry in raw_doors:
        if not isinstance(entry, dict):
            raise ValueError(f"{name}: дверь должна быть объектом")
        door_id = entry.get("id")
        cell = entry.get("cell")
        status = entry.get("state", "open")
        kind = entry.get("kind", "door")
        level = entry.get("level", 0)
        if (not isinstance(door_id, str) or not door_id.strip() or
                not isinstance(cell, list) or len(cell) != 2 or
                any(type(coordinate) is not int for coordinate in cell) or
                status not in ("open", "closed") or kind not in ("door", "window") or
                type(level) is not int or level not in (0, 1)):
            raise ValueError(f"{name}: некорректное описание двери")
        doors.append(ScenarioDoor(door_id, cell[0], cell[1], status, kind, level))
    raw_covers = raw.get("covers", [])
    if not isinstance(raw_covers, list):
        raise ValueError(f"{name}: covers должен быть списком")
    covers = []
    for entry in raw_covers:
        if not isinstance(entry, dict):
            raise ValueError(f"{name}: укрытие должно быть объектом")
        cover_id, cell, material = entry.get("id"), entry.get("cell"), entry.get("material")
        collapse_cells = entry.get("collapse_cells", [])
        if (not isinstance(cover_id, str) or not cover_id.strip() or
                not isinstance(cell, list) or len(cell) != 2 or
                any(type(coordinate) is not int for coordinate in cell) or
                not isinstance(material, str) or material not in config.COVER_MATERIALS or
                not isinstance(collapse_cells, list) or
                any(not isinstance(point, list) or len(point) != 2 or
                    any(type(value) is not int for value in point) for point in collapse_cells)):
            raise ValueError(f"{name}: некорректное описание укрытия")
        covers.append(ScenarioCover(cover_id, cell[0], cell[1], material,
                                    tuple(tuple(point) for point in collapse_cells)))
    raw_sizes = raw.get("team_sizes")
    team_sizes = None
    if "team_sizes" in raw:
        if (not isinstance(raw_sizes, dict) or set(raw_sizes) != {"attack", "defense"} or
                any(type(value) is not int or not 1 <= value <= config.MAX_TEAM_SIZE
                    for value in raw_sizes.values())):
            raise ValueError(f"{name}: team_sizes должен задавать attack и defense от 1 до {config.MAX_TEAM_SIZE}")
        team_sizes = (raw_sizes["attack"], raw_sizes["defense"])
    planted_bomb = None
    if "planted_bomb" in raw:
        bomb = raw["planted_bomb"]
        if not isinstance(bomb, dict) or set(bomb) != {"site", "pos", "timer"}:
            raise ValueError(f"{name}: planted_bomb должен задавать site, pos и timer")
        site = next((item for item in sites if item.name == bomb["site"]), None)
        if site is None:
            raise ValueError(f"{name}: неизвестная точка бомбы")
        pos = _point(bomb["pos"], f"{name}: позиция бомбы")
        timer = _number(bomb["timer"], f"{name}: таймер бомбы")
        if not 0 < timer <= config.BOMB_TIMER or math.dist(pos, site.pos) > site.radius:
            raise ValueError(f"{name}: неверная позиция или таймер бомбы")
        planted_bomb = ScenarioBomb(site.name, pos, timer)
    loadouts = None
    if "loadouts" in raw:
        raw_loadouts = raw["loadouts"]
        fields = {"weapon", "ammo", "reserve", "armor", "helmet", "money", "defuse_kit"}
        if (not isinstance(raw_loadouts, dict) or set(raw_loadouts) != {"attack", "defense"} or
                any(not isinstance(item, dict) or set(item) != fields
                    for item in raw_loadouts.values())):
            raise ValueError(f"{name}: loadouts должен полностью описывать обе стороны")
        attack = ScenarioLoadout(**raw_loadouts["attack"])
        defense = ScenarioLoadout(**raw_loadouts["defense"])
        if attack.defuse_kit:
            raise ValueError(f"{name}: набор для разминирования доступен только защите")
        loadouts = (attack, defense)
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":"),
                                      ensure_ascii=False).encode("utf-8")).hexdigest()
    scenario = Scenario(name, tuple(tuple(row) for row in tiles),
                        spawns[0], spawns[1], tuple(sites), digest, tuple(doors), tuple(covers),
                        team_sizes, planted_bomb, loadouts,
                        tuple(tuple(row) for row in raw_levels) if raw_levels is not None else None,
                        tuple(ladders), spawn_levels[0], spawn_levels[1])
    scenario.create_map(1)
    return scenario


def load_scenarios(path: Path) -> list[Scenario]:
    """Читает и проверяет набор сценариев до начала вычисления матчей."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("format_version") != 1 or
            type(data.get("format_version")) is not int):
        raise ValueError("ожидался набор сценариев format_version=1")
    entries = data.get("scenarios")
    if not isinstance(entries, list) or not entries:
        raise ValueError("scenarios должен быть непустым списком")
    scenarios = [_parse_scenario(entry) for entry in entries]
    if len({scenario.name for scenario in scenarios}) != len(scenarios):
        raise ValueError("имена сценариев должны быть уникальными")
    return scenarios


def benchmark_scenarios() -> list[Scenario]:
    """Встроенные воспроизводимые ситуации на стандартной карте."""
    game_map = GameMap(doors=default_doors(), covers=default_covers())
    base = {
        "tiles": game_map.tiles,
        "attack_spawns": [list(pos) for pos in game_map.attack_spawns],
        "defense_spawns": [list(pos) for pos in game_map.defense_spawns],
        "sites": [{"name": site.name, "pos": list(site.pos), "radius": site.radius}
                  for site in game_map.sites],
        "doors": [{"id": door.id, "cell": [door.c, door.r],
                   "state": door.state, "kind": door.kind} for door in game_map.doors],
        "covers": [{"id": cover.id, "cell": [cover.c, cover.r],
                    "material": cover.material} for cover in game_map.covers],
    }
    pistol = {"weapon": "glock", "ammo": 20, "reserve": 60, "armor": 0,
              "helmet": False, "money": 0, "defuse_kit": False}
    attack_near = [[240, 112], [272, 80], [304, 112]]
    defense_near = [[176, 240], [208, 272], [144, 272]]
    post_plant = {"site": "A", "pos": list(game_map.sites[0].pos),
                  "timer": min(20.0, config.BOMB_TIMER)}
    variants = [
        {"name": "duel", "team_sizes": {"attack": 1, "defense": 1},
         "attack_spawns": attack_near, "defense_spawns": defense_near},
        {"name": "eco", "loadouts": {"attack": pistol, "defense": dict(pistol)}},
        {"name": "post_plant", "team_sizes": {"attack": 3, "defense": 3},
         "planted_bomb": post_plant,
         "attack_spawns": attack_near, "defense_spawns": defense_near},
        {"name": "retake", "team_sizes": {"attack": 2, "defense": 3},
         "planted_bomb": post_plant,
         "attack_spawns": attack_near, "defense_spawns": defense_near},
        {"name": "execute", "team_sizes": {"attack": 3, "defense": 3},
         "attack_spawns": attack_near, "defense_spawns": defense_near},
        {"name": "fake", "team_sizes": {"attack": 3, "defense": 3},
         "attack_spawns": [attack_near[0], attack_near[1], [1104, 624]],
         "defense_spawns": [defense_near[0], defense_near[1], [944, 656]]},
        {"name": "1v2", "team_sizes": {"attack": 1, "defense": 2}},
        {"name": "3v5", "team_sizes": {"attack": 3, "defense": 5}},
    ]
    return [_parse_scenario({**base, **variant}) for variant in variants]
