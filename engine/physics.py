"""Физика движения: скольжение вдоль стен, коллизии круга с AABB."""

from __future__ import annotations

import math
from typing import Optional, Sequence, Tuple

from . import config
from .entities import FireZone, Grenade, Player
from .geometry import segment_circle_intersects, v_dist, v_norm
from .map import GameMap


def move_circle(
    game_map: GameMap,
    x: float,
    y: float,
    dx: float,
    dy: float,
    radius: float = config.PLAYER_RADIUS,
    fires: Sequence[FireZone] = (),
    level: Optional[int] = None,
) -> Tuple[float, float]:
    """Двигает круг с раздельным разрешением коллизий по осям.

    Такой подход даёт естественное «скольжение» вдоль стен: если по X
    движение заблокировано, по Y оно всё равно выполняется.
    """
    # Дробим большой шаг, чтобы не проскочить тонкую стену.
    steps = max(1, int(math.ceil(max(abs(dx), abs(dy)) / max(1.0, radius * 0.5))))
    sx = dx / steps
    sy = dy / steps
    for _ in range(steps):
        nx = x + sx
        if (game_map.walkable_circle(nx, y, radius, level) and
                _fire_path_clear(game_map, (x, y), (nx, y), radius, fires)):
            x = nx
        ny = y + sy
        if (game_map.walkable_circle(x, ny, radius, level) and
                _fire_path_clear(game_map, (x, y), (x, ny), radius, fires)):
            y = ny
    return x, y


def _fire_path_clear(game_map: GameMap, start, end, radius: float,
                     fires: Sequence[FireZone]) -> bool:
    for fire in fires:
        blocked_radius = fire.radius + radius
        start_distance = v_dist(start, fire.pos)
        if not game_map.los_clear(fire.pos, end, ()):
            continue
        if start_distance <= blocked_radius:
            if v_dist(end, fire.pos) + 1e-9 < start_distance:
                return False
        elif segment_circle_intersects(start, end, fire.pos, blocked_radius):
            return False
    return True


def separate_teammates(players: Sequence[Player], game_map: GameMap, dt: float,
                        fires: Sequence[FireZone] = ()) -> set[int]:
    """Медленно раздвигает пересекающихся союзников, не проходя сквозь стены."""
    alive = sorted((player for player in players if player.alive), key=lambda player: player.pid)
    budget = {player.pid: max(0.0, config.TEAM_SEPARATION_SPEED * dt) for player in alive}
    moved = set()
    for index, first in enumerate(alive):
        for second in alive[index + 1:]:
            if first.team_index != second.team_index or first.level != second.level:
                continue
            dx, dy = second.x - first.x, second.y - first.y
            distance = math.hypot(dx, dy)
            overlap = 2 * config.PLAYER_RADIUS - distance
            if overlap <= 0:
                continue
            direction = (dx / distance, dy / distance) if distance > 1e-9 else (1.0, 0.0)
            for player, other, sign in ((first, second, -1), (second, first, 1)):
                step = min(overlap / 2, budget[player.pid])
                if step <= 0:
                    continue
                old = player.pos
                x, y = move_circle(game_map, *old, sign * direction[0] * step,
                                   sign * direction[1] * step, config.PLAYER_RADIUS, fires,
                                   player.level)
                if v_dist((x, y), other.pos) > v_dist(old, other.pos) + 1e-9:
                    player.x, player.y = x, y
                    budget[player.pid] -= v_dist(old, player.pos)
                    moved.add(player.pid)
    return moved


def move_grenade(grenade: Grenade, game_map: GameMap, dt: float) -> Optional[Tuple[float, float]]:
    """Двигает гранату и возвращает точку первого отскока, если он был."""
    distance = math.hypot(grenade.vx, grenade.vy) * dt
    steps = max(1, math.ceil(distance / (config.GRENADE_RADIUS * 0.5)))
    step_time = dt / steps
    bounce_pos = None
    for _ in range(steps):
        remaining = max(0.0, config.GRENADE_RANGE - grenade.distance_travelled)
        intended = math.hypot(grenade.vx, grenade.vy) * step_time
        if remaining <= 1e-9 or intended <= 1e-9:
            break
        scale = min(1.0, remaining / intended)
        dx = grenade.vx * step_time * scale
        dy = grenade.vy * step_time * scale
        old = grenade.pos
        if game_map.walkable_circle(grenade.x + dx, grenade.y, config.GRENADE_RADIUS):
            grenade.x += dx
        else:
            grenade.vx *= -config.GRENADE_BOUNCE_MULT
            if bounce_pos is None:
                bounce_pos = grenade.pos
        if game_map.walkable_circle(grenade.x, grenade.y + dy, config.GRENADE_RADIUS):
            grenade.y += dy
        else:
            grenade.vy *= -config.GRENADE_BOUNCE_MULT
            if bounce_pos is None:
                bounce_pos = grenade.pos
        grenade.distance_travelled += math.hypot(grenade.x - old[0], grenade.y - old[1])
    return bounce_pos


def move_player(player, game_map: GameMap, move: Tuple[float, float], dt: float,
                fires: Sequence[FireZone] = ()) -> float:
    """Применяет нормализованное направление движения к игроку.

    Возвращает фактически пройденное расстояние (для шагов).

    Если бот упёрся в угол и не может сдвинуться ни по X, ни по Y,
    движок пробует обойти препятствие под углом к желаемому направлению.
    Это страховка для простых ботов, которые ходят «по прямой»: иначе они
    навсегда застревают в выступах стен и в узких проходах.
    """
    mx, my = move
    if abs(mx) < 1e-6 and abs(my) < 1e-6:
        return 0.0
    direction = v_norm((mx, my))
    speed = player.speed
    if player.reloading:
        speed *= 0.85
    dx = direction[0] * speed * dt
    dy = direction[1] * speed * dt
    old = (player.x, player.y)
    intended = math.hypot(dx, dy)
    player.x, player.y = move_circle(game_map, player.x, player.y, dx, dy,
                                     config.PLAYER_RADIUS, fires, player.level)
    progressed = math.hypot(player.x - old[0], player.y - old[1])

    if intended > 1e-6 and progressed < intended * 0.15:
        base = math.atan2(dy, dx)
        best = (player.x, player.y)
        best_progress = progressed
        # Порядок кандидатов фиксирован — поведение детерминировано.
        for offset in (30, -30, 60, -60, 90, -90, 120, -120, 150, -150):
            angle = base + math.radians(offset)
            nx, ny = move_circle(
                game_map, old[0], old[1],
                math.cos(angle) * intended, math.sin(angle) * intended,
                config.PLAYER_RADIUS, fires, player.level,
            )
            progress = math.hypot(nx - old[0], ny - old[1])
            if progress > best_progress + 1e-6:
                best_progress = progress
                best = (nx, ny)
        player.x, player.y = best

    return math.hypot(player.x - old[0], player.y - old[1])
