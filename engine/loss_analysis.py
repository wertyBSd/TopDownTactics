"""Потоковый анализ проигранных раундов по локальному журналу матча."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path
from typing import Optional

from . import config
from .feedback import FeedbackReportError


def _zero_move(action: dict) -> Optional[bool]:
    move = action.get("move", (0, 0))
    if (not isinstance(move, (list, tuple)) or len(move) < 2
            or not all(type(value) in (int, float) and math.isfinite(value)
                       for value in move[:2])):
        return None
    return math.hypot(*move[:2]) < 0.05


def _category(state: dict, action: dict) -> Optional[str]:
    me = state["me"]
    bomb = state["bomb"]
    if not me.get("alive") or state.get("enemies"):
        return None
    stopped = _zero_move(action)
    if stopped is None:
        return None
    if (me.get("side") == "attack" and me.get("has_bomb")
            and stopped and not action.get("plant")):
        return "carrier_stationary"
    target = bomb.get("pos")
    if (me.get("side") == "defense" and bomb.get("state") == "planted"
            and target is not None and stopped
            and not action.get("defuse") and not action.get("defuse_tap")
            and math.dist(me["pos"], target) > 40):
        return "defender_stationary"
    if not stopped:
        return "movement_without_progress"
    return None


def analyze_losses(trace_path: Path) -> dict:
    """Читает полный реплей или журнал решений без загрузки его целиком."""
    header = result = last_world = None
    sampled = {}
    pending = {}
    active = {}
    episodes = []
    episode_counts = Counter()

    def finish(pid: int) -> None:
        episode = active.pop(pid, None)
        if episode and episode["end_tick"] - episode["start_tick"] >= 3 * config.TICK_RATE:
            key = (episode["team"], episode["round"], episode["category"])
            episode_counts[key] += 1
            if episode_counts[key] <= 5:
                episodes.append(episode)

    with Path(trace_path).open("rb") as stream:
        for line_number, line in enumerate(stream, start=1):
            # Снимки мира могут занимать гигабайты; нужен только последний
            # для частичного отчёта, если матч был прерван.
            if line.startswith(b'{"type": "world",'):
                last_world = line
                continue
            try:
                entry = json.loads(line)
            except (ValueError, UnicodeDecodeError) as exc:
                raise FeedbackReportError(f"некорректный JSON в строке {line_number}") from exc
            if not isinstance(entry, dict):
                raise FeedbackReportError(f"строка {line_number}: ожидался JSON-объект")
            kind = entry.get("type")
            if header is None:
                if (kind != "header" or entry.get("format_version") != 1
                        or not isinstance(entry.get("teams"), list)
                        or len(entry["teams"]) != 2):
                    raise FeedbackReportError("ожидался заголовок JSONL версии 1 с двумя командами")
                header = entry
            elif kind == "world":
                last_world = line
            elif kind == "result":
                result = entry
            elif kind == "call" and entry.get("method") == "update":
                pid, tick, rnd = entry["player"], entry["tick"], entry["round"]
                bucket = (rnd, tick // config.TICK_RATE)
                if sampled.get(pid) != bucket:
                    sampled[pid] = bucket
                    pending[pid] = (tick, rnd, entry["state"])
            elif kind == "return" and entry.get("method") == "update":
                pid = entry["player"]
                saved = pending.get(pid)
                if saved is None or saved[0] != entry["tick"]:
                    continue
                del pending[pid]
                tick, rnd, state = saved
                action = entry.get("value")
                if not isinstance(action, dict):
                    finish(pid)
                    continue
                me = state["me"]
                category = _category(state, action)
                old = active.get(pid)
                if (category is None or old is None or old["category"] != category
                        or old["round"] != rnd or tick - old["end_tick"] > 2 * config.TICK_RATE
                        or math.dist(old["position"], me["pos"]) > 8):
                    finish(pid)
                    if category is not None:
                        bomb = state["bomb"]
                        active[pid] = {
                            "category": category, "team": me["team"],
                            "player": me["name"], "round": rnd,
                            "start_tick": tick, "end_tick": tick,
                            "position": me["pos"], "action": action,
                            "bomb_position": bomb.get("pos"),
                            "bomb_position_known": bomb.get("knowledge", {}).get("known"),
                        }
                else:
                    old["end_tick"] = tick

    if header is None:
        raise FeedbackReportError("журнал не содержит заголовка")
    for pid in list(active):
        finish(pid)

    teams = header["teams"]
    if result is not None:
        match = result["result"]
        rounds = match.get("round_history", [])
        forfeits = match.get("forfeits", {})
        failures = result.get("bot_failures", [])
    else:
        match, rounds, forfeits, failures = None, [], {}, []
        if last_world is not None:
            world = json.loads(last_world)["state"]
            rounds = [
                {"round": item["number"],
                 "winner": (teams[item["winner_team"]]
                            if item.get("winner_team") is not None else None),
                 "reason": item["reason"], "duration": item["duration"],
                 "bomb_planted": item.get("bomb_planted")}
                for item in world.get("round_results", [])
            ]

    losses = {}
    for team in teams:
        lost = [rnd for rnd in rounds if rnd.get("winner") in teams and rnd["winner"] != team]
        lost_numbers = {rnd["round"] for rnd in lost}
        evidence = [episode for episode in episodes
                    if episode["team"] == team and episode["round"] in lost_numbers]
        losses[team] = {
            "rounds_lost": len(lost),
            "round_end_reasons": dict(Counter(rnd["reason"] for rnd in lost)),
            "rounds": lost,
            "forfeit": forfeits.get(team),
            "bot_failures": [failure for failure in failures if failure.get("team") == team],
            "observations": evidence,
            "observation_counts": {
                f"{rnd}:{category}": count
                for (name, rnd, category), count in episode_counts.items()
                if name == team and rnd in lost_numbers
            },
        }
    return {
        "format_version": 1,
        "source_trace": Path(trace_path).name,
        "complete": result is not None,
        "match": match,
        "teams": losses,
        "limitations": [
            "Round reasons are recorded outcomes, not explanations of tactical decisions.",
            "Observations sample bot decisions about once per simulated second; "
            "stationary periods are evidence, not proof of their cause.",
            "At most five examples per team, round and observation category are retained.",
            "An interrupted decision log cannot establish completed round results.",
        ],
    }


def save_loss_analysis(trace_path: Path, output_path: Optional[Path] = None) -> Path:
    """Сохраняет новый отчёт, не перезаписывая существующий."""
    trace_path = Path(trace_path)
    output_path = Path(output_path) if output_path else trace_path.with_suffix(".losses.json")
    report = analyze_losses(trace_path)
    with output_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    return output_path
