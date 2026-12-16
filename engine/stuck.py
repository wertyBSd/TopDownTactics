"""Диагностика длительных попыток движения без прогресса."""

from __future__ import annotations

from dataclasses import dataclass


MIN_DURATION = 0.6


@dataclass
class StuckEpisode:
    player: str
    team: str
    round: int
    start_time: float
    pos: tuple[float, float]
    duration: float = 0.0


class StuckTracker:
    def __init__(self) -> None:
        self.active: dict[int, StuckEpisode] = {}
        self.completed: list[StuckEpisode] = []

    def observe(self, player, round_number: int, now: float, dt: float,
                attempted: bool, moved: float, start: tuple[float, float]) -> None:
        if attempted and moved < 0.05:
            episode = self.active.get(player.pid)
            if episode is None:
                episode = StuckEpisode(player.name, player.team, round_number, now - dt, start)
                self.active[player.pid] = episode
            episode.duration += dt
        else:
            self.finish(player.pid)

    def finish(self, pid: int) -> None:
        episode = self.active.pop(pid, None)
        if episode is not None and episode.duration + 1e-9 >= MIN_DURATION:
            self.completed.append(episode)

    def finish_all(self) -> None:
        for pid in list(self.active):
            self.finish(pid)

    def report(self, seed: int) -> str:
        episodes = self.completed + [
            episode for episode in self.active.values()
            if episode.duration + 1e-9 >= MIN_DURATION
        ]
        lines = [
            "# Застревания",
            "",
            f"Seed: {seed}",
            "Эпизод: команда движения без заметного перемещения (менее 0,05 px за тик) "
            "не менее 0,6 секунды. Причина не определяется.",
            "",
            f"Эпизодов: {len(episodes)}",
        ]
        if episodes:
            lines += ["", "| Раунд | Время, с | Команда | Игрок | X | Y | Длительность, с |",
                      "|---:|---:|---|---|---:|---:|---:|"]
            for episode in sorted(episodes, key=lambda item: (item.start_time, item.player)):
                team = episode.team.replace("|", "\\|").replace("\n", " ")
                player = episode.player.replace("|", "\\|").replace("\n", " ")
                lines.append(f"| {episode.round} | {episode.start_time:.2f} | {team} | {player} | "
                             f"{episode.pos[0]:.1f} | {episode.pos[1]:.1f} | {episode.duration:.2f} |")
        return "\n".join(lines) + "\n"
