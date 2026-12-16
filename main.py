"""Top-Down Tactics — точка входа.

Запуск интерфейса:      python main.py
Список ботов:           python main.py --list-bots
Один матч (консоль):    python main.py --match random_bot tactical_bot
Турнир (консоль):       python main.py --tournament
Турнир с составом:      python main.py --tournament --teams random_bot,rusher_bot,sniper_bot
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from typing import List, Optional, Sequence

from engine import config
from engine.benchmark import run_benchmark, run_ladder
from engine.feedback import save_feedback_report
from engine.loss_analysis import save_loss_analysis
from engine.loader import TeamSpec, discover_bots
from engine.match import Match, MatchResult
from engine.replay import verify_replay
from engine.round import REASON_LABELS
from engine.scenarios import Scenario, benchmark_scenarios, load_scenarios
from engine.tournament import Tournament
from engine.trace import TraceWriter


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
        f"Режим: {result.mode}",
        f"Точки: {result.site_policy}",
        f"Расталкивание союзников: {'включено' if result.team_separation else 'выключено'}",
        f"Счёт: {result.team_names[0]} {result.score[0]} : {result.score[1]} "
        f"{result.team_names[1]}",
        f"Раундов: {result.rounds}",
    ]
    if result.draw:
        lines.append("Итог: ничья")
    elif result.winner is None:
        lines.append("Итог: двойное техническое поражение")
    else:
        lines.append(f"Победитель: {result.team_names[result.winner]}")
    for team, reasons in result.forfeits.items():
        lines.append(f"Техническое поражение {team}: {'; '.join(reasons)}")
    lines += ["", "РАУНДЫ", f"{'#':>2} {'Победитель':<22} {'Причина':<24} {'Счёт':>5}"]
    for entry in result.round_history:
        winner = entry["winner"] or "—"
        reason = REASON_LABELS.get(entry["reason"], entry["reason"])
        lines.append(f"{entry['round']:>2} {winner:<22} {reason:<24} "
                     f"{entry['score'][0]}:{entry['score'][1]}")
    if result.site_policy == "random":
        lines += ["", "АКТИВНЫЕ ТОЧКИ"]
        lines.extend(f"{entry['round']}: {', '.join(entry.get('active_sites', []))}"
                     for entry in result.round_history)
    return "\n".join(lines) + "\n"


def _save_report(text: str, prefix: str) -> Path:
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.REPORTS_DIR / f"{prefix}_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    path.write_text(text, encoding="utf-8")
    return path


def _save_benchmark(result: dict) -> Path:
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    suffix = 0
    while True:
        path = config.REPORTS_DIR / f"bench_{stamp}_{suffix}.json"
        try:
            with path.open("x", encoding="utf-8") as file:
                json.dump(result, file, ensure_ascii=False, indent=2)
            return path
        except FileExistsError:
            suffix += 1


# ---------------------------------------------------------------------------
# Консольные режимы
# ---------------------------------------------------------------------------
def run_headless_match(specs: Sequence[TeamSpec], args: argparse.Namespace) -> int:
    team_a = _resolve(specs, args.match[0])
    team_b = _resolve(specs, args.match[1])
    if team_a is None or team_b is None:
        missing = args.match[0] if team_a is None else args.match[1]
        print(f"Команда не найдена: {missing}", file=sys.stderr)
        _print_bot_list(specs)
        return 2
    if team_a.name == team_b.name:
        print("Нужны две разные команды.", file=sys.stderr)
        return 2

    started = time.perf_counter()
    with ExitStack() as stack:
        trace = None
        if args.trace is not None:
            try:
                stream = stack.enter_context(Path(args.trace).open("x", encoding="utf-8"))
            except OSError as exc:
                print(f"Не удалось создать журнал: {exc}", file=sys.stderr)
                return 2
            trace = TraceWriter(stream)
        match = Match(team_a, team_b, team_size=args.size, seed=args.seed,
                      honest_info=not args.legacy_info, mode=args.mode, site_policy=args.site_policy,
                      track_stuck=args.stuck_report is not None, team_separation=args.team_separation,
                      trace=trace)
        stack.callback(match.close)
        result = match.run_to_end()
        if trace is not None:
            match.write_trace_result()
    elapsed = time.perf_counter() - started

    if args.stuck_report is not None:
        stuck_path = (config.REPORTS_DIR / "stuck_report.md" if args.stuck_report == ""
                      else Path(args.stuck_report))
        if match.stuck_tracker is None:
            raise RuntimeError("Диагностика застреваний не была включена")
        try:
            stuck_path.parent.mkdir(parents=True, exist_ok=True)
            with stuck_path.open("x", encoding="utf-8") as file:
                file.write(match.stuck_tracker.report(match.seed))
        except OSError as exc:
            print(f"Не удалось сохранить отчёт о застреваниях: {exc}", file=sys.stderr)
            return 2
        print(f"Застревания: {stuck_path}")

    report = _match_report(result)
    path = _save_report(report, "match")
    print(report)
    print(f"Время расчёта: {elapsed:.1f} с")
    print(f"Отчёт: {path}")
    if args.trace is not None:
        print(f"Журнал наблюдений: {args.trace}")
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
                print(f"Команда не найдена: {raw}", file=sys.stderr)
                _print_bot_list(specs)
                return 2
            if spec not in teams:
                teams.append(spec)
    else:
        teams = list(specs)
    if len(teams) < 2:
        print("Для турнира нужно минимум две команды.", file=sys.stderr)
        _print_bot_list(specs)
        return 2

    print(f"Турнир: {len(teams)} команд, {len(teams) * (len(teams) - 1) // 2} матчей, "
          f"по {args.size} бота в команде.")
    started = time.perf_counter()
    tournament = Tournament(teams, team_size=args.size, seed=args.seed,
                            honest_info=not args.legacy_info, mode=args.mode,
                            site_policy=args.site_policy, team_separation=args.team_separation,
                            map_pool=args.map_pool)
    tournament.run_instant()
    elapsed = time.perf_counter() - started
    path = tournament.save_protocol()
    tournament.close()

    print(tournament.protocol_text())
    print(f"Время расчёта: {elapsed:.1f} с")
    print(f"Протокол: {path}")
    return 0


def run_headless_benchmark(specs: Sequence[TeamSpec], args: argparse.Namespace) -> int:
    team_a = _resolve(specs, args.bench[0])
    team_b = _resolve(specs, args.bench[1])
    if team_a is None or team_b is None:
        print("Команда для бенчмарка не найдена.", file=sys.stderr)
        return 2
    if team_a.name == team_b.name or args.bench_seeds < 1:
        print("Нужны разные команды и положительное количество seed.", file=sys.stderr)
        return 2
    seed = args.seed if args.seed is not None else 1
    if args.bench_scenarios or args.bench_suite:
        try:
            scenarios = _benchmark_scenarios(args)
        except (OSError, ValueError) as exc:
            print(f"Ошибка набора сценариев: {exc}", file=sys.stderr)
            return 2
        mode_args = {"mode": args.mode} if args.mode != "bomb" else {}
        if args.site_policy != "all":
            mode_args["site_policy"] = args.site_policy
        if args.team_separation:
            mode_args["team_separation"] = True
        results = [run_benchmark(team_a, team_b, args.size, seed, args.bench_seeds,
                                 honest_info=not args.legacy_info, scenario=scenario, **mode_args)
                   for scenario in scenarios]
        result = {"format_version": 1, "scenarios": results}
        summary = {item["scenario"]: item["summary"] for item in results}
    else:
        mode_args = {"mode": args.mode} if args.mode != "bomb" else {}
        if args.site_policy != "all":
            mode_args["site_policy"] = args.site_policy
        if args.team_separation:
            mode_args["team_separation"] = True
        result = run_benchmark(team_a, team_b, args.size, seed, args.bench_seeds,
                               honest_info=not args.legacy_info, **mode_args)
        summary = result["summary"]
    path = _save_benchmark(result)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Отчёт: {path}")
    return 0


def _benchmark_scenarios(args: argparse.Namespace) -> List[Scenario]:
    scenarios = (benchmark_scenarios() if args.bench_suite else
                 load_scenarios(Path(args.bench_scenarios)))
    _validate_scenarios(scenarios, args.size, args.mode, args.site_policy)
    return scenarios


def _validate_scenarios(scenarios: Sequence[Scenario], size: int, mode: str,
                        site_policy: str) -> None:
    for scenario in scenarios:
        game_map = scenario.create_map(size)
        if scenario.planted_bomb is not None and (mode != "bomb" or site_policy != "all"):
            raise ValueError("Заложенная бомба требует режим bomb и все активные точки")
        if (mode in ("hostage", "vip") and
                not game_map.walkable_circle(*game_map.sites[0].pos, config.PLAYER_RADIUS)):
            raise ValueError(f"{scenario.name}: точка заложника или VIP недоступна")


def run_headless_ladder(specs: Sequence[TeamSpec], args: argparse.Namespace) -> int:
    teams = []
    for name in args.bench_ladder:
        spec = _resolve(specs, name)
        if spec is None:
            print(f"Команда не найдена: {name}", file=sys.stderr)
            return 2
        teams.append(spec)
    if len(teams) < 2 or len({team.name for team in teams}) != len(teams) or args.bench_seeds < 1:
        print("Нужны разные команды и положительное количество seed.", file=sys.stderr)
        return 2
    if args.bench_scenarios or args.bench_suite:
        try:
            scenarios = _benchmark_scenarios(args)
        except (OSError, ValueError) as exc:
            print(f"Ошибка набора сценариев: {exc}", file=sys.stderr)
            return 2
        results = [run_ladder(
            teams, args.size, args.seed if args.seed is not None else 1, args.bench_seeds,
            honest_info=not args.legacy_info, mode=args.mode, site_policy=args.site_policy,
            team_separation=args.team_separation, scenario=scenario,
        ) for scenario in scenarios]
        result = {"format_version": 1, "scenarios": results}
        summary = {item["scenario"]: item["ratings"] for item in results}
    else:
        result = run_ladder(teams, args.size, args.seed if args.seed is not None else 1,
                            args.bench_seeds, honest_info=not args.legacy_info,
                            mode=args.mode, site_policy=args.site_policy,
                            team_separation=args.team_separation)
        summary = result["ratings"]
    path = _save_benchmark(result)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Отчёт: {path}")
    return 0


def run_gui(honest_info: bool = True, mode: str = "bomb", site_policy: str = "all",
            team_separation: bool = False, map_pool: Optional[Sequence[Scenario]] = None) -> int:
    try:
        from ui.app import run_gui as launch
    except ImportError as exc:  # pygame отсутствует
        print("Не удалось запустить интерфейс:", exc, file=sys.stderr)
        print("Установите pygame:  pip install pygame-ce", file=sys.stderr)
        return 2
    if map_pool is not None:
        launch(honest_info=honest_info, mode=mode, site_policy=site_policy,
               team_separation=team_separation, map_pool=map_pool)
    elif team_separation:
        launch(honest_info=honest_info, mode=mode, site_policy=site_policy,
               team_separation=True)
    elif mode == "bomb" and site_policy == "all":
        launch(honest_info=honest_info)
    elif site_policy == "all":
        launch(honest_info=honest_info, mode=mode)
    else:
        launch(honest_info=honest_info, mode=mode, site_policy=site_policy)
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
    parser.add_argument("--stuck-report", nargs="?", const="", metavar="PATH",
                        help="сохранить отчёт о застреваниях (по умолчанию reports/stuck_report.md)")
    parser.add_argument("--trace", metavar="PATH",
                        help="записать наблюдения и ответы ботов в новый JSONL-файл")
    parser.add_argument("--verify-trace", metavar="PATH",
                        help="воспроизвести JSONL-журнал и проверить наблюдения и итог")
    parser.add_argument("--feedback-report", metavar="TRACE",
                        help="собрать локальный JSON-пакет для анализа завершённого матча")
    parser.add_argument("--analyze-losses", metavar="TRACE",
                        help="проанализировать проигранные раунды по журналу матча")
    parser.add_argument("--tournament", action="store_true",
                        help="провести круговой турнир в консоли")
    parser.add_argument("--tournament-maps", metavar="PATH",
                        help="JSON-набор карт для выбора в турнире (также в GUI)")
    parser.add_argument("--bench", nargs=2, metavar=("TEAM_A", "TEAM_B"),
                        help="сравнить команды на нескольких seed с обеих сторон")
    parser.add_argument("--bench-ladder", nargs="+", metavar="TEAM",
                        help="сравнить все пары команд и рассчитать общую лестницу Elo")
    parser.add_argument("--bench-seeds", type=int, default=20, metavar="N",
                        help="количество seed для бенчмарка (по умолчанию 20)")
    scenarios = parser.add_mutually_exclusive_group()
    scenarios.add_argument("--bench-scenarios", metavar="PATH",
                           help="внешний JSON-набор карт для бенчмарка")
    scenarios.add_argument("--bench-suite", action="store_true",
                           help="запустить встроенный набор ситуаций")
    parser.add_argument("--teams", metavar="A,B,C",
                        help="состав турнира через запятую (по умолчанию все боты)")
    parser.add_argument("--size", type=int, default=config.DEFAULT_TEAM_SIZE,
                        choices=(3, 5), help="ботов в команде (3 или 5)")
    parser.add_argument("--seed", type=int, default=None,
                        help="фиксированный seed для воспроизводимости")
    parser.add_argument("--legacy-info", action="store_true",
                        help="использовать прежнюю модель информации")
    parser.add_argument("--mode", choices=config.MATCH_MODES, default="bomb",
                        help="режим игры: бомба, спасение заложника или сопровождение VIP")
    parser.add_argument("--site-policy", choices=("all", "random"), default="all",
                        help="все точки или одна случайная в каждом раунде режима бомбы")
    parser.add_argument("--team-separation", action="store_true",
                        help="включить мягкое расталкивание союзников")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.feedback_report or args.analyze_losses:
        if (args.list_bots or args.match or args.tournament or args.bench or args.bench_ladder or
                args.stuck_report is not None or args.trace is not None or
                args.verify_trace or (args.feedback_report and args.analyze_losses) or
                args.bench_scenarios or args.bench_suite or
                args.tournament_maps or args.teams or args.seed is not None or
                args.legacy_info or args.team_separation or args.mode != "bomb" or
                args.site_policy != "all" or args.size != config.DEFAULT_TEAM_SIZE or
                args.bench_seeds != 20):
            print("Отчёт нельзя совмещать с другими режимами.", file=sys.stderr)
            return 2
        try:
            if args.feedback_report:
                path = save_feedback_report(Path(args.feedback_report))
            else:
                path = save_loss_analysis(Path(args.analyze_losses))
        except (OSError, ValueError) as exc:
            print(f"Ошибка отчёта: {exc}", file=sys.stderr)
            return 2
        print(f"Отчёт: {path}")
        return 0
    if args.verify_trace:
        if (args.list_bots or args.match or args.tournament or args.bench or args.bench_ladder or
                args.stuck_report is not None or args.trace is not None or
                args.bench_scenarios or args.bench_suite or args.tournament_maps or
                args.teams or args.seed is not None or
                args.legacy_info or args.team_separation or args.mode != "bomb" or
                args.site_policy != "all" or args.size != config.DEFAULT_TEAM_SIZE or
                args.bench_seeds != 20):
            print("--verify-trace нельзя совмещать с другими режимами.", file=sys.stderr)
            return 2
        try:
            result = verify_replay(Path(args.verify_trace))
        except (OSError, ValueError) as exc:
            print(f"Ошибка воспроизведения: {exc}", file=sys.stderr)
            return 2
        print(f"Воспроизведение совпало: {result['teams'][0]} "
              f"{result['score'][0]}:{result['score'][1]} {result['teams'][1]}")
        return 0
    if args.bench_ladder and (args.list_bots or args.match or args.tournament or args.bench):
        print("--bench-ladder нельзя совмещать с другими режимами.", file=sys.stderr)
        return 2
    if args.bench and (args.list_bots or args.match or args.tournament):
        print("--bench нельзя совмещать с другими режимами.", file=sys.stderr)
        return 2
    if (args.bench_scenarios or args.bench_suite) and not (args.bench or args.bench_ladder):
        print("--bench-scenarios и --bench-suite требуют --bench или --bench-ladder.", file=sys.stderr)
        return 2
    if args.stuck_report is not None and not args.match:
        print("--stuck-report требует --match.", file=sys.stderr)
        return 2
    if args.trace is not None and not args.match:
        print("--trace требует --match.", file=sys.stderr)
        return 2
    if args.tournament_maps and (args.list_bots or args.match or args.bench or args.bench_ladder):
        print("--tournament-maps доступен только для турнира или GUI.", file=sys.stderr)
        return 2
    if args.site_policy == "random" and args.mode != "bomb":
        print("--site-policy random доступен только в режиме бомбы.", file=sys.stderr)
        return 2
    args.map_pool = None
    if args.tournament_maps:
        try:
            args.map_pool = load_scenarios(Path(args.tournament_maps))
            size = args.size if args.tournament else config.MAX_TEAM_SIZE
            _validate_scenarios(args.map_pool, size, args.mode, args.site_policy)
        except (OSError, ValueError) as exc:
            print(f"Ошибка набора карт: {exc}", file=sys.stderr)
            return 2
    specs = discover_bots()

    if args.list_bots:
        _print_bot_list(specs)
        return 0
    if args.match:
        return run_headless_match(specs, args)
    if args.tournament:
        return run_headless_tournament(specs, args)
    if args.bench:
        return run_headless_benchmark(specs, args)
    if args.bench_ladder:
        return run_headless_ladder(specs, args)
    if args.map_pool is not None:
        return run_gui(honest_info=not args.legacy_info, mode=args.mode,
                       site_policy=args.site_policy, team_separation=args.team_separation,
                       map_pool=args.map_pool)
    if args.team_separation:
        return run_gui(honest_info=not args.legacy_info, mode=args.mode,
                       site_policy=args.site_policy, team_separation=True)
    if args.mode == "bomb" and args.site_policy == "all":
        return run_gui(honest_info=not args.legacy_info)
    if args.site_policy == "all":
        return run_gui(honest_info=not args.legacy_info, mode=args.mode)
    return run_gui(honest_info=not args.legacy_info, mode=args.mode,
                   site_policy=args.site_policy)


if __name__ == "__main__":
    raise SystemExit(main())
