"""Top-Down Tactics — точка входа.

Запуск интерфейса:      python main.py
Список ботов:           python main.py --list-bots
Один матч (консоль):    python main.py --match random_bot tactical_bot
Турнир (консоль):       python main.py --tournament
Турнир с составом:      python main.py --tournament --teams random_bot,rusher_bot,sniper_bot
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence

from engine import config
from engine.loader import TeamSpec, discover_bots
from engine.match import Match, MatchResult
from engine.round import REASON_LABELS
from engine.tournament import Tournament


# ---------------------------------------------------------------------------
# Вспомогательное
# ---------------------------------------------------------------------------
def _resolve(specs: Sequence[TeamSpec], name: str) -> Optional[TeamSpec]:
    key = name.strip().lower().replace(" ", "_")
    for spec in specs:
        if spec.name.lower() == key:
            return spec
    return None


def _print_bot_list(specs: Sequence[TeamSpec]) -> None:
    print("Боты в папке bots/:")
    for spec in specs:
        if spec.ok:
            print(f"  {spec.name:<24} OK")
        else:
            print(f"  {spec.name:<24} ОШИБКА: {spec.load_error}")
    ready = [s for s in specs if s.ok]
    print(f"\nГотовы к игре: {len(ready)}")
    if len(ready) < 2:
        print("Нужно минимум две команды. Добавьте .py-файлы в bots/.")


def _match_report(result: MatchResult) -> str:
    lines = [
        "МАТЧ TOP-DOWN TACTICS",
        f"Дата: {time.strftime('%d.%m.%Y %H:%M')}",
        f"Seed: {result.seed}",
        f"Счёт: {result.team_names[0]} {result.score[0]} : {result.score[1]} "
        f"{result.team_names[1]}",
        f"Раундов: {result.rounds}",
    ]
    if result.draw:
        lines.append("Итог: ничья")
    else:
        lines.append(f"Победитель: {result.team_names[result.winner]}")
    lines += ["", "РАУНДЫ", f"{'#':>2} {'Победитель':<22} {'Причина':<24} {'Счёт':>5}"]
    for entry in result.round_history:
        winner = entry["winner"] or "—"
        reason = REASON_LABELS.get(entry["reason"], entry["reason"])
        lines.append(f"{entry['round']:>2} {winner:<22} {reason:<24} "
                     f"{entry['score'][0]}:{entry['score'][1]}")
    return "\n".join(lines) + "\n"


def _save_report(text: str, prefix: str) -> Path:
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.REPORTS_DIR / f"{prefix}_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Консольные режимы
# ---------------------------------------------------------------------------
def run_headless_match(specs: Sequence[TeamSpec], args: argparse.Namespace) -> int:
    team_a = _resolve(specs, args.match[0])
    team_b = _resolve(specs, args.match[1])
    if team_a is None or team_b is None:
        missing = args.match[0] if team_a is None else args.match[1]
        print(f"Команда не найдена или не загрузилась: {missing}", file=sys.stderr)
        _print_bot_list(specs)
        return 2
    if team_a.name == team_b.name:
        print("Нужны две разные команды.", file=sys.stderr)
        return 2

    started = time.perf_counter()
    match = Match(team_a, team_b, team_size=args.size, seed=args.seed)
    result = match.run_to_end()
    elapsed = time.perf_counter() - started
    match.close()

    report = _match_report(result)
    path = _save_report(report, "match")
    print(report)
    print(f"Время расчёта: {elapsed:.1f} с")
    print(f"Отчёт: {path}")
    return 0


def run_headless_tournament(specs: Sequence[TeamSpec], args: argparse.Namespace) -> int:
    if args.teams:
        teams: List[TeamSpec] = []
        for raw in args.teams.split(","):
            raw = raw.strip()
            if not raw:
                continue
            spec = _resolve(specs, raw)
            if spec is None:
                print(f"Команда не найдена или не загрузилась: {raw}", file=sys.stderr)
                _print_bot_list(specs)
                return 2
            if spec not in teams:
                teams.append(spec)
    else:
        teams = [spec for spec in specs if spec.ok]
    if len(teams) < 2:
        print("Для турнира нужно минимум две загруженные команды.", file=sys.stderr)
        _print_bot_list(specs)
        return 2

    print(f"Турнир: {len(teams)} команд, {len(teams) * (len(teams) - 1) // 2} матчей, "
          f"по {args.size} бота в команде.")
    started = time.perf_counter()
    tournament = Tournament(teams, team_size=args.size, seed=args.seed)
    tournament.run_instant()
    elapsed = time.perf_counter() - started
    path = tournament.save_protocol()
    tournament.close()

    print(tournament.protocol_text())
    print(f"Время расчёта: {elapsed:.1f} с")
    print(f"Протокол: {path}")
    return 0


def run_gui() -> int:
    try:
        from ui.app import run_gui as launch
    except ImportError as exc:  # pygame отсутствует
        print("Не удалось запустить интерфейс:", exc, file=sys.stderr)
        print("Установите pygame:  pip install pygame-ce", file=sys.stderr)
        return 2
    launch()
    return 0


# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Top-Down Tactics: матчи и турниры ботов Counter-Strike.",
    )
    parser.add_argument("--list-bots", action="store_true",
                        help="показать найденных ботов и выйти")
    parser.add_argument("--match", nargs=2, metavar=("TEAM_A", "TEAM_B"),
                        help="посчитать один матч в консоли")
    parser.add_argument("--tournament", action="store_true",
                        help="провести круговой турнир в консоли")
    parser.add_argument("--teams", metavar="A,B,C",
                        help="состав турнира через запятую (по умолчанию все боты)")
    parser.add_argument("--size", type=int, default=config.DEFAULT_TEAM_SIZE,
                        choices=(3, 5), help="ботов в команде (3 или 5)")
    parser.add_argument("--seed", type=int, default=None,
                        help="фиксированный seed для воспроизводимости")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    specs = discover_bots()

    if args.list_bots:
        _print_bot_list(specs)
        return 0
    if args.match:
        return run_headless_match(specs, args)
    if args.tournament:
        return run_headless_tournament(specs, args)
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
