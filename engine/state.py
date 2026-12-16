"""Формирование наблюдения (state) для одного бота.

Бот получает только те данные, которые «видит» и «слышит» его персонаж:
враги фильтруются по конусу обзора, дистанции и линии видимости,
а информация о союзниках доступна полностью в рамках командной связи.

Словари состояния переиспользуются между тиками ради скорости; бот должен
только читать их и возвращать новое действие.
"""

from __future__ import annotations

import math
import zlib
from typing import Dict, List, Optional, Tuple

from . import config, economy
from .geometry import angle_diff, angle_to, clamp, v_dist
from .map import EMPTY, Door
from .weapons import (
    BLIND_SPREAD_BONUS,
    GRENADES,
    MOVE_SPREAD_MULT,
    WEAPONS,
    current_spread,
)

SOUND_RADIUS = {
    "shot": config.SHOT_HEAR_RADIUS,
    "step": config.STEP_HEAR_RADIUS,
    "explosion": 1400.0,
    "plant": 800.0,
    "defuse": 800.0,
    "knife": config.KNIFE_HEAR_RADIUS,
    "smoke": 550.0,
    "flash": 550.0,
    "door": 500.0,
    "breach": 900.0,
    "grenade_bounce": 300.0,
    "alarm": 1400.0,
}

#: Для этих звуков сторона источника очевидна (закладка/разминирование).
TEAM_KNOWN_SOUNDS = frozenset({"plant", "defuse"})


def _noise(seed: int, *parts) -> float:
    """Детерминированный «шум» в диапазоне [-1, 1].

    Не зависит от порядка вызовов и общего RNG матча, поэтому одинаковый
    seed и одинаковые события дают одинаковую картину.
    """
    raw = ":".join(str(p) for p in (seed,) + parts).encode("utf-8")
    return (zlib.crc32(raw) / 0xFFFFFFFF) * 2.0 - 1.0


def _memory_uncertainty(age: float) -> float:
    """Насколько расплылась память о враге за ``age`` секунд."""
    return min(
        config.MEMORY_MAX_UNCERTAINTY,
        config.MEMORY_UNCERTAINTY_BASE + config.MEMORY_UNCERTAINTY_PER_SEC * max(0.0, age),
    )


class StateBuilder:
    def __init__(self, match):
        self.match = match
        self.legacy_observations = getattr(match, "_legacy_observations", False)
        self.has_elevation = any(1 in row for row in match.map.levels)
        self.has_collapses = any(cover.collapse_cells for cover in match.map.covers)
        self._static = self._build_static(match)
        self._cache: Dict[int, dict] = {}
        self._enemy_pool: Dict[int, Dict[int, dict]] = {}
        self._mate_pool: Dict[int, Dict[int, dict]] = {}
        self._known_doors: Dict[int, Dict[str, str]] = {}
        self._known_covers: Dict[int, Dict[str, bool]] = {}
        self._known_rubble: Dict[int, set[Tuple[int, int]]] = {}
        self._door_signatures: Dict[int, tuple] = {}
        self._door_revisions: Dict[int, int] = {}

    def _build_static(self, match) -> dict:
        game_map = match.map
        walls = [
            {"x": w.x, "y": w.y, "w": w.w, "h": w.h, "penetrable": w.penetrable}
            for w in game_map.static_walls
        ]
        sites = [
            {"name": s.name, "pos": (s.x, s.y), "radius": s.radius,
             **({"level": s.level} if not getattr(match, "_legacy_object_levels", False) else {})}
            for s in game_map.sites
        ]
        shop = {"armor": config.ARMOR_PRICE, "helmet": config.HELMET_PRICE,
                "defuse_kit": config.DEFUSE_KIT_PRICE}
        for key, weapon in WEAPONS.items():
            shop[key] = weapon.price
        for key, data in GRENADES.items():
            shop[key] = data["price"]
        weapon_catalog = {
            key: {
                "name": w.name,
                "category": w.category,
                "price": w.price,
                "damage": w.damage,
                "rpm": w.rpm,
                "spread": w.spread,
                "range": w.range,
                "mag": w.mag,
                "reload": w.reload,
                "move_mult": w.move_mult,
            }
            for key, w in WEAPONS.items()
        }
        static = {
            "walls": walls,
            "sites": sites,
            "nav": [[int(tile == EMPTY) for tile in row] for row in game_map.tiles],
            "map": {
                "width": game_map.width,
                "height": game_map.height,
                "tile": game_map.tile_size,
            },
            "shop": shop,
            "weapons": weapon_catalog,
            "spread_rules": {
                "move_mult": MOVE_SPREAD_MULT,
                "blind_bonus": BLIND_SPREAD_BONUS,
                "crouch_mult": config.CROUCH_SPREAD_MULT,
                "scope_mult": config.SCOPE_SPREAD_MULT,
                "target_radius": config.PLAYER_RADIUS,
            },
            "view_range": config.VIEW_RANGE,
            "fov": config.VIEW_FOV,
            "team_size": len(match.teams[0].players),
        }
        if not self.legacy_observations:
            static["levels"] = [row[:] for row in game_map.levels]
            static["ladders"] = [
                {"id": ladder.id, "lower": ladder.lower, "upper": ladder.upper}
                for ladder in game_map.ladders
            ]
        return static

    # ------------------------------------------------------------------
    def reset_door_knowledge(self) -> None:
        self._known_doors.clear()
        self._known_covers.clear()
        self._known_rubble.clear()

    def remember_door(self, player, door: Door) -> None:
        self._known_doors.setdefault(player.pid, {})[door.id] = door.state

    def _update_doors(self, player, state: dict) -> None:
        game_map = self.match.map
        known = self._known_doors.setdefault(player.pid, {})
        known_covers = self._known_covers.setdefault(player.pid, {})
        known_rubble = self._known_rubble.setdefault(player.pid, set())
        if self.match.honest_info:
            for item in [*game_map.doors, *game_map.covers]:
                distance = v_dist(player.pos, item.pos)
                in_view = distance <= config.PROXIMITY_RADIUS or (
                    distance <= player.view_range and
                    abs(angle_diff(angle_to(player.pos, item.pos), player.angle)) <= player.view_fov / 2
                )
                if (player.alive and player.blind <= 0 and in_view and
                        game_map.los_clear(player.pos, item.pos, self.match.smokes,
                                           ignored_door=item)):
                    if isinstance(item, Door):
                        known[item.id] = item.state
                    else:
                        known_covers[item.id] = item.broken
            for c, r in game_map.rubble_cells:
                pos = ((c + 0.5) * game_map.tile_size, (r + 0.5) * game_map.tile_size)
                distance = v_dist(player.pos, pos)
                in_view = distance <= config.PROXIMITY_RADIUS or (
                    distance <= player.view_range and
                    abs(angle_diff(angle_to(player.pos, pos), player.angle)) <= player.view_fov / 2
                )
                if (player.alive and player.blind <= 0 and in_view and
                        game_map.los_clear(player.pos, pos, self.match.smokes, ignored_cell=(c, r))):
                    known_rubble.add((c, r))
            observed = known
            observed_covers = known_covers
            observed_rubble = known_rubble
        else:
            observed = {door.id: door.state for door in game_map.doors}
            observed_covers = {cover.id: cover.broken for cover in game_map.covers}
            observed_rubble = game_map.rubble_cells
        signature = (
            tuple((door.id, observed[door.id]) for door in game_map.doors if door.id in observed),
            tuple((cover.id, observed_covers[cover.id]) for cover in game_map.covers
                  if cover.id in observed_covers),
        )
        if not self.legacy_observations and self.has_elevation:
            signature += (player.level,)
        if self.has_collapses:
            signature += (tuple(sorted(observed_rubble)),)
        if signature != self._door_signatures.get(player.pid) or "doors" not in state:
            self._door_signatures[player.pid] = signature
            self._door_revisions[player.pid] = self._door_revisions.get(player.pid, 0) + 1
            nav = [row[:] for row in self._static["nav"]]
            walls = list(self._static["walls"])
            doors = []
            for door in game_map.doors:
                if door.id not in observed:
                    continue
                status = observed[door.id]
                doors.append({"id": door.id, "pos": door.pos, "state": status, "kind": door.kind,
                              **({"level": door.level}
                                 if not getattr(self.match, "_legacy_door_levels", False) else {})})
                if status == "closed":
                    nav[door.r][door.c] = 0
                    x, y, w, h = door.rect
                    walls.append({"x": x, "y": y, "w": w, "h": h,
                                  "penetrable": door.kind == "window",
                                  "transparent": door.kind == "window"})
            covers = []
            for cover in game_map.covers:
                if cover.id not in observed_covers:
                    continue
                broken = observed_covers[cover.id]
                covers.append({"id": cover.id, "pos": cover.pos,
                               "material": cover.material, "broken": broken,
                               **({"collapse_cells": cover.collapse_cells}
                                  if cover.collapse_cells else {})})
                if not broken:
                    nav[cover.r][cover.c] = 0
                    x, y, w, h = cover.rect
                    walls.append({"x": x, "y": y, "w": w, "h": h,
                                  "penetrable": config.COVER_MATERIALS[cover.material]["damage_mult"] > 0,
                                  "material": cover.material})
            for c, r in sorted(observed_rubble):
                nav[r][c] = 0
                walls.append({"x": c * game_map.tile_size, "y": r * game_map.tile_size,
                              "w": game_map.tile_size, "h": game_map.tile_size,
                              "penetrable": False, "material": "rubble"})
            state["doors"] = doors
            state["covers"] = covers
            state["walls"] = walls
            if not getattr(self.match, "_legacy_collapse_observations", False):
                state["rubble"] = [{"cell": (c, r)} for c, r in sorted(observed_rubble)]
            if not self.legacy_observations:
                state["nav_ground"] = nav
                if player.level == 1:
                    nav = [[int(cell and game_map.levels[r][c] == 1)
                            for c, cell in enumerate(row)] for r, row in enumerate(nav)]
            state["nav"] = nav
        state["map_revision"] = self._door_revisions[player.pid]

    # ------------------------------------------------------------------
    def _can_see(self, observer, target) -> bool:
        if not observer.alive or observer.blind > 0.0:
            return False
        if v_dist(observer.pos, target.pos) > observer.view_range:
            return False
        direction = angle_to(observer.pos, target.pos)
        if abs(angle_diff(direction, observer.angle)) > observer.view_fov / 2.0:
            return False
        return self.match.map.los_clear(observer.pos, target.pos, self.match.smokes)

    def _player_visibility(self, observer, target) -> Tuple[bool, bool]:
        if self._can_see(observer, target):
            return True, False
        if (observer.alive and observer.blind <= 0.0
                and v_dist(observer.pos, target.pos) <= config.PROXIMITY_RADIUS
                and self.match.map.los_clear(observer.pos, target.pos, self.match.smokes)):
            return True, True
        return False, False

    # ------------------------------------------------------------------
    def _new_state(self, player) -> dict:
        state = dict(self._static)
        state.update({
            "tick": 0,
            "time": 0.0,
            "time_total": 0.0,
            "round": {},
            "score": {"us": 0, "them": 0},
            "economy": {},
            "me": {},
            "teammates": [],
            "enemies": [],
            "known_enemies": [],
            "sounds": [],
            "smokes": [],
            "decoys": [],
            "fires": [],
            "ground_weapons": [],
            "bomb": {},
            "combat": {},
            "team_messages": [],
            "public_messages": [],
            "events": [],
            "spawn": None,
            "seed": self.match.seed,
            "team_size": len(self.match.teams[0].players),
        })
        self._cache[player.pid] = state
        self._enemy_pool[player.pid] = {}
        self._mate_pool[player.pid] = {}
        return state

    # ------------------------------------------------------------------
    def build(self, player) -> dict:
        match = self.match
        state = self._cache.get(player.pid) or self._new_state(player)
        self._update_doors(player, state)
        state["fov"] = player.view_fov
        state["view_range"] = player.view_range
        state["api_version"] = 2 if match.honest_info else 1
        state["rules"] = {
            "honest_info": match.honest_info, "headshots": True, "mode": match.mode,
            "site_policy": match.site_policy,
            "buy_enabled": match.loadouts is None,
            "team_separation": match.team_separation,
            "team_separation_speed": config.TEAM_SEPARATION_SPEED,
            "grenade_limit": config.GRENADE_LIMIT,
            "grenade_types": list(GRENADES),
            "grenade_speed_penalty": config.GRENADE_SPEED_PENALTY,
            "grenade_max_distance": config.GRENADE_RANGE,
            "grenade_min_fuse": config.GRENADE_MIN_FUSE,
            "grenade_max_fuse": config.GRENADE_MAX_FUSE,
            "grenade_bounce_mult": config.GRENADE_BOUNCE_MULT,
            "crouch_speed_mult": config.CROUCH_SPEED_MULT,
            "walk_speed_mult": config.WALK_SPEED_MULT,
            "scope_speed_mult": config.SCOPE_SPEED_MULT,
            "scope_view_range": config.SCOPE_VIEW_RANGE,
            "scope_fov": config.SCOPE_FOV,
            "door_health": config.DOOR_HEALTH,
            "window_health": config.WINDOW_HEALTH,
            "window_damage_mult": config.WINDOW_DAMAGE_MULT,
            "cover_materials": {name: dict(values) for name, values in config.COVER_MATERIALS.items()},
            "defuse_time": config.DEFUSE_TIME,
            "defuse_kit_mult": config.DEFUSE_KIT_MULT,
            "armor_absorb": config.ARMOR_ABSORB,
        }
        if getattr(match, "_legacy_collapse_observations", False):
            state["rules"]["cover_materials"].pop("support")
        active_names = {site.name for site in match.active_sites}
        state["sites"] = [{**site, "active": site["name"] in active_names}
                          for site in self._static["sites"]]
        hostage = match.hostage
        if hostage is None:
            state["hostage"] = None
        else:
            visible = (not match.honest_info or hostage.carrier == player.pid or
                       self._player_visibility(player, hostage)[0])
            state["hostage"] = {
                "spawn": match.map.sites[0].pos,
                "rescue_zone": match.map.defense_spawns[0],
                "rescue_radius": config.HOSTAGE_RESCUE_RADIUS,
                "interact_radius": config.HOSTAGE_INTERACT_RADIUS,
                "visible": visible,
                "pos": hostage.pos if visible else None,
                "carrier_id": hostage.carrier if visible else None,
                "rescued": hostage.rescued,
            }
            if not getattr(match, "_legacy_object_levels", False):
                state["hostage"]["level"] = hostage.level if visible else None
        my_team = match.teams[player.team_index]
        enemy_team = match.teams[1 - player.team_index]

        # --- Видимые враги -------------------------------------------------
        enemies: List[dict] = state["enemies"]
        enemies.clear()
        enemy_pool = self._enemy_pool[player.pid]
        seen_ids = set()
        now = match.time_total
        for enemy in match.players:
            if enemy.side == player.side or not enemy.alive:
                continue
            visible, proximity = self._player_visibility(player, enemy)
            if not visible:
                continue
            player.last_seen[enemy.pid] = (enemy.x, enemy.y, now)
            info = enemy_pool.get(enemy.pid)
            if info is None:
                info = {}
                enemy_pool[enemy.pid] = info
            info.update({
                "id": enemy.pid,
                "name": enemy.name,
                "pos": (enemy.x, enemy.y),
                "hp": enemy.hp,
                "armor": enemy.armor,
                "has_helmet": enemy.has_helmet,
                "weapon": enemy.weapon_key,
                "weapon_name": enemy.weapon.name if enemy.has_weapon else "Нож",
                "has_weapon": enemy.has_weapon,
                "distance": v_dist(player.pos, enemy.pos),
                "angle": angle_to(player.pos, enemy.pos),
                "proximity": proximity,
            })
            if not self.legacy_observations:
                info["level"] = enemy.level
            enemies.append(info)
            seen_ids.add(enemy.pid)

        vip = match.player_by_id(match.vip_id) if match.mode == "vip" else None
        if vip is None:
            state["vip"] = None
        else:
            visible = (not match.honest_info or player.side == vip.side or vip.pid in seen_ids)
            state["vip"] = {
                "id": vip.pid if visible else None,
                "pos": vip.pos if visible else None,
                "alive": vip.alive if visible else None,
                "is_vip": player.pid == vip.pid,
                "extract_zone": match.map.sites[0].pos,
                "extract_radius": config.VIP_EXTRACT_RADIUS,
            }

        # --- Память и командная разведка -----------------------------------
        known: List[dict] = state["known_enemies"]
        known.clear()
        best: Dict[int, dict] = {}
        for enemy in match.players:
            if enemy.side == player.side or (not match.honest_info and not enemy.alive):
                continue
            entry = player.last_seen.get(enemy.pid)
            if entry:
                best[enemy.pid] = {
                    "id": enemy.pid,
                    "name": enemy.name,
                    "pos": (entry[0], entry[1]),
                    "age": now - entry[2],
                    "source": "seen",
                }
        by_id = match.players_by_id
        for mate in (() if match.honest_info else match.players):
            if mate is player or mate.side != player.side:
                continue
            for enemy_pid, entry in mate.last_seen.items():
                enemy = by_id.get(enemy_pid)
                if enemy is None or not enemy.alive or enemy.side == player.side:
                    continue
                age = now - entry[2]
                if age > 3.0:
                    continue
                current = best.get(enemy_pid)
                if current is None or current["age"] > age:
                    best[enemy_pid] = {
                        "id": enemy_pid,
                        "name": enemy.name,
                        "pos": (entry[0], entry[1]),
                        "age": age,
                        "source": "ally",
                    }
        for pid, entry in best.items():
            if pid in seen_ids:
                entry["source"] = "seen"
                entry["age"] = 0.0
            if match.honest_info:
                uncertainty = 0.0 if pid in seen_ids else _memory_uncertainty(entry["age"])
                seen_at = player.last_seen[pid][2]
                direction = math.pi * _noise(match.seed, player.pid, pid, seen_at, "memory-angle")
                magnitude = uncertainty * (0.25 + 0.75 * abs(
                    _noise(match.seed, player.pid, pid, seen_at, "memory-distance")
                ))
                x, y = entry["pos"]
                entry["pos"] = (
                    clamp(x + math.cos(direction) * magnitude, 0.0, match.map.width),
                    clamp(y + math.sin(direction) * magnitude, 0.0, match.map.height),
                )
                entry["uncertainty"] = uncertainty
            known.append(entry)

        # --- Союзники -------------------------------------------------------
        teammates: List[dict] = state["teammates"]
        teammates.clear()
        mate_pool = self._mate_pool[player.pid]
        for mate in my_team.players:
            if mate is player:
                continue
            info = mate_pool.get(mate.pid)
            if info is None:
                info = {}
                mate_pool[mate.pid] = info
            info.update({
                "id": mate.pid,
                "name": mate.name,
                "pos": (mate.x, mate.y),
                "hp": mate.hp,
                "armor": mate.armor,
                "has_helmet": mate.has_helmet,
                "has_defuse_kit": mate.has_defuse_kit,
                "alive": mate.alive,
                "weapon": mate.weapon_key,
                "has_weapon": mate.has_weapon,
                "has_bomb": mate.has_bomb,
                "kills": mate.kills,
                "deaths": mate.deaths,
            })
            if not self.legacy_observations:
                info["level"] = mate.level
            teammates.append(info)

        # --- Звуки -----------------------------------------------------------
        sounds = None
        for sound in match.sounds:
            age = now - sound["t"]
            if age < 0 or age > config.SOUND_MEMORY:
                continue
            if sound["pid"] == player.pid:
                continue
            if (match.honest_info and sound["kind"] == "bomb_drop"
                    and sound["team"] != player.team):
                continue
            radius = SOUND_RADIUS.get(sound["kind"], 500.0)
            source_pos = (sound["x"], sound["y"])
            distance = v_dist(player.pos, source_pos)
            if match.honest_info:
                radius *= sound["volume"]
                if radius <= 0.0:
                    continue
            if distance > radius:
                continue
            occluded = False
            if match.honest_info:
                occluded = not match.map.los_clear(player.pos, source_pos)
                if occluded:
                    radius *= config.SOUND_OCCLUDED_RADIUS_MULT
                    if distance > radius:
                        continue
            if sounds is None:
                sounds = []
            observation = {
                "pos": source_pos,
                "type": sound["kind"],
                "team": sound["team"],
                "age": age,
            }
            if match.honest_info:
                error = config.SOUND_BEARING_ERROR.get(sound["kind"], 20.0)
                if occluded:
                    error *= config.SOUND_OCCLUDED_ERROR_MULT
                bearing = angle_to(player.pos, source_pos) + math.radians(error) * _noise(
                    match.seed, sound["id"], player.pid, "bearing"
                )
                bearing = math.atan2(math.sin(bearing), math.cos(bearing))
                ratio = distance / radius
                if ratio < config.SOUND_NEAR_BAND:
                    band, low, high = "near", 0.0, config.SOUND_NEAR_BAND
                elif ratio < config.SOUND_MID_BAND:
                    band, low, high = "mid", config.SOUND_NEAR_BAND, config.SOUND_MID_BAND
                else:
                    band, low, high = "far", config.SOUND_MID_BAND, 1.0
                estimate = radius * (
                    (low + high) / 2.0
                    + (high - low) * 0.2 * _noise(match.seed, sound["id"], player.pid, "distance")
                )
                observation.update({
                    "pos": (player.x + math.cos(bearing) * estimate,
                            player.y + math.sin(bearing) * estimate),
                    "bearing": bearing,
                    "distance_band": band,
                    "uncertainty_deg": error,
                    "occluded": occluded,
                })
                if sound["team"] and sound["team"] != player.team:
                    contact_id = -(2 * sound["id"] + 1)
                    initial_uncertainty = radius * (
                        high - low + 2.0 * high * math.sin(math.radians(error) / 2.0)
                    )
                    player.intel_contacts.setdefault(
                        contact_id,
                        (observation["pos"][0], observation["pos"][1], now,
                         "heard", initial_uncertainty),
                    )
            sounds.append(observation)
        if sounds is not None or state["sounds"]:
            state["sounds"] = sounds or []

        # --- Сообщения и события -----------------------------------------------
        if match.chat:
            messages = [
                {"sender": msg["sender"], "text": msg["text"], "age": now - msg["t"]}
                for msg in match.chat
                if msg["team"] == player.team and now - msg["t"] <= 6.0
            ][-5:]
        else:
            messages = []
        if match.honest_info:
            radio = [
                {
                    "kind": "radio", "sender": msg["sender"],
                    "sender_id": msg["sender_id"], "type": msg["type"],
                    "text": msg["type"],
                    "_id": msg["id"],
                    "data": dict(msg["data"]), "priority": msg["priority"],
                    "age": now - msg["t"],
                }
                for msg in match.radio
                if msg["team"] == player.team and msg["deliver_at"] <= now
                and now - msg["deliver_at"] <= config.RADIO_MEMORY
            ]
            messages = sorted(
                messages + radio,
                key=lambda msg: (-msg.get("priority", 0), msg["age"]),
            )[:5]
            for msg in messages:
                if msg.get("kind") == "radio":
                    contact_id = -(2 * msg.pop("_id") + 2)
                    if msg["type"] == "contact" and "pos" in msg["data"]:
                        pos = msg["data"]["pos"]
                        player.intel_contacts.setdefault(
                            contact_id,
                            (pos[0], pos[1], now, "radio", config.RADIO_CONTACT_UNCERTAINTY),
                        )
            while len(player.intel_contacts) > config.MEMORY_MAX_CONTACTS:
                oldest = min(player.intel_contacts, key=lambda key: player.intel_contacts[key][2])
                del player.intel_contacts[oldest]
            for contact_id, (x, y, observed_at, source, initial) in player.intel_contacts.items():
                age = max(0.0, now - observed_at)
                growth = min(config.MEMORY_MAX_UNCERTAINTY,
                             config.MEMORY_UNCERTAINTY_PER_SEC * age)
                direction = math.pi * _noise(match.seed, player.pid, contact_id, "contact-angle")
                offset = growth * abs(_noise(match.seed, player.pid, contact_id, "contact-distance"))
                known.append({
                    "id": contact_id, "name": "неизвестный",
                    "pos": (clamp(x + math.cos(direction) * offset, 0.0, match.map.width),
                            clamp(y + math.sin(direction) * offset, 0.0, match.map.height)),
                    "age": age, "source": source, "uncertainty": initial + growth,
                })
        if messages or state["team_messages"]:
            state["team_messages"] = messages
        state["public_messages"] = [
            {"sender": msg["sender"], "team": msg["team"], "text": msg["text"],
             "age": now - msg["t"]}
            for msg in match.chat
            if match.honest_info and 0.0 <= now - msg["t"] <= 6.0
        ][-5:]
        if match.events:
            events = [
                {"type": ev["type"], "text": ev["text"], "age": now - ev["t"]}
                for ev in match.events
                if now - ev["t"] <= 4.0
                and (not match.honest_info or player.side == config.ATTACK
                     or ev["type"] not in ("bomb_dropped", "bomb_pickup"))
                and (not match.honest_info or "visible_to" not in ev
                     or player.pid in ev["visible_to"])
            ][-6:]
            if match.honest_info:
                for event in events:
                    if ((event["type"] == "planted" and player.side == config.DEFENSE)
                            or (event["type"] == "defused" and player.side == config.ATTACK)):
                        event["text"] = event["text"].split(" (", 1)[0]
        else:
            events = []
        if events or state["events"]:
            state["events"] = events

        # --- Бомба ------------------------------------------------------------
        bomb = match.bomb
        bomb_pos = None
        if bomb.state == "planted":
            bomb_pos = (bomb.x, bomb.y)
        elif bomb.carrier is not None:
            carrier = match.player_by_id(bomb.carrier)
            if carrier is not None:
                bomb_pos = (carrier.x, carrier.y)
        elif bomb.state == "dropped":
            bomb_pos = (bomb.x, bomb.y)
        bomb_info = state["bomb"]
        bomb_state = bomb.state
        carrier_id = bomb.carrier
        planted_by = bomb.planted_by
        defused_by = bomb.defused_by
        defuse_progress = bomb.defuse_progress
        knowledge = None
        if match.honest_info:
            exact = False
            uncertainty = None
            beeping = False
            if bomb.state == "carried":
                exact = carrier_id is not None and (
                    player.side == config.ATTACK or carrier_id in seen_ids
                )
                if not exact:
                    bomb_pos = None
                    carrier_id = None
                    bomb_state = "unknown"
            elif bomb.state in ("dropped", "planted"):
                distance = v_dist(player.pos, bomb.pos)
                exact = (
                    player.blind <= 0.0 and distance <= config.BOMB_SIGHT_RADIUS
                    and match.map.los_clear(player.pos, bomb.pos, match.smokes)
                )
                if bomb.state == "planted":
                    beeping = distance <= config.BOMB_BEEP_RADIUS
                    if not match.map.los_clear(player.pos, bomb.pos):
                        beeping = distance <= config.BOMB_BEEP_RADIUS * config.SOUND_OCCLUDED_RADIUS_MULT
                    if not exact:
                        site = match.map.site_by_name(bomb.site)
                        bomb_pos = site.pos if site else None
                        uncertainty = site.radius if site else None
                elif not exact:
                    bomb_pos = None
                    bomb_state = "unknown"
            if exact:
                uncertainty = 0.0
            if player.side != config.ATTACK and planted_by not in seen_ids:
                planted_by = None
            if player.side != config.DEFENSE and defused_by not in seen_ids:
                defused_by = None
            if player.side != config.DEFENSE and not any(
                enemy.pid in seen_ids and enemy.is_defusing for enemy in match.players
            ):
                defuse_progress = 0.0
            knowledge = {
                "known": exact,
                "estimated_pos": bomb_pos,
                "uncertainty": uncertainty,
                "beeping": beeping,
            }
        bomb_info.update({
            "state": bomb_state,
            "pos": bomb_pos,
            "carrier_id": carrier_id,
            "site": bomb.site,
            "timer": bomb.timer if bomb.state == "planted" else None,
            "defuse_progress": defuse_progress,
            "planted_by": planted_by,
            "defused_by": defused_by,
        })
        if not getattr(match, "_legacy_object_levels", False):
            level = None
            if bomb_pos is not None:
                if bomb.state == "carried" and carrier_id is not None:
                    carrier = match.player_by_id(carrier_id)
                    level = carrier.level if carrier is not None else None
                elif bomb.state in ("planted", "dropped"):
                    level = bomb.level
            bomb_info["level"] = level
        if knowledge is not None:
            bomb_info["knowledge"] = knowledge
        else:
            bomb_info.pop("knowledge", None)

        # --- Своё состояние ----------------------------------------------------
        me_info = state["me"]
        grenades = me_info.get("grenades")
        if grenades is None:
            grenades = {}
            me_info["grenades"] = grenades
        grenades.clear()
        grenades.update(player.grenades)
        me_info.update({
            "id": player.pid,
            "name": player.name,
            "team": player.team,
            "team_index": player.team_index,
            "index": player.index,
            "side": player.side,
            "pos": (player.x, player.y),
            "angle": player.angle,
            "hp": player.hp,
            "armor": player.armor,
            "has_helmet": player.has_helmet,
            "has_defuse_kit": player.has_defuse_kit,
            "money": player.money,
            "alive": player.alive,
            "weapon": player.weapon_key,
            "weapon_name": player.weapon.name if player.has_weapon else "Нож",
            "has_weapon": player.has_weapon,
            "ammo": player.ammo,
            "reserve": player.reserve,
            "mag": player.weapon.mag,
            "reloading": player.reloading,
            "reload_left": player.reload_timer,
            "fire_ready": player.fire_timer <= 0 and not player.reloading and player.ammo > 0,
            "has_bomb": player.has_bomb,
            "kills": player.kills,
            "deaths": player.deaths,
            "blind": player.blind,
            "plant_progress": player.plant_progress,
            "defuse_progress": player.defuse_progress,
            "is_planting": player.is_planting,
            "is_defusing": player.is_defusing,
            "moving": player.moving,
            "crouching": player.crouching,
            "walking": player.walking,
            "scoped": player.scoped,
            "move_speed": player.speed * (0.85 if player.reloading else 1.0),
        })
        if not self.legacy_observations:
            me_info["level"] = player.level
        weapon = player.weapon
        spread = current_spread(weapon, player.moving, player.blind,
                                player.crouching, player.walking, player.scoped)
        me_info["spread_deg"] = spread
        me_info["weapon_range"] = weapon.range
        me_info["out_of_ammo"] = player.ammo <= 0 and player.reserve <= 0
        me_info["knife_range"] = config.KNIFE_RANGE
        me_info["knife_ready"] = player.fire_timer <= 0

        combat_info = state["combat"]
        combat_info.update({
            "spread_deg": spread,
            "base_spread_deg": weapon.spread,
            "move_spread_mult": MOVE_SPREAD_MULT,
            "blind_spread_bonus": BLIND_SPREAD_BONUS,
            "range": weapon.range,
            "damage": weapon.damage,
            "cooldown": weapon.cooldown,
            "target_radius": config.PLAYER_RADIUS,
            "head_radius": config.HEAD_RADIUS,
            "headshot_mult": config.HEADSHOT_MULT,
            "knife": {
                "range": config.KNIFE_RANGE,
                "damage": config.KNIFE_DAMAGE,
                "cooldown": config.KNIFE_COOLDOWN,
                "arc_deg": config.KNIFE_ARC_DEG,
                "armor_pen": config.KNIFE_ARMOR_PEN,
            },
        })

        round_info = state["round"]
        round_info.update({
            "number": match.round_state.number,
            "phase": match.round_state.phase,
            "time_left": match.round_state.time_left,
            "buy_left": match.round_state.buy_left,
            "attackers_alive": sum(1 for p in match.players
                                   if p.side == config.ATTACK and p.alive),
            "defenders_alive": sum(1 for p in match.players
                                   if p.side == config.DEFENSE and p.alive),
            "score_us": my_team.score,
            "score_them": enemy_team.score,
        })
        state["score"]["us"] = my_team.score
        state["score"]["them"] = enemy_team.score
        state["economy"] = {
            "loss_streak": my_team.loss_streak,
            "next_loss_bonus": economy.loss_bonus(my_team.loss_streak + 1),
            "players": [
                {"id": mate.pid, "money": mate.money, "intent": mate.buy_intent}
                for mate in my_team.players
            ],
        }
        state["tick"] = match.tick_count
        state["time"] = match.round_state.duration
        state["time_total"] = now
        state["ground_weapons"] = [
            {"id": item.id, "pos": item.pos, "weapon": item.weapon_key,
             "ammo": item.ammo, "reserve": item.reserve,
             **({"level": item.level} if not getattr(match, "_legacy_interactions", False) else {})}
            for item in match.dropped_weapons
            if not match.honest_info or self._player_visibility(player, item)[0]
        ]
        active_smokes = [s for s in match.smokes if s.until > now]
        if match.honest_info:
            active_keys = {(s.x, s.y, s.radius, s.until) for s in active_smokes}
            player.known_smokes.intersection_update(active_keys)
            for smoke in active_smokes:
                pos = (smoke.x, smoke.y)
                distance = v_dist(player.pos, pos)
                in_view = distance <= smoke.radius or (
                    distance <= player.view_range
                    and abs(angle_diff(angle_to(player.pos, pos), player.angle)) <= player.view_fov / 2.0
                )
                if (player.alive and player.blind <= 0.0 and in_view
                        and match.map.los_clear(
                            player.pos, pos, [other for other in active_smokes if other is not smoke]
                        )):
                    player.known_smokes.add((smoke.x, smoke.y, smoke.radius, smoke.until))
            state["smokes"] = [
                (s.x, s.y, s.radius) for s in active_smokes
                if (s.x, s.y, s.radius, s.until) in player.known_smokes
            ]
        else:
            state["smokes"] = [(s.x, s.y, s.radius) for s in active_smokes]
        state["decoys"] = [
            {"pos": decoy.pos, "time_left": max(0.0, decoy.until - now)}
            for decoy in match.decoys
            if decoy.until > now and (not match.honest_info or self._player_visibility(player, decoy)[0])
        ]
        state["fires"] = [
            {"pos": fire.pos, "radius": fire.radius, "time_left": max(0.0, fire.until - now)}
            for fire in match.fires
            if fire.until > now and (not match.honest_info or self._player_visibility(player, fire)[0])
        ]
        spawns = match.map.spawns_for(player.side)
        if spawns:
            state["spawn"] = spawns[player.index % len(spawns)]
        state["team_size"] = len(my_team.players)
        return state
