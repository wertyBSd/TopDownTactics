"""Круговой турнир (round-robin): расписание, матчи, таблица, протокол.

Турнир — это надстройка над ``Match``. Он не рисует и не зависит от pygame:
его можно прогонять мгновенно в консоли или по шагам из интерфейса.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from . import config
from .loader import TeamSpec, instantiate_team
from .match import Match, MatchResult
from .sandbox import BotTimeout, get_log
from .scenarios import Scenario
from .trace import TraceWriter


class _MapVetoFailure(Exception):
    def __init__(self, team: str, reason: str) -> None:
        self.team = team
        self.reason = reason
        super().__init__(reason)


# ---------------------------------------------------------------------------
# Расписание
# ---------------------------------------------------------------------------
@dataclass
class Fixture:
    """Одна пара команд в расписании."""

    index: int
    round_index: int
    team_a: TeamSpec
    team_b: TeamSpec
    result: Optional[MatchResult] = None
    map_name: Optional[str] = None
    map_sha256: Optional[str] = None
    veto_history: List[dict] = field(default_factory=list)

    @property
    def played(self) -> bool:
        return self.result is not None

    def label(self) -> str:
        if self.result is None:
            label = f"{self.team_a.name} — {self.team_b.name}"
        else:
            label = (f"{self.team_a.name} {self.result.score[0]}:{self.result.score[1]} "
                     f"{self.team_b.name}")
        return f"{label} [{self.map_name}]" if self.map_name is not None else label


def make_round_robin(teams: Sequence[TeamSpec]) -> List[Fixture]:
    """Строит расписание «каждый с каждым» один раз (метод круга).

    Если команд нечётное количество, в каждом круге одна команда отдыхает.
    Пары внутри одного круга можно играть параллельно, но турнир проводит
    их последовательно — так проще показывать и сохранять протокол.
    """
    team_list = list(teams)
    if len(team_list) < 2:
        return []

    # Для нечётного числа добавляем фиктивную команду (bye).
    roster: List[Optional[TeamSpec]] = list(team_list)
    if len(roster) % 2 == 1:
        roster.append(None)

    n = len(roster)
    fixtures: List[Fixture] = []
    index = 0
    for round_index in range(n - 1):
        for slot in range(n // 2):
            first = roster[slot]
            second = roster[n - 1 - slot]
            if first is None or second is None:
                continue
            # Меняем порядок пар в разных кругах, чтобы «первая» команда
            # не всегда была одной и той же.
            if (round_index + slot) % 2 == 1:
                first, second = second, first
            fixtures.append(Fixture(index=index, round_index=round_index + 1,
                                    team_a=first, team_b=second))
            index += 1
        # Поворот всех, кроме первого элемента.
        roster = [roster[0]] + [roster[-1]] + roster[1:-1]
    return fixtures


# ---------------------------------------------------------------------------
# Таблица
# ---------------------------------------------------------------------------
@dataclass
class Standing:
    name: str
    played: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    rounds_won: int = 0
    rounds_lost: int = 0
    points: int = 0

    @property
    def round_diff(self) -> int:
        return self.rounds_won - self.rounds_lost

    def as_row(self) -> str:
        return (f"{self.name:<22} {self.played:>2} {self.wins:>2} {self.draws:>2} "
                f"{self.losses:>2} {self.rounds_won:>3}:{self.rounds_lost:<3} "
                f"{self.round_diff:>+4} {self.points:>3}")

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "played": self.played,
            "wins": self.wins,
            "draws": self.draws,
            "losses": self.losses,
            "rounds_won": self.rounds_won,
            "rounds_lost": self.rounds_lost,
            "round_diff": self.round_diff,
            "points": self.points,
        }


# ---------------------------------------------------------------------------
# Турнир
# ---------------------------------------------------------------------------
class Tournament:
    """Последовательный round-robin: по одному матчу за раз.

    Режимы скорости задаются снаружи: интерфейс вызывает ``update(dt, speed)``,
    где ``speed`` — 1, 2, 5 или строка ``"instant"``. В мгновенном режиме
    турнир сам доигрывает матч (и переходит к следующему) за отведённое
    реальное время, чтобы окно не «замирало».
    """

    def __init__(
        self,
        teams: Sequence[TeamSpec],
        team_size: int = config.DEFAULT_TEAM_SIZE,
        seed: Optional[int] = None,
        honest_info: bool = True,
        mode: str = "bomb",
        site_policy: str = "all",
        team_separation: bool = False,
        map_pool: Optional[Sequence[Scenario]] = None,
        trace_factory: Optional[
            Callable[[TeamSpec, TeamSpec, int], Optional[TraceWriter]]
        ] = None,
    ):
        if len(teams) < 2:
            raise ValueError("для турнира нужно минимум две команды")
        if mode not in config.MATCH_MODES:
            raise ValueError(f"Неизвестный режим: {mode}")
        if site_policy not in ("all", "random"):
            raise ValueError(f"Неизвестный выбор точек: {site_policy}")
        if site_policy == "random" and mode != "bomb":
            raise ValueError("Случайная точка доступна только в режиме бомбы")
        if map_pool is not None:
            if not map_pool or len({scenario.name for scenario in map_pool}) != len(map_pool):
                raise ValueError("Набор карт должен содержать уникальные карты")
            for scenario in map_pool:
                game_map = scenario.create_map(team_size)
                if scenario.planted_bomb is not None and (mode != "bomb" or site_policy != "all"):
                    raise ValueError("Заложенная бомба требует режим bomb и все активные точки")
                if (mode in ("hostage", "vip") and
                        not game_map.walkable_circle(*game_map.sites[0].pos, config.PLAYER_RADIUS)):
                    raise ValueError(f"{scenario.name}: точка заложника или VIP недоступна")
        self.teams: List[TeamSpec] = list(teams)
        self.team_size = int(team_size)
        self.honest_info = bool(honest_info)
        self.mode = mode
        self.site_policy = site_policy
        self.team_separation = bool(team_separation)
        self.map_pool = list(map_pool) if map_pool is not None else None
        self.trace_factory = trace_factory
        self.seed = int(seed if seed is not None else int(time.time()) % 1_000_000)
        self.fixtures: List[Fixture] = make_round_robin(self.teams)
        self.index = 0
        self.match: Optional[Match] = None
        self.current: Optional[Fixture] = None
        self.match_finished = False
        self.intermission = 0.0
        self.finished = False
        self.standings: dict[str, Standing] = {
            team.name: Standing(team.name) for team in self.teams
        }
        self.protocol_path: Optional[Path] = None
        self._accumulator = 0.0
        self._rounds_done = 0
        self.started_at = time.time()

    # ------------------------------------------------------------------
    # Матчи
    # ------------------------------------------------------------------
    @property
    def total_matches(self) -> int:
        return len(self.fixtures)

    @property
    def played_matches(self) -> int:
        return sum(1 for fixture in self.fixtures if fixture.played)

    def _start_next(self) -> None:
        if self.index >= len(self.fixtures):
            self._finish_tournament()
            return
        fixture = self.fixtures[self.index]
        self.current = fixture
        match_seed = self.seed + self.index * 7919
        map_args = {}
        if self.map_pool is not None:
            try:
                scenario = self._veto_map(fixture, match_seed)
            except _MapVetoFailure as exc:
                get_log().write(exc.team, "map_veto", exc.reason)
                winner = 1 if exc.team == fixture.team_a.name else 0
                fixture.result = MatchResult(
                    team_names=(fixture.team_a.name, fixture.team_b.name), score=(0, 0),
                    winner=winner, draw=False, rounds=0, seed=match_seed,
                    forfeits={exc.team: [exc.reason]}, mode=self.mode,
                    site_policy=self.site_policy, team_separation=self.team_separation,
                )
                self._apply_result(fixture)
                self.match_finished = True
                self.intermission = 1.2
                self._rounds_done += 1
                return
            fixture.map_name, fixture.map_sha256 = scenario.name, scenario.digest
            map_args["game_map"] = scenario.create_map(self.team_size)
            if scenario.team_sizes is not None:
                map_args["team_sizes"] = scenario.team_sizes
            if scenario.planted_bomb is not None:
                map_args["planted_bomb"] = scenario.planted_bomb
            if scenario.loadouts is not None:
                map_args["loadouts"] = scenario.loadouts
        trace = (self.trace_factory(fixture.team_a, fixture.team_b, match_seed)
                 if self.trace_factory is not None else None)
        try:
            self.match = Match(
                fixture.team_a,
                fixture.team_b,
                team_size=self.team_size,
                seed=match_seed,
                honest_info=self.honest_info,
                mode=self.mode,
                site_policy=self.site_policy,
                team_separation=self.team_separation,
                trace=trace,
                **map_args,
            )
        except Exception:
            if trace is not None:
                trace.close()
            raise
        self.match_finished = False
        self.intermission = 0.0

    def _veto_map(self, fixture: Fixture, seed: int) -> Scenario:
        if self.map_pool is None:
            raise RuntimeError("Набор карт турнира не задан")
        available = list(self.map_pool)
        rng = random.Random(seed)
        bundles = {}
        specs = (fixture.team_a, fixture.team_b)
        missing = object()
        try:
            turn = 0
            while len(available) > 1:
                index = turn % 2
                spec = specs[index]
                method = getattr(spec.bot_class, "map_veto", missing)
                if method is missing:
                    chosen = rng.choice(available).name
                    source = "seeded"
                else:
                    if not callable(method):
                        raise _MapVetoFailure(spec.name, "map_veto должен быть методом")
                    if index not in bundles:
                        bundle = instantiate_team(spec, self.team_size, seed + index * 101,
                                                  captain_only=True)
                        bundles[index] = bundle
                        if bundle.errors:
                            raise _MapVetoFailure(spec.name, "; ".join(bundle.errors))
                    runner = bundles[index].runners[0]
                    if runner.total_errors or runner.timeouts or runner.timed_out:
                        raise _MapVetoFailure(spec.name, runner.last_error.splitlines()[0]
                                              if runner.last_error else "таймаут")
                    context = {
                        "team": spec.name, "opponent": specs[1 - index].name,
                        "seed": seed, "mode": self.mode, "site_policy": self.site_policy,
                        "side": config.ATTACK if index == 0 else config.DEFENSE,
                        "team_size": self.team_size,
                        "available": [{"name": item.name, "sha256": item.digest}
                                      for item in available],
                        "bans": [dict(item) for item in fixture.veto_history],
                    }
                    try:
                        chosen = runner.call("map_veto", context, timeout=config.BOT_SETUP_TIMEOUT)
                    except BotTimeout:
                        if not runner.timed_out:
                            raise
                        raise _MapVetoFailure(spec.name, runner.last_error or "таймаут map_veto()")
                    if runner.total_errors or runner.timeouts or runner.timed_out:
                        raise _MapVetoFailure(spec.name, runner.last_error.splitlines()[0]
                                              if runner.last_error else "таймаут")
                    if not isinstance(chosen, str) or not any(item.name == chosen for item in available):
                        raise _MapVetoFailure(spec.name, f"map_veto(): недопустимая карта {chosen!r}")
                    source = "bot"
                fixture.veto_history.append({"team": spec.name, "map": chosen, "source": source})
                available = [item for item in available if item.name != chosen]
                turn += 1
            return available[0]
        except BotTimeout:
            for index, bundle in bundles.items():
                for runner in bundle.runners:
                    if runner.timed_out:
                        raise _MapVetoFailure(specs[index].name,
                                              runner.last_error or "таймаут map_veto()")
            raise
        finally:
            for bundle in bundles.values():
                for runner in bundle.runners:
                    runner.close()

    def _record_finish(self) -> None:
        if self.match is None or self.current is None or self.current.played:
            return
        self.match.write_trace_result()
        result = self.match.result()
        self.current.result = result
        self._apply_result(self.current)
        self.match_finished = True
        self.intermission = 1.2
        self._rounds_done += 1

    def _apply_result(self, fixture: Fixture) -> None:
        result = fixture.result
        if result is None:
            return
        score_a, score_b = result.score
        row_a = self.standings[fixture.team_a.name]
        row_b = self.standings[fixture.team_b.name]
        for row, own, other, is_a in (
            (row_a, score_a, score_b, True),
            (row_b, score_b, score_a, False),
        ):
            row.played += 1
            row.rounds_won += own
            row.rounds_lost += other
            if row.name in result.forfeits:
                row.losses += 1
            elif result.winner == (0 if is_a else 1):
                row.wins += 1
                row.points += 3
            elif result.draw:
                row.draws += 1
                row.points += 1
            else:
                row.losses += 1

    def _finish_tournament(self) -> None:
        if self.finished:
            return
        if self.match is not None and not self.match_finished and self.match.finished:
            self._record_finish()
        self.finished = True
        self.match_finished = False
        self.match = None
        self.current = None
        self._save_protocol()

    def _end_intermission(self) -> None:
        if self.match is not None:
            self.match.close()
        self.match = None
        self.current = None
        self.match_finished = False
        self.intermission = 0.0
        self.index += 1
        if self.index >= len(self.fixtures):
            self._finish_tournament()
        else:
            self._start_next()

    # ------------------------------------------------------------------
    # Продвижение
    # ------------------------------------------------------------------
    def step(self) -> None:
        """Один тик текущего матча (или смена матча)."""
        if self.finished:
            return
        if self.match_finished:
            return
        if self.match is None:
            self._start_next()
            return
        self.match.tick()
        if self.match.finished:
            self._record_finish()

    def update(self, real_dt: float, speed=1) -> None:
        """Продвигает турнир. ``speed``: 1/2/5 или "instant"."""
        if self.finished:
            return

        if speed == "instant" or speed == 0:
            self._instant_step()
            return

        if self.match_finished:
            self.intermission -= real_dt
            if self.intermission <= 0:
                self._end_intermission()
            return

        if self.match is None:
            self._start_next()
            return

        factor = float(speed)
        self._accumulator += max(0.0, real_dt) * factor
        ticks = int(self._accumulator / config.TICK_DT)
        if ticks <= 0:
            return
        ticks = min(ticks, config.MAX_TICKS_PER_FRAME)
        self._accumulator -= ticks * config.TICK_DT
        for _ in range(ticks):
            if self.match_finished or self.finished:
                break
            self.step()

    def _instant_step(self, budget: float = 0.045) -> None:
        """Считает турнир без пауз, но не дольше ``budget`` секунд."""
        deadline = time.perf_counter() + budget
        while not self.finished and time.perf_counter() < deadline:
            if self.match_finished:
                # В мгновенном режиме пауза между матчами не нужна.
                self.intermission = 0.0
                self._end_intermission()
                continue
            if self.match is None:
                self._start_next()
                continue
            self.match.tick()
            if self.match.finished:
                self._record_finish()

    def run_instant(self) -> None:
        """Прогоняет весь турнир до конца (для консоли/тестов)."""
        guard = 0
        while not self.finished and guard < 100000:
            self._instant_step(budget=2.0)
            guard += 1

    # ------------------------------------------------------------------
    # Итоги
    # ------------------------------------------------------------------
    def sorted_standings(self) -> List[Standing]:
        return sorted(
            self.standings.values(),
            key=lambda row: (-row.points, -row.round_diff, -row.rounds_won,
                             row.name.lower()),
        )

    def winner(self) -> Optional[Standing]:
        rows = self.sorted_standings()
        return rows[0] if rows else None

    def protocol_text(self) -> str:
        stamp = time.strftime("%d.%m.%Y %H:%M", time.localtime(self.started_at))
        lines = [
            "ТУРНИР TOP-DOWN TACTICS",
            f"Дата: {stamp}",
            f"Формат: round-robin (каждый с каждым), BO1, до {config.WINS_TO_WIN} побед, "
            f"максимум {config.MATCH_MAX_ROUNDS} раундов",
            f"Состав команд: {self.team_size} бота",
            f"Расталкивание союзников: {'включено' if self.team_separation else 'выключено'}",
            "",
            "РЕЗУЛЬТАТЫ МАТЧЕЙ",
        ]
        for fixture in self.fixtures:
            result = fixture.result
            if result is None:
                lines.append(f"[{fixture.index + 1:>2}] {fixture.label()} — не сыгран")
                continue
            if result.draw:
                outcome = "ничья"
            elif result.winner is None:
                outcome = "двойное техническое поражение"
            else:
                outcome = f"победа {result.team_names[result.winner]}"
                if result.forfeits:
                    outcome += " (техническое поражение соперника)"
            lines.append(
                f"[{fixture.index + 1:>2}] {fixture.team_a.name} "
                f"{result.score[0]}:{result.score[1]} {fixture.team_b.name} "
                f"— {outcome} ({result.rounds} раундов, seed {result.seed})"
            )
            for veto in fixture.veto_history:
                source = "бот" if veto["source"] == "bot" else "seed"
                lines.append(f"     {veto['team']} исключает {veto['map']} ({source})")
            if fixture.map_name is not None:
                lines.append(f"     Карта: {fixture.map_name} (SHA-256 {fixture.map_sha256})")
            for name, reasons in result.forfeits.items():
                lines.append(f"     Техническое поражение {name}: {'; '.join(reasons)}")
        lines += [
            "",
            "ИТОГОВАЯ ТАБЛИЦА",
            f"{'Команда':<22} {'И':>2} {'В':>2} {'Н':>2} {'П':>2} "
            f"{'Раунды':>7} {'+/-':>4} {'Очки':>4}",
        ]
        for position, row in enumerate(self.sorted_standings(), start=1):
            lines.append(f"{position:>2}. {row.as_row()}")
        lines += [
            "",
            "Правила начисления: победа — 3 очка, ничья — 1, поражение — 0.",
            "Тай-брейк: очки, разница раундов, выигранные раунды, название команды.",
        ]
        champion = self.winner()
        if champion is not None and self.finished:
            lines += ["", f"ПОБЕДИТЕЛЬ ТУРНИРА: {champion.name}"]
        return "\n".join(lines) + "\n"

    def save_protocol(self, path: Optional[Path] = None) -> Path:
        if path is None:
            stamp = time.strftime("%Y%m%d_%H%M%S",
                                  time.localtime(self.started_at))
            path = config.REPORTS_DIR / f"tournament_{stamp}.txt"
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.protocol_text(), encoding="utf-8")
        self.protocol_path = path
        return path

    def _save_protocol(self) -> None:
        try:
            self.save_protocol()
        except OSError:
            pass

    # ------------------------------------------------------------------
    def close(self) -> None:
        if self.match is not None:
            self.match.close()
            self.match = None
