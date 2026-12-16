"""Подготовка локального пакета обратной связи из журнала матча."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional


class FeedbackReportError(ValueError):
    """Журнал нельзя преобразовать в полный пакет обратной связи."""


def build_feedback_report(trace_path: Path) -> dict:
    header = None
    result = None
    pending = {}
    decisions = []

    with Path(trace_path).open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise FeedbackReportError(
                    f"некорректный JSON в строке {line_number}: {exc.msg}"
                ) from exc
            if not isinstance(entry, dict):
                raise FeedbackReportError(f"строка {line_number}: ожидался JSON-объект")

            event_type = entry.get("type")
            if header is None:
                if event_type != "header" or entry.get("format_version") != 1:
                    raise FeedbackReportError("ожидался заголовок JSONL версии 1")
                if not isinstance(entry.get("teams"), list) or len(entry["teams"]) != 2:
                    raise FeedbackReportError("в заголовке должны быть указаны две команды")
                header = entry
                continue

            if event_type == "header":
                raise FeedbackReportError(f"строка {line_number}: повторный заголовок")
            if result is not None:
                raise FeedbackReportError(f"строка {line_number}: данные после результата матча")
            if event_type == "call":
                key = _call_key(entry, line_number)
                pending.setdefault(key, []).append(entry)
            elif event_type == "return":
                key = _call_key(entry, line_number)
                calls = pending.get(key)
                if not calls:
                    raise FeedbackReportError(
                        f"строка {line_number}: ответ бота без соответствующего вызова"
                    )
                call = calls.pop(0)
                if not calls:
                    del pending[key]
                decisions.append(_decision(call, entry, header["teams"]))
            elif event_type == "result":
                if pending:
                    raise FeedbackReportError("журнал завершён с незакрытыми вызовами ботов")
                if not isinstance(entry.get("result"), dict):
                    raise FeedbackReportError("в записи результата отсутствуют данные матча")
                result = entry

    if header is None:
        raise FeedbackReportError("журнал не содержит заголовка")
    if result is None:
        raise FeedbackReportError("журнал не содержит результата; возможно, матч прерван")
    if pending:
        raise FeedbackReportError("журнал завершён с незакрытыми вызовами ботов")

    team_metrics = {
        name: {
            "decision_calls": 0,
            "methods": {},
            "action_fields": {},
            "radio_attempts": 0,
            "radio_types": {},
            "update_durations_ms": [],
        }
        for name in header["teams"]
    }
    for decision in decisions:
        metrics = team_metrics.get(decision["player"]["team"])
        if metrics is None:
            continue
        method = decision["method"]
        metrics["decision_calls"] += 1
        metrics["methods"][method] = metrics["methods"].get(method, 0) + 1
        duration = decision["runner_status"].get("duration_ms")
        if (method == "update" and type(duration) in (int, float)
                and math.isfinite(duration) and duration >= 0.0):
            metrics["update_durations_ms"].append(duration)
        action = decision["action"]
        if not isinstance(action, dict):
            continue
        for field in action:
            metrics["action_fields"][field] = metrics["action_fields"].get(field, 0) + 1
        radio = action.get("radio")
        if isinstance(radio, dict):
            metrics["radio_attempts"] += 1
            message_type = radio.get("type")
            if isinstance(message_type, str):
                metrics["radio_types"][message_type] = (
                    metrics["radio_types"].get(message_type, 0) + 1
                )

    for metrics in team_metrics.values():
        durations = sorted(metrics.pop("update_durations_ms"))
        metrics["update_duration_mean_ms"] = (
            sum(durations) / len(durations) if durations else None
        )
        metrics["update_duration_p95_ms"] = (
            durations[math.ceil(0.95 * len(durations)) - 1] if durations else None
        )
        metrics["update_duration_max_ms"] = durations[-1] if durations else None

    match = {key: value for key, value in header.items() if key != "type"}
    match["result"] = result["result"]
    return {
        "format_version": 1,
        "source_trace": Path(trace_path).name,
        "match": match,
        "bot_failures": result.get("bot_failures", []),
        "team_metrics": team_metrics,
        "metric_limits": {
            "decision_duration_ms": (
                "Recorded for Bot decisions logs only; full replays omit "
                "wall-clock timings."
            ),
            "information_use_ratio": (
                "Actions and observations do not establish which information "
                "influenced a decision."
            ),
            "decision_quality": (
                "No validated optimal-action reference is available."
            ),
        },
        "decisions": decisions,
    }


def _call_key(entry: dict, line_number: int) -> tuple:
    method = entry.get("method")
    player = entry.get("player")
    if (not isinstance(method, str) or type(player) is not int
            or type(entry.get("tick")) is not int or type(entry.get("round")) is not int):
        raise FeedbackReportError(
            f"строка {line_number}: неполные данные вызова бота"
        )
    return entry["tick"], entry["round"], player, method


def _decision(call: dict, returned: dict, teams: list) -> dict:
    state = call.get("state")
    if not isinstance(state, dict):
        state = {}
    me = state.get("me")
    if not isinstance(me, dict):
        me = {}
    team_index = me.get("team_index")
    team_name: Optional[str] = (
        teams[team_index]
        if type(team_index) is int and 0 <= team_index < len(teams)
        else None
    )
    return {
        "tick": call["tick"],
        "round": call["round"],
        "method": call["method"],
        "player": {
            "id": call["player"],
            "name": me.get("name"),
            "team": team_name,
            "side": me.get("side"),
        },
        "observation": state,
        "action": returned.get("value"),
        "runner_status": {
            key: returned.get(key)
            for key in ("errors", "timeouts", "timed_out", "runner_errors",
                        "last_error", "dead", "disabled", "duration_ms")
        },
    }


def save_feedback_report(trace_path: Path, output_path: Optional[Path] = None) -> Path:
    trace_path = Path(trace_path)
    if output_path is None:
        output_path = trace_path.with_suffix(".feedback.json")
    output_path = Path(output_path)
    report = build_feedback_report(trace_path)
    with output_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    return output_path
