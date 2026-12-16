"""Бой: хитскан-стрельба, урон, броня, прострел стен, гранаты, взрыв бомбы."""

from __future__ import annotations

import math
from typing import Optional, Tuple

from . import config, physics
from .entities import Decoy, FireZone, Grenade, Player
from .geometry import (
    angle_diff,
    angle_to,
    clamp,
    segment_circle_t,
    v_dist,
    v_norm,
    vec_from_angle,
)
from .map import Smoke
from .weapons import current_spread, get_weapon


def damage_falloff(distance: float, max_range: float) -> float:
    """Линейное падение урона с дистанцией: 100% -> 70% на пределе."""
    if max_range <= 0:
        return 1.0
    ratio = clamp(distance / max_range, 0.0, 1.0)
    return 1.0 - config.DISTANCE_FALLOFF * ratio


def start_reload(player: Player, force: bool = False) -> None:
    weapon = player.weapon
    if player.reloading and not force:
        return
    if player.reserve <= 0 or player.ammo >= weapon.mag:
        return
    player.reloading = True
    player.reload_timer = weapon.reload


def complete_reload(player: Player) -> None:
    weapon = player.weapon
    need = weapon.mag - player.ammo
    take = min(need, player.reserve)
    player.ammo += take
    player.reserve -= take
    player.reloading = False
    player.reload_timer = 0.0


def apply_damage(
    match,
    victim: Player,
    amount: float,
    attacker: Optional[Player] = None,
    weapon_name: str = "?",
    cause: str = "bullet",
    armor_pen: float = 0.0,
) -> int:
    """Наносит урон с учётом брони и регистрирует смерть. Возвращает урон по HP."""
    if not victim.alive or amount <= 0:
        return 0
    amount = float(amount)

    if victim.armor > 0:
        absorb = amount * config.ARMOR_ABSORB * (1.0 - clamp(armor_pen, 0.0, 1.0))
        blocked = min(victim.armor, absorb)
        victim.armor = int(max(0, victim.armor - blocked))
        amount -= blocked

    hp_before = victim.hp
    victim.hp = int(max(0, round(victim.hp - amount)))
    dealt = hp_before - victim.hp

    if attacker is not None and attacker.side != victim.side:
        attacker.damage_dealt += dealt
        victim.last_attacker = attacker.pid

    if victim.hp <= 0 and victim.alive:
        victim.alive = False
        victim.deaths += 1
        victim.hp = 0
        if victim.has_bomb:
            match.drop_bomb(victim)
        match.drop_weapon(victim)
        victim.strip_gear()
        if attacker is not None and attacker.side != victim.side:
            attacker.kills += 1
            reward = (config.KNIFE_REWARD if cause == "knife"
                      else get_weapon(attacker.weapon_key).kill_reward)
            attacker.give_money(reward)
            match.add_kill(attacker, victim, weapon_name, cause)
        else:
            match.add_kill(None, victim, weapon_name, cause)

    return dealt


def melee_attack(match, player: Player) -> bool:
    """Удар ножом. Не тратит патроны и работает даже во время перезарядки.

    Попадает по ближайшему врагу в радиусе ``KNIFE_RANGE`` внутри дуги
    ``KNIFE_ARC_DEG`` от прицела, если между бойцами нет стены или дыма.
    """
    if not player.alive or player.fire_timer > 0:
        return False
    # Переключение на нож отменяет перезарядку — как смена оружия.
    player.reloading = False
    player.reload_timer = 0.0
    player.fire_timer = config.KNIFE_COOLDOWN

    arc = math.radians(config.KNIFE_ARC_DEG) / 2.0
    best: Optional[Player] = None
    best_distance = config.KNIFE_RANGE
    for other in match.players:
        if (other is player or not other.alive or other.side == player.side or
                (other.level != player.level and not getattr(match, "_legacy_interactions", False))):
            continue
        distance = v_dist(player.pos, other.pos)
        if distance > config.KNIFE_RANGE:
            continue
        if distance > 1e-6:
            direction = angle_to(player.pos, other.pos)
            if abs(angle_diff(direction, player.angle)) > arc:
                continue
        if not match.map.los_clear(player.pos, other.pos, match.smokes):
            continue
        if distance < best_distance:
            best = other
            best_distance = distance

    # Замах слышно даже при промахе — это подсказка противнику.
    match.add_sound(player.x, player.y, "knife", player.team, player.pid)
    if best is None:
        return False
    match.add_impact(best.pos, "blood")
    apply_damage(match, best, config.KNIFE_DAMAGE, player, "Нож", "knife",
                 config.KNIFE_ARMOR_PEN)
    return True


def fire_weapon(match, player: Player) -> None:
    """Один выстрел хитсканом. Вызывается движком по действию ``shoot``."""
    if not player.alive or player.reloading or player.fire_timer > 0:
        return
    weapon = player.weapon
    if player.ammo <= 0:
        if player.reserve > 0:
            start_reload(player)
        else:
            melee_attack(match, player)
        return

    player.fire_timer = weapon.cooldown
    player.ammo -= 1
    player.shots_fired += 1

    spread = current_spread(weapon, player.moving, player.blind,
                            player.crouching, player.walking, player.scoped)
    jitter = math.radians(match.rng.uniform(-spread, spread))
    angle = player.angle + jitter

    start = player.pos
    end = (start[0] + math.cos(angle) * weapon.range,
           start[1] + math.sin(angle) * weapon.range)

    target: Optional[Player] = None
    target_t = 1.0
    for other in match.players:
        if other is player or not other.alive or other.side == player.side:
            continue
        t = segment_circle_t(start, end, other.pos, config.PLAYER_RADIUS)
        if t is not None and t < target_t:
            target = other
            target_t = t

    # Учитываем только препятствия до цели; твёрдая стена останавливает пулю.
    solid_t = 1.0
    penalty = 1.0
    for t, wall in match.map.ray_hits(start, end):
        door = next((item for item in match.map.doors
                     if item.state == "closed" and item.rect == wall.rect), None)
        cover = next((item for item in match.map.covers
                      if not item.broken and item.rect == wall.rect), None)
        if door is not None and t <= target_t:
            door.health -= weapon.damage * damage_falloff(t * weapon.range, weapon.range) * penalty
            if door.health <= 0:
                match.map.set_door_state(door, "broken")
                match.add_sound(*door.pos, "breach", player.team, player.pid)
        if cover is not None and t <= target_t:
            cover.health -= weapon.damage * damage_falloff(t * weapon.range, weapon.range) * penalty
            if cover.health <= 0:
                destroy_cover(match, cover, player)
        if wall.penetrable:
            if t < target_t:
                if cover is not None:
                    penalty *= config.COVER_MATERIALS[cover.material]["damage_mult"]
                else:
                    penalty *= config.WINDOW_DAMAGE_MULT if wall.transparent else weapon.penetration
            continue
        solid_t = t
        if t <= target_t:
            target = None
        break

    if target is not None:
        impact = (start[0] + (end[0] - start[0]) * target_t,
                  start[1] + (end[1] - start[1]) * target_t)
        distance = v_dist(start, impact)
        damage = weapon.damage * damage_falloff(distance, weapon.range) * penalty
        head_t = segment_circle_t(start, end, target.pos, config.HEAD_RADIUS)
        if head_t is not None and head_t <= solid_t and not target.has_helmet:
            damage *= config.HEADSHOT_MULT
        player.shots_hit += 1
        match.add_tracer(start, impact, player.side, True)
        match.add_impact(impact, "blood")
        apply_damage(match, target, damage, player, weapon.name, "bullet", weapon.armor_pen)
    elif solid_t < 1.0:
        impact = (start[0] + (end[0] - start[0]) * solid_t,
                  start[1] + (end[1] - start[1]) * solid_t)
        match.add_tracer(start, impact, player.side, False)
        match.add_impact(impact, "wall")
    else:
        match.add_tracer(start, end, player.side, False)

    match.add_sound(player.x, player.y, "shot", player.team, player.pid)


def throw_grenade(match, player: Player, kind: str,
                  target: Optional[Tuple[float, float]] = None,
                  force: Optional[float] = None, angle: Optional[float] = None,
                  fuse: Optional[float] = None) -> bool:
    """Бросает гранату в точку (или на 300 px вперёд по прицелу)."""
    if not player.alive or kind not in player.grenades:
        return False
    if player.grenades.get(kind, 0) <= 0:
        return False
    if target is None:
        target = (player.x + math.cos(player.angle) * 300,
                  player.y + math.sin(player.angle) * 300)
    if isinstance(target[0], bool) or isinstance(target[1], bool):
        raise ValueError("координаты броска должны быть числами")
    tx, ty = float(target[0]), float(target[1])
    if not math.isfinite(tx) or not math.isfinite(ty):
        raise ValueError("координаты броска должны быть конечными")
    for value, label in ((force, "сила"), (angle, "угол"), (fuse, "таймер")):
        if value is not None and (isinstance(value, bool) or
                                  not math.isfinite(float(value))):
            raise ValueError(f"{label} броска должен быть конечным числом")
    if force is not None:
        force = float(force)
        if not 0 <= force <= 1:
            raise ValueError("сила броска должна быть от 0 до 1")
    if angle is not None:
        angle = float(angle)
    if fuse is not None:
        fuse = float(fuse)
        if not config.GRENADE_MIN_FUSE <= fuse <= config.GRENADE_MAX_FUSE:
            raise ValueError("таймер броска вне допустимого диапазона")
    distance = v_dist(player.pos, (tx, ty))
    if distance > config.GRENADE_RANGE:
        direction = v_norm((tx - player.x, ty - player.y))
        tx = player.x + direction[0] * config.GRENADE_RANGE
        ty = player.y + direction[1] * config.GRENADE_RANGE
    tx = clamp(tx, 4.0, match.map.width - 4.0)
    ty = clamp(ty, 4.0, match.map.height - 4.0)

    direction = (math.cos(angle), math.sin(angle)) if angle is not None else v_norm(
        (tx - player.x, ty - player.y)
    )
    speed = ((force * config.GRENADE_RANGE) if force is not None
             else v_dist(player.pos, (tx, ty))) / config.GRENADE_TRAVEL
    player.grenades[kind] -= 1
    match.grenades.append(Grenade(
        kind=kind, x=player.x, y=player.y, tx=tx, ty=ty,
        travel=fuse if fuse is not None else config.GRENADE_TRAVEL, elapsed=0.0,
        owner_pid=player.pid, owner_name=player.name,
        team=player.team, side=player.side,
        vx=direction[0] * speed, vy=direction[1] * speed,
    ))
    match.grenades_thrown[player.team_index] += 1
    return True


def _explosion_targets(match, x: float, y: float, radius: float):
    """Игроки в радиусе взрыва и видимость от эпицентра."""
    for player in match.players:
        if not player.alive:
            continue
        distance = v_dist((x, y), player.pos)
        if distance > radius:
            continue
        los = match.map.los_clear((x, y), player.pos, match.smokes)
        yield player, distance, los


def destroy_cover(match, cover, owner: Optional[Player]) -> None:
    """Разрушает объект и последовательно обрабатывает цепочку взрывов."""
    match.map.destroy_cover(cover)
    pending = [cover]
    team = owner.team if owner else ""
    while pending:
        item = pending.pop()
        properties = config.COVER_MATERIALS[item.material]
        if item.material == "support":
            match.collapse(item, owner)
        if item.material == "alarm":
            match.add_sound(*item.pos, "alarm", team, -1)
            continue
        if "blast_radius" not in properties:
            match.add_sound(*item.pos, "breach", team, -1)
            continue
        radius = properties["blast_radius"]
        power = properties["blast_damage"]
        match.add_blast(*item.pos, radius, "he")
        match.add_sound(*item.pos, "explosion", team, -1)
        for victim, distance, visible in _explosion_targets(match, *item.pos, radius):
            if owner is not None and victim.side == owner.side:
                continue
            damage = power * (1.0 - distance / radius)
            if not visible:
                damage *= config.HE_WALL_FACTOR
            apply_damage(match, victim, damage, owner, item.material, "explosion")
        for other in match.map.covers:
            if other.broken:
                continue
            distance = v_dist(item.pos, other.pos)
            if distance > radius or not match.map.los_clear(
                    item.pos, other.pos, (), ignored_door=other):
                continue
            other.health -= power * (1.0 - distance / radius)
            if other.health <= 0:
                match.map.destroy_cover(other)
                pending.append(other)


def explode_he(match, x: float, y: float, owner: Optional[Player]) -> None:
    match.add_blast(x, y, config.HE_RADIUS, "he")
    match.add_sound(x, y, "explosion", owner.team if owner else "", -1)
    for player, distance, los in _explosion_targets(match, x, y, config.HE_RADIUS):
        if owner is not None and player.side == owner.side:
            continue  # дружественный огонь выключен
        falloff = (1.0 - distance / config.HE_RADIUS) ** 1.2
        damage = config.HE_DAMAGE * falloff
        if not los:
            damage *= config.HE_WALL_FACTOR
        apply_damage(match, player, damage, owner, "HE-граната", "grenade")


def explode_flash(match, x: float, y: float, owner: Optional[Player]) -> None:
    match.add_blast(x, y, config.FLASH_RADIUS, "flash")
    match.add_sound(x, y, "flash", owner.team if owner else "", -1)
    for player, distance, los in _explosion_targets(match, x, y, config.FLASH_RADIUS):
        if not los:
            continue
        direction = math.atan2(y - player.y, x - player.x)
        facing = abs((direction - player.angle + math.pi) % (2 * math.pi) - math.pi)
        factor = 1.0 if facing < math.pi / 2 else 0.45
        duration = config.FLASH_DURATION * (1.0 - 0.55 * distance / config.FLASH_RADIUS) * factor
        player.blind = max(player.blind, duration)


def explode_smoke(match, x: float, y: float) -> None:
    match.add_blast(x, y, config.SMOKE_RADIUS, "smoke")
    match.smokes.append(Smoke(x=x, y=y, radius=config.SMOKE_RADIUS,
                              until=match.time + config.SMOKE_DURATION))
    match.add_sound(x, y, "smoke", "", -1)


def update_grenades(match, dt: float) -> None:
    remaining = []
    for grenade in match.grenades:
        step = min(dt, max(0.0, grenade.travel - grenade.elapsed))
        bounce_pos = physics.move_grenade(grenade, match.map, step)
        if bounce_pos is not None:
            match.add_sound(*bounce_pos, "grenade_bounce", grenade.team, -1)
        grenade.elapsed += step
        if not grenade.done:
            remaining.append(grenade)
            continue
        owner = match.player_by_id(grenade.owner_pid)
        if grenade.kind == "he":
            explode_he(match, grenade.x, grenade.y, owner)
        elif grenade.kind == "flash":
            explode_flash(match, grenade.x, grenade.y, owner)
        elif grenade.kind == "smoke":
            explode_smoke(match, grenade.x, grenade.y)
        elif grenade.kind == "decoy":
            match.decoys.append(Decoy(
                grenade.x, grenade.y, grenade.team,
                match.time + config.DECOY_DURATION, match.time,
            ))
        elif grenade.kind in ("molotov", "incendiary"):
            match.fires.append(FireZone(
                grenade.x, grenade.y, config.FIRE_RADIUS,
                match.time + config.FIRE_DURATION,
                match.time + config.FIRE_DAMAGE_INTERVAL,
                grenade.owner_pid, grenade.side,
            ))
            match.add_sound(grenade.x, grenade.y, "explosion", grenade.team, -1)
    match.grenades = remaining
    for fire in match.fires:
        while fire.next_damage <= match.time and fire.next_damage <= fire.until:
            owner = match.player_by_id(fire.owner_pid)
            for target in match.players:
                if (target.alive and target.side != fire.side
                        and v_dist(target.pos, fire.pos) <= fire.radius
                        and match.map.los_clear(fire.pos, target.pos, ())):
                    apply_damage(match, target,
                                 config.FIRE_DAMAGE_PER_SECOND * config.FIRE_DAMAGE_INTERVAL,
                                 owner, "Огонь", "fire")
            fire.next_damage += config.FIRE_DAMAGE_INTERVAL
    match.fires = [fire for fire in match.fires if fire.until > match.time]
    for decoy in match.decoys:
        while decoy.next_sound <= match.time and decoy.next_sound < decoy.until:
            kind = "shot" if decoy.sounds_emitted % 2 == 0 else "step"
            match.add_sound(decoy.x, decoy.y, kind, decoy.team, -1)
            decoy.sounds_emitted += 1
            decoy.next_sound += config.DECOY_SOUND_INTERVAL
    match.decoys = [decoy for decoy in match.decoys if decoy.until > match.time]


def explode_bomb(match, x: float, y: float) -> None:
    match.add_blast(x, y, config.BOMB_RADIUS, "bomb")
    match.add_sound(x, y, "explosion", "", -1)
    for player in match.players:
        if not player.alive:
            continue
        distance = v_dist((x, y), player.pos)
        if distance > config.BOMB_RADIUS:
            continue
        falloff = (1.0 - distance / config.BOMB_RADIUS) ** 1.4
        damage = config.BOMB_DAMAGE * falloff
        if not match.map.los_clear((x, y), player.pos, ()):
            damage *= 0.3
        apply_damage(match, player, damage, None, "C4", "bomb")


def spread_preview(player: Player) -> float:
    """Текущий разброс в градусах (для HUD/подсказок)."""
    return current_spread(player.weapon, player.moving, player.blind,
                          player.crouching, player.walking, player.scoped)
