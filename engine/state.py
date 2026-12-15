"""Формирование наблюдения (state) для одного бота.

Бот получает только те данные, которые «видит» и «слышит» его персонаж:
враги фильтруются по конусу обзора, дистанции и линии видимости,
а информация о союзниках доступна полностью в рамках командной связи.

Словари состояния переиспользуются между тиками ради скорости; бот должен
только читать их и возвращать новое действие.
"""

from __future__ import annotations

from typing import Dict, List

from . import config
from .geometry import angle_diff, angle_to, v_dist
from .weapons import GRENADES, WEAPONS

SOUND_RADIUS = {
    "shot": config.SHOT_HEAR_RADIUS,
    "step": config.STEP_HEAR_RADIUS,
    "explosion": 1400.0,
    "plant": 800.0,
    "defuse": 800.0,
    "smoke": 550.0,
    "flash": 550.0,
}


class StateBuilder:
    def __init__(self, match):
        self.match = match
        self._static = self._build_static(match)
        self._cache: Dict[int, dict] = {}
        self._enemy_pool: Dict[int, Dict[int, dict]] = {}
        self._mate_pool: Dict[int, Dict[int, dict]] = {}

    def _build_static(self, match) -> dict:
        game_map = match.map
        walls = [
            {"x": w.x, "y": w.y, "w": w.w, "h": w.h, "penetrable": w.penetrable}
            for w in game_map.walls
        ]
        sites = [
            {"name": s.name, "pos": (s.x, s.y), "radius": s.radius}
            for s in game_map.sites
        ]
        shop = {"armor": config.ARMOR_PRICE}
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
        return {
            "walls": walls,
            "sites": sites,
            "nav": game_map.nav_grid(),
            "map": {
                "width": game_map.width,
                "height": game_map.height,
                "tile": game_map.tile_size,
            },
            "shop": shop,
            "weapons": weapon_catalog,
            "view_range": config.VIEW_RANGE,
            "fov": config.VIEW_FOV,
            "team_size": len(match.teams[0].players),
        }

    # ------------------------------------------------------------------
    def _can_see(self, observer, target) -> bool:
        if not observer.alive or observer.blind > 0.0:
            return False
        if v_dist(observer.pos, target.pos) > config.VIEW_RANGE:
            return False
        direction = angle_to(observer.pos, target.pos)
        if abs(angle_diff(direction, observer.angle)) > config.VIEW_FOV / 2.0:
            return False
        return self.match.map.los_clear(observer.pos, target.pos, self.match.smokes)

    # ------------------------------------------------------------------
    def _new_state(self, player) -> dict:
        state = dict(self._static)
        state.update({
            "tick": 0,
            "time": 0.0,
            "time_total": 0.0,
            "round": {},
            "score": {"us": 0, "them": 0},
            "me": {},
            "teammates": [],
            "enemies": [],
            "known_enemies": [],
            "sounds": [],
            "smokes": [],
            "bomb": {},
            "team_messages": [],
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
            if not self._can_see(player, enemy):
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
                "weapon": enemy.weapon_key,
                "weapon_name": enemy.weapon.name,
                "distance": v_dist(player.pos, enemy.pos),
                "angle": angle_to(player.pos, enemy.pos),
            })
            enemies.append(info)
            seen_ids.add(enemy.pid)

        # --- Память и командная разведка -----------------------------------
        known: List[dict] = state["known_enemies"]
        known.clear()
        best: Dict[int, dict] = {}
        for enemy in match.players:
            if enemy.side == player.side or not enemy.alive:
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
        for mate in match.players:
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
                "alive": mate.alive,
                "weapon": mate.weapon_key,
                "has_bomb": mate.has_bomb,
                "kills": mate.kills,
                "deaths": mate.deaths,
            })
            teammates.append(info)

        # --- Звуки -----------------------------------------------------------
        sounds = None
        for sound in match.sounds:
            age = now - sound["t"]
            if age < 0 or age > config.SOUND_MEMORY:
                continue
            if sound["pid"] == player.pid:
                continue
            radius = SOUND_RADIUS.get(sound["kind"], 500.0)
            if v_dist(player.pos, (sound["x"], sound["y"])) > radius:
                continue
            if sounds is None:
                sounds = []
            sounds.append({
                "pos": (sound["x"], sound["y"]),
                "type": sound["kind"],
                "team": sound["team"],
                "age": age,
            })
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
        if messages or state["team_messages"]:
            state["team_messages"] = messages
        if match.events:
            events = [
                {"type": ev["type"], "text": ev["text"], "age": now - ev["t"]}
                for ev in match.events
                if now - ev["t"] <= 4.0
            ][-6:]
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
        bomb_info.update({
            "state": bomb.state,
            "pos": bomb_pos,
            "carrier_id": bomb.carrier,
            "site": bomb.site,
            "timer": bomb.timer if bomb.state == "planted" else None,
            "defuse_progress": bomb.defuse_progress,
            "planted_by": bomb.planted_by,
            "defused_by": bomb.defused_by,
        })

        # --- Своё состояние ----------------------------------------------------
        me_info = state["me"]
        grenades = me_info.get("grenades")
        if grenades is None:
            grenades = {}
            me_info["grenades"] = grenades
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
            "money": player.money,
            "alive": player.alive,
            "weapon": player.weapon_key,
            "weapon_name": player.weapon.name,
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
        state["tick"] = match.tick_count
        state["time"] = match.round_state.duration
        state["time_total"] = now
        if match.smokes:
            state["smokes"] = [(s.x, s.y, s.radius) for s in match.smokes if s.until > now]
        elif state["smokes"]:
            state["smokes"] = []
        spawns = match.map.spawns_for(player.side)
        if spawns:
            state["spawn"] = spawns[player.index % len(spawns)]
        state["team_size"] = len(my_team.players)
        return state
