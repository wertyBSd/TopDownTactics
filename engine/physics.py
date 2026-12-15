"""Физика движения: скольжение вдоль стен, коллизии круга с AABB."""

from __future__ import annotations

import math
from typing import Tuple

from . import config
from .geometry import v_norm
from .map import GameMap


def move_circle(
    game_map: GameMap,
    x: float,
    y: float,
    dx: float,
    dy: float,
    radius: float = config.PLAYER_RADIUS,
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
        if game_map.walkable_circle(nx, y, radius):
            x = nx
        ny = y + sy
        if game_map.walkable_circle(x, ny, radius):
            y = ny
    return x, y


def move_player(player, game_map: GameMap, move: Tuple[float, float], dt: float) -> float:
    """Применяет нормализованное направление движения к игроку.

    Возвращает фактически пройденное расстояние (для шагов).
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
    player.x, player.y = move_circle(game_map, player.x, player.y, dx, dy, config.PLAYER_RADIUS)
    return math.hypot(player.x - old[0], player.y - old[1])
