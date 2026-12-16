"""Воспроизводимое сравнение двух команд в обычных матчах."""

from __future__ import annotations

import random
import statistics
from itertools import combinations
from typing import Dict, List, Optional

from . import config, economy
from .loader import TeamSpec
from .map import COLS, ROWS, TILE
from .match import Match
from .scenarios import Scenario

ELO_INITIAL = 1500.0
ELO_K = 32.0


def _rate_match(ratings: Dict[str, float], result: dict) -> Optional[dict]:
    first, second = result["teams"]
    winner = result["winner"]
    if winner is None and not result["draw"]:
        return None
    score = 0.5 if result["draw"] else float(winner == first)
    expected = 1.0 / (1.0 + 10.0 ** ((ratings[second] - ratings[first]) / 400.0))
    change = ELO_K * (score - expected)
    before = dict(ratings)
    ratings[first] += change
    ratings[second] -= change
    return {"before": before, "after": dict(ratings)}


def _paired_win_interval(wins_by_seed: List[int]) -> Optional[list[float]]:
    """95%-интервал bootstrap по парам матчей одного seed."""
    if len(wins_by_seed) < 2:
        return None
    rng = random.Random(0)
    sample_count = len(wins_by_seed)
    samples = sorted(
        sum(rng.choice(wins_by_seed) for _ in range(sample_count)) / (2 * sample_count)
        for _ in range(2000)
    )
    return [samples[50], samples[1949]]


def run_benchmark(team_a: TeamSpec, team_b: TeamSpec, team_size: int,
                  seed: int, seed_count: int, honest_info: bool = True,
                  scenario: Optional[Scenario] = None, mode: str = "bomb",
                  site_policy: str = "all", team_separation: bool = False) -> dict:
    """Запускает каждый seed дважды с перестановкой команд."""
    if seed_count < 1:
        raise ValueError("количество seed должно быть положительным")
    if team_a.name == team_b.name:
        raise ValueError("для бенчмарка нужны разные команды")
    if mode not in config.MATCH_MODES:
        raise ValueError(f"Неизвестный режим: {mode}")
    if site_policy not in ("all", "random"):
        raise ValueError(f"Неизвестный выбор точек: {site_policy}")
    if site_policy == "random" and mode != "bomb":
        raise ValueError("Случайная точка доступна только в режиме бомбы")
    if scenario and scenario.planted_bomb is not None and (mode != "bomb" or site_policy != "all"):
        raise ValueError("Заложенная бомба требует режим bomb и все активные точки")

    matches: List[dict] = []
    for current_seed in range(seed, seed + seed_count):
        for first, second in ((team_a, team_b), (team_b, team_a)):
            map_args = {"game_map": scenario.create_map(team_size)} if scenario else {}
            if scenario and scenario.team_sizes is not None:
                map_args["team_sizes"] = scenario.team_sizes
            if scenario and scenario.planted_bomb is not None:
                map_args["planted_bomb"] = scenario.planted_bomb
            if scenario and scenario.loadouts is not None:
                map_args["loadouts"] = scenario.loadouts
            if team_separation:
                map_args["team_separation"] = True
            if site_policy == "random":
                match = Match(first, second, team_size=team_size, seed=current_seed,
                              honest_info=honest_info, site_policy=site_policy, **map_args)
            elif mode == "bomb":
                match = Match(first, second, team_size=team_size, seed=current_seed,
                              honest_info=honest_info, **map_args)
            else:
                match = Match(first, second, team_size=team_size, seed=current_seed,
                              honest_info=honest_info, mode=mode, **map_args)
            try:
                result = match.run_to_end()
                errors = {
                    team.name: (sum(p.runner.total_errors for p in team.players if p.runner)
                                + len(team.bundle.errors) - team.bundle.constructor_timeouts)
                    for team in match.teams
                }
                timeouts = {
                    team.name: (sum(p.runner.timeouts for p in team.players if p.runner)
                                + team.bundle.constructor_timeouts)
                    for team in match.teams
                }
                spending = {
                    team.name: sum(economy.item_price(item["item"].strip().lower())
                                   for item in match.buy_log
                                   if item["ok"] and item["team"] == team.name)
                    for team in match.teams
                }
                decisions = {
                    team.name: {
                        "calls": sum(p.runner.decision_calls for p in team.players if p.runner),
                        "duration_ms": 1000 * sum(
                            p.runner.decision_duration for p in team.players if p.runner),
                    }
                    for team in match.teams
                }
                grenades_thrown = {
                    team.name: match.grenades_thrown[team.index] for team in match.teams
                }
                matches.append({
                    "result": result.to_dict(),
                    "errors": errors,
                    "timeouts": timeouts,
                    "bot_failures": match.bot_failures,
                    "spending": spending,
                    "economy_history": match.economy_history,
                    "decisions": decisions,
                    "grenades_thrown": grenades_thrown,
                    "heatmaps": {
                        team.name: [[c, r, count] for (c, r), count
                                    in sorted(match.position_heatmaps[team.index].items())]
                        for team in match.teams
                    },
                    "trades": {
                        team.name: {"kills": match.trade_kills[team.index],
                                    "deaths": match.trade_deaths[team.index]}
                        for team in match.teams
                    },
                    "radio": {
                        team.name: {
                            "attempted": match.radio_stats[team.index]["attempted"],
                            "accepted": match.radio_stats[team.index]["accepted"],
                            "types": dict(match.radio_stats[team.index]["types"]),
                        } for team in match.teams
                    },
                })
            finally:
                match.close()

    ratings = {team_a.name: ELO_INITIAL, team_b.name: ELO_INITIAL}
    rated_matches = 0
    for entry in matches:
        entry["elo"] = _rate_match(ratings, entry["result"])
        rated_matches += entry["elo"] is not None

    summary: Dict[str, dict] = {}
    clean_pairs = []
    for index in range(0, len(matches), 2):
        pair = matches[index:index + 2]
        if all(not entry["result"].get("forfeits") and
               not any(entry["errors"].values()) and
               not any(entry["timeouts"].values()) for entry in pair):
            clean_pairs.append(pair)
    for team in (team_a, team_b):
        diffs = []
        wins_by_seed = []
        wins = losses = draws = forfeits = errors = timeouts = spending = 0
        decision_calls = 0
        decision_duration_ms = 0.0
        round_wins = 0
        grenades_thrown = 0
        planted_rounds = planted_round_wins = 0
        first_contacts = []
        visited_zone_match_total = position_samples = 0
        trade_kills = trade_deaths = 0
        radio_attempted = radio_accepted = 0
        radio_types: Dict[str, int] = {}
        for index, entry in enumerate(matches):
            result = entry["result"]
            for round_result in result.get("round_history", []):
                if round_result.get("attacking_team") == team.name and round_result.get("bomb_planted"):
                    planted_rounds += 1
                    planted_round_wins += round_result["winner"] == team.name
                contact = round_result.get("first_contacts", {}).get(team.name)
                if contact is not None:
                    first_contacts.append(contact)
            side = result["teams"].index(team.name)
            round_wins += result["score"][side]
            diffs.append(result["score"][side] - result["score"][1 - side])
            won = result["winner"] == team.name
            wins += won
            if index % 2 == 0:
                wins_by_seed.append(0)
            wins_by_seed[-1] += won
            draws += result["draw"]
            failures = result.get("forfeits", {})
            forfeits += team.name in failures
            losses += team.name in failures or (not result["draw"] and not won)
            errors += entry["errors"][team.name]
            timeouts += entry["timeouts"][team.name]
            spending += entry["spending"][team.name]
            decision_calls += entry["decisions"][team.name]["calls"]
            decision_duration_ms += entry["decisions"][team.name]["duration_ms"]
            grenades_thrown += entry["grenades_thrown"][team.name]
            heatmap = entry["heatmaps"][team.name]
            visited_zone_match_total += len(heatmap)
            position_samples += sum(cell[2] for cell in heatmap)
            trade_kills += entry["trades"][team.name]["kills"]
            trade_deaths += entry["trades"][team.name]["deaths"]
            radio = entry["radio"][team.name]
            radio_attempted += radio["attempted"]
            radio_accepted += radio["accepted"]
            for kind, count in radio["types"].items():
                radio_types[kind] = radio_types.get(kind, 0) + count
        clean_wins_by_seed = [
            sum(entry["result"]["winner"] == team.name for entry in pair)
            for pair in clean_pairs
        ]
        clean_matches = 2 * len(clean_pairs)
        summary[team.name] = {
            "matches": len(matches), "wins": wins, "losses": losses, "draws": draws,
            "forfeits": forfeits,
            "elo": ratings[team.name],
            "win_rate": wins / len(matches),
            "win_rate_ci95": _paired_win_interval(wins_by_seed),
            "round_diff_median": statistics.median(diffs),
            "round_diff_min": min(diffs), "round_diff_max": max(diffs),
            "errors": errors, "timeouts": timeouts, "spending": spending,
            "round_wins": round_wins,
            "spending_per_round_win": spending / round_wins if round_wins else None,
            "grenades_thrown": grenades_thrown,
            "grenades_per_round_win": grenades_thrown / round_wins if round_wins else None,
            "planted_rounds": planted_rounds,
            "planted_round_wins": planted_round_wins,
            "plant_conversion": (planted_round_wins / planted_rounds if planted_rounds else None),
            "rounds_with_contact": len(first_contacts),
            "first_contact_mean_seconds": (statistics.mean(first_contacts)
                                           if first_contacts else None),
            "visited_zone_match_total": visited_zone_match_total,
            "map_coverage_fraction_mean": visited_zone_match_total / (len(matches) * COLS * ROWS),
            "position_samples": position_samples,
            "trade_kills": trade_kills, "trade_deaths": trade_deaths,
            "trade_ratio": trade_kills / trade_deaths if trade_deaths else None,
            "radio_attempted": radio_attempted, "radio_accepted": radio_accepted,
            "radio_rejected": radio_attempted - radio_accepted, "radio_types": radio_types,
            "information_use_ratio": None, "decision_quality": None,
            "decision_calls": decision_calls,
            "decision_duration_ms": decision_duration_ms,
            "decision_mean_ms": (decision_duration_ms / decision_calls
                                 if decision_calls else None),
            "clean_matches": clean_matches,
            "clean_win_rate": (sum(clean_wins_by_seed) / clean_matches
                               if clean_matches else None),
            "clean_win_rate_ci95": _paired_win_interval(clean_wins_by_seed),
        }
    return {
        "format_version": 1,
        "scenario": scenario.name if scenario else "standard_match",
        "scenario_sha256": scenario.digest if scenario else None,
        "seed_start": seed, "seed_count": seed_count, "team_size": team_size,
        "initial_side_sizes": (
            {"attack": scenario.team_sizes[0], "defense": scenario.team_sizes[1]}
            if scenario and scenario.team_sizes is not None else
            {"attack": team_size, "defense": team_size}
        ),
        "elo_initial": ELO_INITIAL, "elo_k": ELO_K, "elo_matches": rated_matches,
        "heatmap": {"tile_size": TILE, "columns": COLS, "rows": ROWS,
                    "sample_seconds": config.TICK_DT},
        "trade_window_seconds": config.TRADE_WINDOW,
        "honest_info": honest_info,
        "mode": mode,
        "site_policy": site_policy,
        "team_separation": team_separation,
        "clean_seed_pairs": len(clean_pairs),
        "summary": summary, "matches": matches,
    }


def run_ladder(teams: List[TeamSpec], team_size: int, seed: int, seed_count: int,
               honest_info: bool = True, mode: str = "bomb", site_policy: str = "all",
               team_separation: bool = False, scenario: Optional[Scenario] = None) -> dict:
    """Сравнивает все пары команд и считает общий Elo по результатам матчей."""
    names = [team.name for team in teams]
    if len(names) < 2 or len(set(names)) != len(names):
        raise ValueError("для лестницы нужны как минимум две разные команды")
    if seed_count < 1:
        raise ValueError("количество seed должно быть положительным")
    ratings = {name: ELO_INITIAL for name in names}
    pairings = []
    rated_matches = 0
    for first, second in combinations(teams, 2):
        benchmark = run_benchmark(
            first, second, team_size, seed, seed_count, honest_info=honest_info,
            mode=mode, site_policy=site_policy, team_separation=team_separation,
            scenario=scenario,
        )
        for entry in benchmark["matches"]:
            entry["ladder_elo"] = _rate_match(ratings, entry["result"])
            rated_matches += entry["ladder_elo"] is not None
        pairings.append({"teams": [first.name, second.name], "benchmark": benchmark})
    return {
        "format_version": 1, "teams": names, "elo_initial": ELO_INITIAL,
        "elo_k": ELO_K, "elo_matches": rated_matches, "ratings": ratings,
        "scenario": scenario.name if scenario else "standard_match",
        "scenario_sha256": scenario.digest if scenario else None, "pairings": pairings,
    }
