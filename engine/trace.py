"""Потоковая запись наблюдений и ответов ботов в JSONL."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import TextIO

WORLD_SNAPSHOT_VERSION = 10


def world_snapshot(match, version: int = WORLD_SNAPSHOT_VERSION) -> dict:
    """Снимок состояния симуляции без экземпляров ботов и кэшей рендера."""
    players = []
    for player in match.players:
        fields = {key: value for key, value in vars(player).items() if key != "runner"}
        if version < 3:
            fields.pop("level")
        fields["known_smokes"] = sorted(player.known_smokes)
        runner = player.runner
        fields["runner_status"] = None if runner is None else {
            "errors": runner.errors, "total_errors": runner.total_errors,
            "timeouts": runner.timeouts, "timed_out": runner.timed_out,
            "last_error": runner.last_error, "dead": runner.dead, "disabled": runner.disabled,
        }
        players.append(fields)
    builder = match.state_builder
    snapshot = {
        "tick": match.tick_count, "time": match.time, "time_total": match.time_total,
        "round": asdict(match.round_state), "round_no": match.round_no,
        "round_results": [asdict(result) for result in match.round_results],
        "teams": [{"name": team.name, "side": team.side, "score": team.score,
                   "loss_streak": team.loss_streak} for team in match.teams],
        "players": players, "bomb": asdict(match.bomb),
        "hostage": asdict(match.hostage) if match.hostage is not None else None,
        "vip_id": match.vip_id, "active_sites": [site.name for site in match.active_sites],
        "tiles": match.map.tiles,
        "doors": [asdict(item) for item in match.map.doors],
        "covers": [asdict(item) for item in match.map.covers],
        "smokes": [asdict(item) for item in match.smokes],
        "grenades": [asdict(item) for item in match.grenades],
        "decoys": [asdict(item) for item in match.decoys],
        "fires": [asdict(item) for item in match.fires],
        "dropped_weapons": [asdict(item) for item in match.dropped_weapons],
        "tracers": match.tracers, "impacts": match.impacts, "blasts": match.blasts,
        "sounds": match.sounds, "chat": match.chat, "radio": match.radio,
        "events": [
            {**event, "visible_to": sorted(event["visible_to"])}
            if "visible_to" in event else dict(event) for event in match.events
        ], "killfeed": match.killfeed,
        "weapon_seq": match.weapon_seq, "sound_seq": match.sound_seq,
        "radio_seq": match.radio_seq, "sides_swapped": match.sides_swapped,
        "finished": match.finished, "winner": match.winner, "draw": match.is_draw,
        "forfeits": match.forfeits, "rng_state": match.rng.getstate(),
        "known_doors": builder._known_doors, "known_covers": builder._known_covers,
        "door_signatures": builder._door_signatures, "door_revisions": builder._door_revisions,
        "first_contacts": getattr(match, "first_contacts", None),
        "recent_kills": match._recent_kills,
    }
    if version >= 2:
        snapshot["levels"] = match.map.levels
        snapshot["ladders"] = [asdict(ladder) for ladder in match.map.ladders]
    if version < 6:
        for item in snapshot["dropped_weapons"]:
            item.pop("level")
    if version < 7:
        snapshot["bomb"].pop("level")
        if snapshot["hostage"] is not None:
            snapshot["hostage"].pop("level")
    if version < 8:
        for door in snapshot["doors"]:
            door.pop("level")
    if version < 9:
        for cover in snapshot["covers"]:
            cover.pop("collapse_cells")
    else:
        snapshot["rubble"] = sorted(match.map.rubble_cells)
        snapshot["known_rubble"] = {pid: sorted(cells) for pid, cells in builder._known_rubble.items()}
    return snapshot


class TraceWriter:
    kind = "replay"

    def __init__(self, stream: TextIO, close_stream: bool = False) -> None:
        self.stream = stream
        self.close_stream = close_stream
        self.path = None

    def write(self, event_type: str, **fields) -> None:
        entry = {"type": event_type, **fields}
        self.stream.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")

    def close(self) -> None:
        if self.close_stream and not self.stream.closed:
            self.stream.close()


class DecisionLogWriter(TraceWriter):
    """Записывает вызовы ботов без покадровых снимков мира."""

    kind = "decisions"

    def __init__(self, stream: TextIO, close_stream: bool = False) -> None:
        super().__init__(stream, close_stream)
        self.pending = {}

    def write(self, event_type: str, **fields) -> None:
        if event_type == "world":
            return
        if event_type == "header":
            fields["kind"] = self.kind
            fields["world_snapshots"] = 0
        elif event_type == "call":
            self.pending.setdefault(_decision_key(fields), []).append(fields)
        elif event_type == "return":
            key = _decision_key(fields)
            calls = self.pending.get(key)
            if not calls:
                raise ValueError("ответ бота в журнале не имеет соответствующего вызова")
            calls.pop(0)
            if not calls:
                del self.pending[key]
            fields.pop("state_after", None)
        super().write(event_type, **fields)


def _decision_key(fields: dict) -> tuple:
    return fields.get("tick"), fields.get("round"), fields.get("player"), fields.get("method")
