"""Матч: полный цикл раундов, боты, стрельба, экономика, счёт.

Класс ``Match`` — чистая симуляция без pygame. Один вызов ``tick()``
продвигает мир ровно на 1/60 секунды, поэтому результат матча не зависит
от FPS и его можно считать в ускоренном/мгновенном режиме.
"""

from __future__ import annotations

import hashlib
import math
import random
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Tuple, TypedDict

from . import combat, config, economy, physics, round as round_rules
from .entities import Bomb, Decoy, DroppedWeapon, FireZone, Grenade, Hostage, Player
from .geometry import angle_to, circle_rect_overlap, v_dist, vec_from_angle
from .loader import BotBundle, TeamSpec, instantiate_team
from .map import Cover, GameMap, Smoke, default_covers, default_doors
from .sandbox import BotRunner, BotTimeout, get_log
from .scenarios import ScenarioBomb, ScenarioLoadout
from .state import StateBuilder
from .stuck import StuckTracker
from .trace import WORLD_SNAPSHOT_VERSION, TraceWriter, world_snapshot
from .weapons import DEFAULT_WEAPON, GRENADES, WEAPONS

CONTINUOUS_ACTION_KEYS = ("move", "aim", "aim_angle", "shoot", "knife", "reload",
                          "plant", "defuse", "crouch", "walk", "scope")

#: Разрешённые типы радио. Всё остальное движок молча отбрасывает.
RADIO_TYPES = frozenset({
    "contact", "request_rotate", "save", "force", "planting",
    "defusing", "need_help", "clear", "fake",
})
RADIO_PRIORITY = {
    "defusing": 3, "planting": 3, "need_help": 3,
    "contact": 2, "request_rotate": 2,
    "save": 1, "force": 1, "clear": 1, "fake": 1,
}
BUY_INTENTS = frozenset({"save", "force", "eco", "full_buy"})


class RadioStats(TypedDict):
    attempted: int
    accepted: int
    types: Dict[str, int]


@dataclass
class TeamState:
    index: int
    name: str
    spec: TeamSpec
    side: str
    players: List[Player] = field(default_factory=list)
    score: int = 0
    loss_streak: int = 0
    bundle: Optional[BotBundle] = None

    @property
    def alive(self) -> List[Player]:
        return [p for p in self.players if p.alive]


@dataclass
class MatchResult:
    team_names: Tuple[str, str]
    score: Tuple[int, int]
    winner: Optional[int]
    draw: bool
    rounds: int
    seed: int
    round_history: List[dict] = field(default_factory=list)
    forfeits: Dict[str, List[str]] = field(default_factory=dict)
    mode: str = "bomb"
    site_policy: str = "all"
    team_separation: bool = False

    def to_dict(self) -> dict:
        return {
            "teams": list(self.team_names),
            "score": list(self.score),
            "winner": None if self.winner is None else self.team_names[self.winner],
            "draw": self.draw,
            "rounds": self.rounds,
            "seed": self.seed,
            "round_history": self.round_history,
            "forfeits": self.forfeits,
            "mode": self.mode,
            "site_policy": self.site_policy,
            "team_separation": self.team_separation,
        }


class Match:
    def __init__(
        self,
        team_a: TeamSpec,
        team_b: TeamSpec,
        team_size: int = config.DEFAULT_TEAM_SIZE,
        seed: Optional[int] = None,
        bot_timeout: float = config.BOT_CALL_TIMEOUT,
        honest_info: bool = True,
        game_map: Optional[GameMap] = None,
        mode: str = "bomb",
        site_policy: str = "all",
        team_sizes: Optional[Tuple[int, int]] = None,
        planted_bomb: Optional[ScenarioBomb] = None,
        loadouts: Optional[Tuple[ScenarioLoadout, ScenarioLoadout]] = None,
        track_stuck: bool = False,
        team_separation: bool = False,
        trace: Optional[TraceWriter] = None,
    ):
        if mode not in config.MATCH_MODES:
            raise ValueError(f"Неизвестный режим: {mode}")
        if site_policy not in ("all", "random"):
            raise ValueError(f"Неизвестный выбор точек: {site_policy}")
        if site_policy == "random" and mode != "bomb":
            raise ValueError("Случайная точка доступна только в режиме бомбы")
        if planted_bomb is not None and (mode != "bomb" or site_policy != "all"):
            raise ValueError("Заложенная бомба требует режим bomb и все активные точки")
        if team_sizes is not None and (
                len(team_sizes) != 2 or any(type(size) is not int or
                    not 1 <= size <= config.MAX_TEAM_SIZE for size in team_sizes)):
            raise ValueError("Некорректные размеры команд")
        self.mode = mode
        self.site_policy = site_policy
        self.planted_bomb = planted_bomb
        if loadouts is not None and (len(loadouts) != 2 or loadouts[0].defuse_kit):
            raise ValueError("Некорректное стартовое снаряжение")
        self.loadouts = loadouts
        self.stuck_tracker = StuckTracker() if track_stuck else None
        self.team_separation = bool(team_separation)
        self.trace = trace
        self._trace_result_written = False
        self.seed = int(seed if seed is not None else random.randrange(1, 10 ** 9))
        self.rng = random.Random(self.seed)
        self.map = (game_map if game_map is not None else
                    GameMap(doors=default_doors(), covers=default_covers()))
        if not self.map.sites:
            raise ValueError("На карте нет игровых точек")
        if planted_bomb is not None:
            site = self.map.site_by_name(planted_bomb.site)
            if (site is None or not 0 < planted_bomb.timer <= config.BOMB_TIMER or
                    v_dist(planted_bomb.pos, site.pos) > site.radius or
                    not self.map.walkable_circle(*planted_bomb.pos, config.PLAYER_RADIUS, site.level)):
                raise ValueError("Некорректная исходная позиция или таймер бомбы")
        if mode in ("hostage", "vip") and (not self.map.sites or
                not self.map.walkable_circle(*self.map.sites[0].pos, config.PLAYER_RADIUS,
                                             self.map.sites[0].level)):
            raise ValueError("Точка заложника или эвакуации VIP недоступна")
        self.team_size = int(team_size)
        self.team_sizes = team_sizes if team_sizes is not None else (self.team_size, self.team_size)
        if team_sizes is not None and min(len(self.map.attack_spawns), len(self.map.defense_spawns)) < max(team_sizes):
            raise ValueError("Недостаточно точек спавна для смены сторон")
        self.bot_timeout = bot_timeout
        # Честная информация: звук — направление, зрение не шарится
        # автоматически, бомба известна только по контакту/писку.
        # Флаг нужен для отладки и сравнения со старым поведением.
        self.honest_info = bool(honest_info)

        self.teams: List[TeamState] = [
            TeamState(index=0, name=team_a.name, spec=team_a, side=config.ATTACK),
            TeamState(index=1, name=team_b.name, spec=team_b, side=config.DEFENSE),
        ]
        self.players: List[Player] = []
        self.players_by_id: Dict[int, Player] = {}
        self._create_players(team_a, team_b)
        self.bot_failures: List[dict] = []
        for team in self.teams:
            for error in team.bundle.errors:
                self.bot_failures.append({
                    "team": team.name, "player": None,
                    "method": "load" if team.spec.bot_class is None else "constructor",
                    "round": None, "tick": None, "time": None, "message": error,
                })
            for player in team.players:
                runner = player.runner
                if runner is not None and (runner.total_errors or runner.timeouts or runner.timed_out):
                    self.bot_failures.append({
                        "team": team.name, "player": player.name, "method": "setup",
                        "round": None, "tick": None, "time": None,
                        "message": runner.last_error,
                    })

        # Состояние мира.
        self.bomb = Bomb()
        self.hostage: Optional[Hostage] = None
        self.vip_id: Optional[int] = None
        self.active_sites = list(self.map.sites)
        self.dropped_weapons: List[DroppedWeapon] = []
        self.weapon_seq = 0
        self.smokes: List[Smoke] = []
        self.grenades: List[Grenade] = []
        self.decoys: List[Decoy] = []
        self.fires: List[FireZone] = []
        self.tracers: List[dict] = []
        self.impacts: List[dict] = []
        self.blasts: List[dict] = []
        self.sounds: List[dict] = []
        self.chat: List[dict] = []
        self.radio: List[dict] = []
        self.events: List[dict] = []
        self.killfeed: List[dict] = []
        self.buy_log: List[dict] = []
        self.economy_history: List[dict] = []
        self.grenades_thrown = [0 for _ in self.teams]
        self.position_heatmaps: List[Dict[Tuple[int, int], int]] = [{}, {}]
        self.trade_kills = [0, 0]
        self.trade_deaths = [0, 0]
        self._recent_kills: List[Tuple[float, int, int]] = []
        self.sound_seq = 0
        self.radio_seq = 0
        self.radio_stats: List[RadioStats] = [
            {"attempted": 0, "accepted": 0, "types": {}},
            {"attempted": 0, "accepted": 0, "types": {}},
        ]

        self.round_state = round_rules.RoundState()
        self.round_no = 1
        self.round_results: List[round_rules.RoundResult] = []
        self.tick_count = 0
        self.time_total = 0.0
        self.time = 0.0
        self.sides_swapped = False
        self.finished = False
        self.winner: Optional[int] = None
        self.is_draw = False
        self.forfeits: Dict[str, List[str]] = {}

        for player in self.players:
            if player.runner is not None:
                player.runner.timeout = bot_timeout

        self.state_builder = StateBuilder(self)
        self._runners = [p.runner for p in self.players if p.runner is not None]
        self._defusing_this_tick = False
        if self.trace is not None:
            trace_kind = getattr(self.trace, "kind", "replay")
            self.trace.write(
                "header", format_version=1, kind=trace_kind,
                world_snapshots=WORLD_SNAPSHOT_VERSION if trace_kind == "replay" else 0,
                seed=self.seed,
                teams=[team.name for team in self.teams], team_size=self.team_size,
                team_sizes=list(self.team_sizes), honest_info=self.honest_info,
                mode=self.mode, site_policy=self.site_policy,
                team_separation=self.team_separation,
                initial_failures=[
                    {
                        "bundle_errors": list(team.bundle.errors),
                        "constructor_timeouts": team.bundle.constructor_timeouts,
                        "players": [
                            None if player.runner is None else {
                                "errors": player.runner.errors,
                                "total_errors": player.runner.total_errors,
                                "timeouts": player.runner.timeouts,
                                "timed_out": player.runner.timed_out,
                                "last_error": player.runner.last_error,
                                "dead": player.runner.dead,
                                "disabled": player.runner.disabled,
                            } for player in team.players
                        ],
                    } for team in self.teams
                ],
                planted_bomb=asdict(self.planted_bomb) if self.planted_bomb else None,
                loadouts=[asdict(item) for item in self.loadouts] if self.loadouts else None,
                map={
                    "tiles": self.map.tiles,
                    "attack_spawns": self.map.attack_spawns,
                    "defense_spawns": self.map.defense_spawns,
                    "attack_spawn_levels": self.map.spawn_levels_for(config.ATTACK),
                    "defense_spawn_levels": self.map.spawn_levels_for(config.DEFENSE),
                    "sites": [asdict(site) for site in self.map.sites],
                    "doors": [{"id": door.id, "c": door.c, "r": door.r,
                               "state": door.initial_state, "kind": door.kind,
                               "level": door.level}
                              for door in self.map.doors],
                    "covers": [{"id": cover.id, "c": cover.c, "r": cover.r,
                                "material": cover.material,
                                "collapse_cells": cover.collapse_cells} for cover in self.map.covers],
                    "levels": self.map.levels,
                    "ladders": [asdict(ladder) for ladder in self.map.ladders],
                },
            )
        if not self._finish_bot_failures():
            self._start_round(1)
        if self.trace is not None:
            self.trace.write("world", state=world_snapshot(self))

    # ------------------------------------------------------------------
    # Создание
    # ------------------------------------------------------------------
    def _create_players(self, team_a: TeamSpec, team_b: TeamSpec) -> None:
        pid = 0
        for team_index, (team, spec) in enumerate(zip(self.teams, (team_a, team_b))):
            size = self.team_sizes[team_index]
            bundle = instantiate_team(spec, size, self.seed + team_index * 101)
            team.bundle = bundle
            for index in range(size):
                runner = bundle.runners[index] if index < len(bundle.runners) else None
                player = Player(
                    pid=pid,
                    name=f"{spec.name}-{index + 1}",
                    team=spec.name,
                    team_index=team_index,
                    index=index,
                    side=team.side,
                    runner=runner,
                )
                team.players.append(player)
                self.players.append(player)
                self.players_by_id[pid] = player
                pid += 1

    # ------------------------------------------------------------------
    # Свойства
    # ------------------------------------------------------------------
    @property
    def round(self) -> round_rules.RoundState:
        return self.round_state

    @property
    def phase(self) -> str:
        return self.round_state.phase

    def player_by_id(self, pid: Optional[int]) -> Optional[Player]:
        if pid is None:
            return None
        return self.players_by_id.get(pid)

    def team_of(self, player: Player) -> TeamState:
        return self.teams[player.team_index]

    def result(self) -> MatchResult:
        history = [
            {
                "round": r.number,
                "winner": (self.teams[r.winner_team].name if r.winner_team is not None else None),
                "side": r.winner_side,
                "reason": r.reason,
                "score": list(r.score),
                "duration": round(r.duration, 1),
                "active_sites": list(r.active_sites),
                "attacking_team": (self.teams[r.attacking_team].name
                                   if r.attacking_team is not None else None),
                "bomb_planted": r.bomb_planted,
                "first_contacts": {
                    self.teams[index].name: contact
                    for index, contact in enumerate(r.first_contacts)
                },
            }
            for r in self.round_results
        ]
        return MatchResult(
            team_names=(self.teams[0].name, self.teams[1].name),
            score=(self.teams[0].score, self.teams[1].score),
            winner=self.winner,
            draw=self.is_draw,
            rounds=self.round_no,
            seed=self.seed,
            round_history=history,
            forfeits={name: list(reasons) for name, reasons in self.forfeits.items()},
            mode=self.mode,
            site_policy=self.site_policy,
            team_separation=self.team_separation,
        )

    def _finish_bot_failures(self) -> bool:
        """Завершает матч, если хотя бы один экземпляр команды отказал."""
        for team in self.teams:
            reasons = list(team.bundle.errors) if team.bundle is not None else []
            for player in team.players:
                runner = player.runner
                if runner is not None and (runner.total_errors or runner.timeouts or runner.timed_out):
                    if not any(failure["team"] == team.name and failure["player"] == player.name
                               for failure in self.bot_failures):
                        self.bot_failures.append({
                            "team": team.name, "player": player.name, "method": None,
                            "round": self.round_no, "tick": self.tick_count, "time": self.time_total,
                            "message": runner.last_error or "таймаут",
                        })
                    detail = runner.last_error.splitlines()[0] if runner.last_error else "таймаут"
                    reasons.append(f"{player.name}: {detail}")
            if reasons:
                self.forfeits[team.name] = reasons
                get_log().write(team.name, "forfeit", "; ".join(reasons))
        if not self.forfeits:
            return False
        self.finished = True
        self.is_draw = False
        surviving = [team.index for team in self.teams if team.name not in self.forfeits]
        self.winner = surviving[0] if len(surviving) == 1 else None
        return True

    def _call_bot(self, player: Player, method: str, *args, timeout=None):
        runner = player.runner
        errors, timeouts, timed_out = runner.total_errors, runner.timeouts, runner.timed_out
        if self.trace is not None:
            self.trace.write("call", tick=self.tick_count, round=self.round_no,
                             player=player.pid, method=method, state=args[0])
        try:
            try:
                result = runner.call(method, *args, timeout=timeout)
            except BotTimeout:
                if not runner.timed_out:
                    raise
                runner.dead = True
                if not runner.timeouts:
                    runner.timeouts += 1
                if not runner.last_error:
                    runner.last_error = f"превышен лимит в {method}()"
                get_log().write(player.team, method, runner.last_error)
                result = None
        finally:
            if (runner.total_errors > errors or runner.timeouts > timeouts or
                    (runner.timed_out and not timed_out)):
                self.bot_failures.append({
                    "team": player.team, "player": player.name, "method": method,
                    "round": self.round_no, "tick": self.tick_count, "time": self.time_total,
                    "message": runner.last_error,
                })
        if self.trace is not None:
            return_fields = {
                "tick": self.tick_count, "round": self.round_no, "player": player.pid,
                "method": method, "value": result, "state_after": args[0],
                "errors": runner.total_errors, "timeouts": runner.timeouts,
                "timed_out": runner.timed_out, "runner_errors": runner.errors,
                "last_error": runner.last_error, "dead": runner.dead,
                "disabled": runner.disabled,
            }
            if getattr(self.trace, "kind", "replay") == "decisions":
                return_fields["duration_ms"] = runner.last_call_duration * 1000
            self.trace.write("return", **return_fields)
        return result

    # ------------------------------------------------------------------
    # Раунды
    # ------------------------------------------------------------------
    def _start_round(self, number: int) -> None:
        if self.stuck_tracker is not None:
            self.stuck_tracker.finish_all()
        self.round_no = number
        self._recent_kills.clear()
        self.first_contacts: list[Optional[float]] = [None, None]
        self.map.reset_doors()
        self.state_builder.reset_door_knowledge()
        self.active_sites = ([self.rng.choice(self.map.sites)] if self.site_policy == "random"
                             else list(self.map.sites))
        round_rules.reset_round_timers(self.round_state, number)
        if number == config.SIDE_SWAP_AFTER + 1 and not self.sides_swapped:
            self.sides_swapped = True
            for team in self.teams:
                team.side = config.DEFENSE if team.side == config.ATTACK else config.ATTACK
                for player in team.players:
                    player.side = team.side
            self._add_event("sides", "Команды поменялись сторонами")

        for team in self.teams:
            spawns = self.map.spawns_for(team.side)
            spawn_levels = self.map.spawn_levels_for(team.side)
            for player in team.players:
                spawn = spawns[player.index % len(spawns)]
                player.side = team.side
                if player.side != config.DEFENSE:
                    player.has_defuse_kit = False
                player.spawn_at(spawn, angle_to(spawn, (self.map.width / 2, self.map.height / 2)))
                player.level = spawn_levels[player.index % len(spawns)]
                if self.loadouts is not None:
                    loadout = self.loadouts[0 if player.side == config.ATTACK else 1]
                    player.set_weapon(loadout.weapon)
                    player.ammo, player.reserve = loadout.ammo, loadout.reserve
                    player.armor, player.has_helmet = loadout.armor, loadout.helmet
                    player.money, player.has_defuse_kit = loadout.money, loadout.defuse_kit
                    player.grenades.clear()
                player.money = max(player.money, 0)
                player.plant_progress = 0.0
                player.defuse_progress = 0.0
                if player.runner is not None:
                    player.runner.new_round()

        # Очистка временных эффектов между раундами.
        self.smokes.clear()
        self.grenades.clear()
        self.decoys.clear()
        self.fires.clear()
        self.dropped_weapons.clear()
        self.tracers.clear()
        self.impacts.clear()
        self.blasts.clear()
        self.sounds.clear()
        self.chat.clear()
        self.radio.clear()
        self.killfeed.clear()

        attack_team = self.teams[0] if self.teams[0].side == config.ATTACK else self.teams[1]
        attackers = [p for p in attack_team.players if p.alive]
        carrier = (self.rng.choice(attackers) if attackers and self.mode in ("bomb", "vip")
                   and self.planted_bomb is None else None)
        for player in self.players:
            player.has_bomb = False
        if self.mode in ("hostage", "vip"):
            if not self.map.walkable_circle(*self.map.sites[0].pos, config.PLAYER_RADIUS,
                                            self.map.sites[0].level):
                raise ValueError("Точка заложника или VIP недоступна после сброса карты")
            self.hostage = (Hostage(*self.map.sites[0].pos, level=self.map.sites[0].level)
                            if self.mode == "hostage" else None)
            self.vip_id = carrier.pid if self.mode == "vip" and carrier is not None else None
            self.bomb.reset(None)
            self.bomb.state = "inactive"
        elif self.planted_bomb is not None:
            site = self.map.site_by_name(self.planted_bomb.site)
            if site is None:
                raise ValueError("Неизвестная точка заложенной бомбы")
            self.bomb.reset(None, self.planted_bomb.pos, site.level)
            self.bomb.state = "planted"
            self.bomb.site = self.planted_bomb.site
            self.bomb.timer = self.planted_bomb.timer
        elif carrier is not None:
            carrier.has_bomb = True
            self.bomb.reset(carrier.pid, carrier.pos, carrier.level)
        else:
            self.bomb.reset(None, (self.map.width / 2, self.map.height / 2))

        self.economy_history.append({
            "round": number,
            "sides": {team.name: team.side for team in self.teams},
            "players": {team.name: [player.name for player in team.players] for team in self.teams},
            "before_buy": self._economy_snapshot(),
            "after_buy": None,
            "before_award": None,
            "after_award": None,
        })
        self._add_event("round", f"Раунд {number}: закупка")
        self._bot_buy_intents()
        if not self._finish_bot_failures():
            self._bot_round_start()
            self._finish_bot_failures()
        self.economy_history[-1]["after_buy"] = self._economy_snapshot()

    def _economy_snapshot(self) -> dict:
        return {team.name: [player.money for player in team.players] for team in self.teams}

    def _bot_buy_intents(self) -> None:
        """Собирает намерения всех игроков до начала индивидуальных закупок."""
        intents = {}
        for player in self.players:
            if player.runner is None:
                continue
            intent = self._call_bot(player, "buy_intent", self.state_builder.build(player),
                                    timeout=config.BOT_SETUP_TIMEOUT)
            if intent is None:
                continue
            if isinstance(intent, str) and intent.strip().lower() in BUY_INTENTS:
                intents[player.pid] = intent.strip().lower()
            else:
                get_log().write(player.team, "buy_intent", "неверное намерение закупки")
        for player in self.players:
            player.buy_intent = intents.get(player.pid)

    def _bot_round_start(self) -> None:
        """Вызов on_round_start и buy перед началом раунда."""
        try:
            self._bot_round_start_calls()
        except BotTimeout:
            # Асинхронное исключение сторожа может прилететь после вызова.
            if not any(p.runner is not None and p.runner.timed_out for p in self.players):
                raise
            for p in self.players:
                if p.runner is not None and p.runner.timed_out:
                    p.runner.dead = True
            self._add_event("bot_timeout", "Бот превысил лимит времени")

    def _bot_round_start_calls(self) -> None:
        for player in self.players:
            runner = player.runner
            if runner is None:
                continue
            state = self.state_builder.build(player)
            self._call_bot(player, "on_round_start", state, timeout=config.BOT_SETUP_TIMEOUT)
            items = self._call_bot(player, "buy", state, timeout=config.BOT_SETUP_TIMEOUT)
            if isinstance(items, dict):
                items = items.get("items", [])
            if not isinstance(items, (list, tuple)):
                continue
            for item in list(items)[:10]:
                if self.loadouts is not None:
                    ok, reason = False, "закупка отключена сценарием"
                else:
                    ok, reason = economy.purchase(player, str(item))
                self.buy_log.append({
                    "team": player.team,
                    "player": player.name,
                    "item": str(item),
                    "ok": ok,
                    "reason": reason,
                })

    def _finish_round(self, winner_side: str, reason: str) -> None:
        if self.round_state.phase == round_rules.ENDED:
            return
        winner_team = next((t for t in self.teams if t.side == winner_side), None)
        loser_team = next((t for t in self.teams if t.side != winner_side), None)
        if winner_team is None or loser_team is None:
            return
        if self.stuck_tracker is not None:
            self.stuck_tracker.finish_all()

        self.economy_history[-1]["before_award"] = self._economy_snapshot()
        winner_team.score += 1
        winner_team.loss_streak = 0
        loser_team.loss_streak += 1
        economy.award_win(winner_team.players)
        bonus = economy.award_loss(loser_team.players, loser_team.loss_streak)
        self.economy_history[-1]["after_award"] = self._economy_snapshot()

        self.round_state.phase = round_rules.ENDED
        self.round_state.end_left = config.ROUND_END_TIME
        result = round_rules.RoundResult(
            number=self.round_state.number,
            winner_team=winner_team.index,
            winner_side=winner_side,
            reason=reason,
            score=(self.teams[0].score, self.teams[1].score),
            duration=self.round_state.duration,
            active_sites=tuple(site.name for site in self.active_sites),
            attacking_team=next(team.index for team in self.teams if team.side == config.ATTACK),
            bomb_planted=self.mode == "bomb" and self.bomb.state in ("planted", "defused", "exploded"),
            first_contacts=(self.first_contacts[0], self.first_contacts[1]),
        )
        self.round_state.result = result
        self.round_results.append(result)
        self._add_event(
            "round_end",
            f"Раунд {result.number}: {winner_team.name} — {result.reason_label}"
            f" (бонус проигравшим ${bonus})",
        )
        self._maybe_finish_match()

    def _maybe_finish_match(self) -> None:
        s0, s1 = self.teams[0].score, self.teams[1].score
        if s0 >= config.WINS_TO_WIN or s1 >= config.WINS_TO_WIN:
            self.finished = True
            self.winner = 0 if s0 > s1 else 1
        elif self.round_no >= config.MATCH_MAX_ROUNDS:
            self.finished = True
            if s0 == s1:
                self.is_draw = True
                self.winner = None
            else:
                self.winner = 0 if s0 > s1 else 1

    def _next_round(self) -> None:
        if self.finished:
            return
        self._start_round(self.round_no + 1)

    # ------------------------------------------------------------------
    # Основной тик
    # ------------------------------------------------------------------
    def tick(self) -> None:
        if self.finished:
            return
        try:
            self._tick_once()
        except BotTimeout:
            # Страховка на случай, если асинхронное исключение сторожа
            # прилетело уже после возврата из метода бота.
            if not any(p.runner is not None and p.runner.timed_out for p in self.players):
                raise
            for p in self.players:
                if p.runner is not None and p.runner.timed_out:
                    p.runner.dead = True
            self._add_event("bot_timeout", "Бот превысил лимит времени")
            self._finish_bot_failures()
        if self.trace is not None:
            self.trace.write("world", state=world_snapshot(self))

    def _tick_once(self) -> None:
        dt = config.TICK_DT
        self.tick_count += 1
        self.time_total += dt
        self.time = self.time_total

        state = self.round_state
        if state.phase == round_rules.BUY:
            state.buy_left -= dt
            if state.buy_left <= 0:
                state.buy_left = 0.0
                state.phase = round_rules.LIVE
                self._add_event("go", "В бой!")
        elif state.phase == round_rules.LIVE:
            state.duration += dt
            state.time_left = max(0.0, state.time_left - dt)
            try:
                self._update_players(dt)
            except BotTimeout:
                # Страховка на случай, если асинхронное исключение сторожа
                # прилетело уже после возврата из метода бота.
                if not any(p.runner is not None and p.runner.timed_out for p in self.players):
                    raise
                for p in self.players:
                    if p.runner is not None and p.runner.timed_out:
                        p.runner.dead = True
                self._add_event("bot_timeout", "Бот превысил лимит времени")
                self._finish_bot_failures()
            if self.finished:
                return
            combat.update_grenades(self, dt)
            for player in self.players:
                if player.alive:
                    cell = (int(player.x // self.map.tile_size), int(player.y // self.map.tile_size))
                    heatmap = self.position_heatmaps[player.team_index]
                    heatmap[cell] = heatmap.get(cell, 0) + 1
            if self.mode == "hostage":
                self._update_hostage()
            elif self.mode == "bomb":
                self._pickup_bomb()
                round_rules.tick_bomb(self, dt)
            winner = round_rules.resolve_winner(self, state)
            if winner is not None and state.phase == round_rules.LIVE:
                self._finish_round(*winner)
        elif state.phase == round_rules.ENDED:
            state.end_left -= dt
            if state.end_left <= 0 and not self.finished:
                self._next_round()

        self._decay_effects(dt)

    def _update_players(self, dt: float) -> None:
        # Таймеры и слепота.
        for player in self.players:
            if player.fire_timer > 0:
                player.fire_timer = max(0.0, player.fire_timer - dt)
            if player.reloading:
                player.reload_timer -= dt
                if player.reload_timer <= 0:
                    combat.complete_reload(player)
            if player.blind > 0:
                player.blind = max(0.0, player.blind - dt)

        self._defusing_this_tick = False
        interval = max(1, int(config.BOT_THINK_INTERVAL))
        legacy_action_order = getattr(self, "_legacy_action_order", False)
        actions = []
        for player in self.players:
            if not player.alive or player.runner is None:
                if self.stuck_tracker is not None:
                    self.stuck_tracker.finish(player.pid)
                continue
            runner = player.runner
            if runner.disabled or runner.dead:
                player.last_action = {}
                if self.stuck_tracker is not None:
                    self.stuck_tracker.finish(player.pid)
                continue
            phase = player.pid if legacy_action_order else player.index
            if (self.tick_count + phase) % interval == 0:
                state = self.state_builder.build(player)
                if self.first_contacts[player.team_index] is None and state["enemies"]:
                    self.first_contacts[player.team_index] = self.round_state.duration
                action = self._call_bot(player, "update", state)
                if isinstance(action, dict):
                    player.last_action = {
                        key: action[key] for key in CONTINUOUS_ACTION_KEYS if key in action
                    }
                    if action.get("cancel_plant"):
                        player.last_action.pop("plant", None)
                else:
                    player.last_action = {}
            else:
                action = player.last_action
            actions.append((player, action))
        if self._finish_bot_failures():
            return
        displaced = (physics.separate_teammates(
            self.players, self.map, dt, [fire for fire in self.fires if fire.until > self.time])
            if self.team_separation else set())
        if not legacy_action_order:
            # Use a separate deterministic schedule without consuming combat RNG.
            order = hashlib.blake2b(
                f"{self.seed}:{self.round_no}:{self.tick_count}".encode("ascii"),
                digest_size=2).digest()
            slots = max(self.team_sizes)
            rotation = order[1] % slots
            actions.sort(key=lambda item: (
                (item[0].index - rotation) % slots,
                item[0].team_index ^ ((order[0] >> item[0].index) & 1)))
        for player, action in actions:
            self._apply_action(player, action, dt, forced_move=player.pid in displaced)
        # Разминирование идёт, только пока кто-то его держит.
        if not self._defusing_this_tick and self.bomb.state == "planted":
            self.bomb.defuse_progress = 0.0

    # ------------------------------------------------------------------
    # Действия
    # ------------------------------------------------------------------
    def _apply_action(self, player: Player, action, dt: float, forced_move: bool = False) -> None:
        if forced_move:
            player.moving = True
            player.plant_progress = 0.0
            player.is_planting = False
            if player.is_defusing:
                self.bomb.defuse_progress = 0.0
                player.defuse_progress = 0.0
                player.is_defusing = False
        if not isinstance(action, dict) or not player.alive:
            return

        if "climb" in action:
            if self._climb_ladder(player, action["climb"]):
                if self.stuck_tracker is not None:
                    self.stuck_tracker.finish(player.pid)
                player.last_action = {}
                player.moving = True
                player.plant_progress = 0.0
                player.is_planting = False
                if player.is_defusing:
                    self.bomb.defuse_progress = 0.0
                    player.defuse_progress = 0.0
                    player.is_defusing = False
                return
            get_log().write(player.team, "climb", "лестница недоступна или переход невозможен")

        for key in ("open_door", "close_door", "breach"):
            if key in action and not self._act_on_door(player, action[key], key):
                get_log().write(player.team, key, "дверь недоступна или действие невозможно")

        if action.get("drop") and not self.drop_weapon(player):
            get_log().write(player.team, "drop", "нет оружия для сброса")
        pickup = action.get("pickup")
        if pickup is not None and pickup is not False:
            if not self.pickup_weapon(player, pickup):
                get_log().write(player.team, "pickup", "оружие недоступно для подбора")

        player.crouching = bool(action.get("crouch"))
        player.walking = bool(action.get("walk")) and not player.crouching
        player.scoped = bool(action.get("scope")) and player.has_weapon and player.weapon_key == "awp"

        # --- Прицел -----------------------------------------------------
        try:
            if "aim_angle" in action and action["aim_angle"] is not None:
                angle = float(action["aim_angle"])
                if math.isfinite(angle):
                    player.angle = angle
            elif "aim" in action and action["aim"] is not None:
                aim = action["aim"]
                if len(aim) >= 2:
                    ax, ay = float(aim[0]), float(aim[1])
                    if math.isfinite(ax) and math.isfinite(ay):
                        player.angle = angle_to(player.pos, (ax, ay))
        except (TypeError, ValueError, IndexError):
            pass

        # --- Движение ---------------------------------------------------
        moved = 0.0
        attempted = False
        start = player.pos
        try:
            move = action.get("move")
            if move is not None and len(move) >= 2:
                mx, my = float(move[0]), float(move[1])
                if math.isfinite(mx) and math.isfinite(my):
                    mx = max(-1.0, min(1.0, mx))
                    my = max(-1.0, min(1.0, my))
                    attempted = math.hypot(mx, my) > 1e-6
                    active_fires = [fire for fire in self.fires if fire.until > self.time]
                    moved = physics.move_player(player, self.map, (mx, my), dt, active_fires)
        except (TypeError, ValueError, IndexError):
            moved = 0.0
        if self.stuck_tracker is not None:
            self.stuck_tracker.observe(player, self.round_no, self.time_total, dt,
                                       attempted, moved, start)
        player.moving = moved > 0.05 or forced_move
        step_volume = min(1.0, moved / (dt * config.BASE_SPEED)) if dt > 0 else 0.0
        audible_step = player.moving and (
            not self.honest_info or step_volume >= config.STEP_MIN_SPEED_MULT
        )
        if audible_step:
            player.step_timer += dt
            if player.step_timer >= config.STEP_INTERVAL:
                player.step_timer = 0.0
                self.add_sound(player.x, player.y, "step", player.team, player.pid,
                               volume=step_volume if self.honest_info else 1.0)
        else:
            player.step_timer = 0.0

        # --- Перезарядка и стрельба ------------------------------------
        if action.get("reload"):
            combat.start_reload(player)
        shoot_requested = bool(action.get("shoot")) or bool(action.get("tap_fire"))
        if action.get("knife") and not player.is_planting and not player.is_defusing:
            combat.melee_attack(self, player)
        elif shoot_requested and not player.is_planting and not player.is_defusing:
            combat.fire_weapon(self, player)

        # --- Граната ----------------------------------------------------
        grenade_kind = action.get("throw")
        if isinstance(grenade_kind, str) and grenade_kind in GRENADES:
            try:
                thrown = combat.throw_grenade(
                    self, player, grenade_kind, action.get("throw_at"),
                    action.get("throw_force"), action.get("throw_angle"),
                    action.get("throw_fuse"),
                )
                if not thrown:
                    get_log().write(player.team, "throw", "граната недоступна")
            except (TypeError, ValueError, IndexError, KeyError, OverflowError) as exc:
                get_log().write(player.team, "throw", f"неверные параметры броска: {exc}")

        if action.get("rescue") and not self._pickup_hostage(player):
            get_log().write(player.team, "rescue", "заложник недоступен")

        # --- Бомба ------------------------------------------------------
        want_plant = bool(action.get("plant")) and not action.get("cancel_plant")
        want_defuse = bool(action.get("defuse")) or bool(action.get("defuse_tap"))
        if shoot_requested:
            want_plant = False
            want_defuse = False
        if want_plant:
            round_rules.update_plant(self, player, True, dt)
        else:
            player.plant_progress = 0.0
            player.is_planting = False
        if want_defuse:
            if not self._defusing_this_tick:
                round_rules.update_defuse(self, player, True, dt)
                if player.is_defusing:
                    self._defusing_this_tick = True
        else:
            player.defuse_progress = 0.0
            player.is_defusing = False

        # --- Сообщение команде -----------------------------------------
        text = action.get("say")
        if isinstance(text, str) and text.strip() and player.chat_count < config.BOT_MAX_CHAT_PER_ROUND:
            player.chat_count += 1
            self.add_chat(player, text.strip()[:80])

        # --- Радио ------------------------------------------------------
        # Одноразовое действие: в CONTINUOUS_ACTION_KEYS его нет, поэтому
        # оно не повторяется между решениями бота.
        if "radio" in action and not self.add_radio(player, action.get("radio")):
            get_log().write(player.team, "radio",
                            "сообщение отклонено: неверный формат или превышен лимит")

    # ------------------------------------------------------------------
    # Бомба
    # ------------------------------------------------------------------
    def _climb_ladder(self, player: Player, ladder_id) -> bool:
        if not isinstance(ladder_id, str):
            return False
        ladder = next((item for item in self.map.ladders if item.id == ladder_id), None)
        if ladder is None or player.level not in (0, 1):
            return False
        start = ladder.lower if player.level == 0 else ladder.upper
        end = ladder.upper if player.level == 0 else ladder.lower
        tile = self.map.tile_size
        start_pos = ((start[0] + 0.5) * tile, (start[1] + 0.5) * tile)
        end_pos = ((end[0] + 0.5) * tile, (end[1] + 0.5) * tile)
        next_level = 1 - player.level
        if (v_dist(player.pos, start_pos) > config.LADDER_INTERACT_RADIUS or
                not self.map.walkable_circle(*end_pos, config.PLAYER_RADIUS, next_level) or
                not physics.fire_path_clear(self.map, player.pos, end_pos, config.PLAYER_RADIUS,
                                            [fire for fire in self.fires if fire.until > self.time])):
            return False
        player.x, player.y = end_pos
        player.level = next_level
        self.add_sound(*end_pos, "step", player.team, player.pid)
        return True

    def collapse(self, support: Cover, owner: Optional[Player]) -> None:
        cells = set(support.collapse_cells)
        tile = self.map.tile_size
        for victim in self.players:
            if victim.alive and any(
                    circle_rect_overlap(victim.pos, config.PLAYER_RADIUS,
                                        (c * tile, r * tile, tile, tile)) for c, r in cells):
                combat.apply_damage(self, victim, victim.hp + 1, owner, "Обвал", "collapse",
                                    armor_pen=1.0)

        def buried(pos):
            return (int(pos[0] // tile), int(pos[1] // tile)) in cells

        def safe_position(pos, level):
            candidates = [
                ((c + 0.5) * tile, (r + 0.5) * tile)
                for r, row in enumerate(self.map.tiles) for c, _ in enumerate(row)
                if self.map.walkable_circle((c + 0.5) * tile, (r + 0.5) * tile,
                                            config.PLAYER_RADIUS, level)
            ]
            if not candidates:
                raise RuntimeError(f"Нет безопасной клетки для этажа {level}")
            return min(candidates, key=lambda point: (v_dist(pos, point), point[1], point[0]))

        if self.bomb.state == "dropped" and buried(self.bomb.pos):
            self.bomb.x, self.bomb.y = safe_position(self.bomb.pos, self.bomb.level)
        hostage = self.hostage
        if hostage is not None and not hostage.rescued:
            if hostage.carrier is not None:
                carrier = self.player_by_id(hostage.carrier)
                if carrier is not None and not carrier.alive:
                    hostage.x, hostage.y, hostage.level = carrier.x, carrier.y, carrier.level
                    hostage.carrier = None
            if hostage.carrier is None and buried(hostage.pos):
                hostage.x, hostage.y = safe_position(hostage.pos, hostage.level)
        weapons = []
        for item in self.dropped_weapons:
            if buried(item.pos):
                x, y = safe_position(item.pos, item.level)
                item = replace(item, x=x, y=y)
            weapons.append(item)
        self.dropped_weapons = weapons

    def _pickup_hostage(self, player: Player) -> bool:
        hostage = self.hostage
        if (self.mode != "hostage" or hostage is None or hostage.rescued or
                hostage.carrier is not None or player.side != config.DEFENSE or
                (player.level != hostage.level and not getattr(self, "_legacy_object_levels", False)) or
                not player.alive or v_dist(player.pos, hostage.pos) > config.HOSTAGE_INTERACT_RADIUS or
                not self.map.los_clear(player.pos, hostage.pos, self.smokes)):
            return False
        hostage.carrier = player.pid
        hostage.x, hostage.y = player.pos
        hostage.level = player.level
        return True

    def _update_hostage(self) -> None:
        hostage = self.hostage
        if hostage is None or hostage.carrier is None:
            return
        carrier = self.player_by_id(hostage.carrier)
        if carrier is None:
            raise RuntimeError("Не найден сопровождающий заложника")
        hostage.x, hostage.y = carrier.pos
        hostage.level = carrier.level
        if not carrier.alive:
            hostage.carrier = None
        elif (v_dist(carrier.pos, self.map.defense_spawns[0]) <= config.HOSTAGE_RESCUE_RADIUS
              and (carrier.level == self.map.spawn_levels_for(config.DEFENSE)[0] or
                   getattr(self, "_legacy_object_levels", False))
              and self.map.los_clear(carrier.pos, self.map.defense_spawns[0])):
            hostage.rescued = True

    def _act_on_door(self, player: Player, door_id, action: str) -> bool:
        if not isinstance(door_id, str):
            return False
        door = next((item for item in self.map.doors if item.id == door_id), None)
        if (door is None or v_dist(player.pos, door.pos) > config.DOOR_INTERACT_RADIUS or
                (player.level != door.level and not getattr(self, "_legacy_door_levels", False))):
            return False
        if not self.map.los_clear(player.pos, door.pos, (), ignored_door=door):
            return False
        if door.state == "broken":
            return False
        state = {"open_door": "open", "close_door": "closed", "breach": "broken"}[action]
        if state == "closed" and any(
                other.alive and circle_rect_overlap(other.pos, config.PLAYER_RADIUS, door.rect)
                for other in self.players):
            return False
        if state != door.state:
            self.map.set_door_state(door, state)
            self.add_sound(*door.pos, "breach" if state == "broken" else "door",
                           player.team, player.pid)
        self.state_builder.remember_door(player, door)
        return True

    def drop_weapon(self, player: Player) -> bool:
        """Перемещает оружие игрока на землю, сохраняя боезапас."""
        if not player.has_weapon:
            return False
        self.weapon_seq += 1
        self.dropped_weapons.append(DroppedWeapon(
            self.weapon_seq, player.x, player.y, player.weapon_key, player.ammo, player.reserve,
            player.level,
        ))
        player.has_weapon = False
        player.scoped = False
        player.weapon_key = DEFAULT_WEAPON
        player.ammo = player.reserve = 0
        player.reloading = False
        player.reload_timer = 0.0
        return True

    def pickup_weapon(self, player: Player, selection) -> bool:
        """Подбирает ближайшее или выбранное оружие в пределах досягаемости."""
        if not player.alive or not (selection is True or
                                    (type(selection) is int and selection > 0)):
            return False
        candidates = [
            item for item in self.dropped_weapons
            if (selection is True or item.id == selection)
            and (item.level == player.level or getattr(self, "_legacy_interactions", False))
            and v_dist(player.pos, item.pos) <= config.WEAPON_PICKUP_RADIUS
            and self.map.los_clear(player.pos, item.pos)
        ]
        if not candidates:
            return False
        chosen = min(candidates, key=lambda item: (v_dist(player.pos, item.pos), item.id))
        self.dropped_weapons.remove(chosen)
        cooldown = player.fire_timer
        self.drop_weapon(player)
        player.set_weapon(chosen.weapon_key)
        player.ammo, player.reserve = chosen.ammo, chosen.reserve
        player.fire_timer = cooldown
        return True

    def drop_bomb(self, player: Player) -> None:
        player.has_bomb = False
        self.bomb.state = "dropped"
        self.bomb.carrier = None
        self.bomb.x, self.bomb.y = player.pos
        self.bomb.level = player.level
        self.bomb.site = None
        self.bomb.timer = config.BOMB_TIMER
        self.bomb.defuse_progress = 0.0
        self._add_event("bomb_dropped", "Бомба сброшена")
        self.add_sound(player.x, player.y, "bomb_drop", player.team, player.pid)

    def _pickup_bomb(self) -> None:
        if self.bomb.state != "dropped":
            return
        for player in self.players:
            if not player.alive or player.side != config.ATTACK:
                continue
            if player.level != self.bomb.level and not getattr(self, "_legacy_object_levels", False):
                continue
            if v_dist(player.pos, self.bomb.pos) <= config.BOMB_PICKUP_RADIUS:
                self.bomb.state = "carried"
                self.bomb.carrier = player.pid
                player.has_bomb = True
                self._add_event("bomb_pickup", f"{player.name} подобрал бомбу")
                return

    def explode_bomb(self, x: float, y: float) -> None:
        combat.explode_bomb(self, x, y)

    # ------------------------------------------------------------------
    # Эффекты и события
    # ------------------------------------------------------------------
    def add_sound(self, x: float, y: float, kind: str, team: str, pid: int,
                  volume: float = 1.0) -> None:
        self.sound_seq += 1
        self.sounds.append({
            "id": self.sound_seq,
            "x": x, "y": y, "kind": kind, "team": team,
            "pid": pid, "t": self.time_total, "volume": volume,
        })
        if len(self.sounds) > 200:
            self.sounds = self.sounds[-200:]

    def add_tracer(self, start: Tuple[float, float], end: Tuple[float, float],
                   side: str, hit: bool) -> None:
        self.tracers.append({
            "x1": start[0], "y1": start[1], "x2": end[0], "y2": end[1],
            "side": side, "hit": hit, "ttl": 0.12, "max": 0.12,
        })

    def add_impact(self, pos: Tuple[float, float], kind: str) -> None:
        self.impacts.append({"x": pos[0], "y": pos[1], "kind": kind, "ttl": 0.35})

    def add_blast(self, x: float, y: float, radius: float, kind: str) -> None:
        self.blasts.append({
            "x": x, "y": y, "r": radius, "kind": kind, "ttl": 0.55, "max": 0.55,
        })

    def add_kill(self, killer: Optional[Player], victim: Player,
                 weapon_name: str, cause: str) -> None:
        self._recent_kills = [entry for entry in self._recent_kills
                              if self.time_total - entry[0] <= config.TRADE_WINDOW]
        if killer is not None and killer.team_index != victim.team_index:
            if any(previous_killer == victim.pid and
                   self.players_by_id[previous_victim].team_index == killer.team_index
                   for _, previous_killer, previous_victim in self._recent_kills):
                self.trade_kills[killer.team_index] += 1
                self.trade_deaths[victim.team_index] += 1
            self._recent_kills.append((self.time_total, killer.pid, victim.pid))
        self.killfeed.append({
            "killer": killer.name if killer else "—",
            "victim": victim.name,
            "weapon": weapon_name,
            "killer_side": killer.side if killer else None,
            "victim_side": victim.side,
            "ttl": 6.0,
        })
        if len(self.killfeed) > 8:
            self.killfeed = self.killfeed[-8:]
        self._add_event("kill", f"{killer.name if killer else '—'} → {victim.name} ({weapon_name})")
        participants = [p for p in (killer, victim) if p is not None]
        self.events[-1]["visible_to"] = {
            observer.pid for observer in self.players
            if all(p.side == observer.side
                   or self.state_builder._player_visibility(observer, p)[0]
                   for p in participants)
        }

    def add_chat(self, player: Player, text: str) -> None:
        self.chat.append({
            "team": player.team, "sender": player.name,
            "side": player.side, "text": text, "t": self.time_total,
        })
        if len(self.chat) > 60:
            self.chat = self.chat[-60:]

    def add_radio(self, player: Player, payload) -> bool:
        """Структурированное сообщение команде.

        Движок проверяет только формат (тип, размер, конечность чисел),
        но **не** правдивость: бот может соврать. Доверять ли радио —
        решение получателя.
        """
        stats = self.radio_stats[player.team_index]
        stats["attempted"] += 1
        accepted = self._accept_radio(player, payload)
        if accepted:
            stats["accepted"] += 1
            kind = payload["type"]
            stats["types"][kind] = stats["types"].get(kind, 0) + 1
        return accepted

    def _accept_radio(self, player: Player, payload) -> bool:
        if not isinstance(payload, dict):
            return False
        kind = payload.get("type")
        if not isinstance(kind, str) or kind not in RADIO_TYPES:
            return False
        if player.radio_count >= config.RADIO_MAX_PER_ROUND:
            return False
        if self.time_total - player.radio_time < config.RADIO_COOLDOWN:
            return False

        data: Dict[str, object] = {"type": kind}
        if "site" in payload:
            site = payload["site"]
            if (not isinstance(site, str) or
                    self.map.site_by_name(site.strip().upper()) is None):
                return False
            data["site"] = site.strip().upper()
        if "count" in payload:
            count = payload["count"]
            if not isinstance(count, (int, float)) or isinstance(count, bool):
                return False
            try:
                value = float(count)
            except OverflowError:
                return False
            if not math.isfinite(value):
                return False
            data["count"] = max(0, min(9, int(value)))
        if "pos" in payload:
            pos = payload["pos"]
            if not isinstance(pos, (tuple, list)) or len(pos) < 2:
                return False
            try:
                px, py = float(pos[0]), float(pos[1])
            except (TypeError, ValueError, OverflowError):
                return False
            if (not math.isfinite(px) or not math.isfinite(py)
                    or not 0.0 <= px <= self.map.width or not 0.0 <= py <= self.map.height):
                return False
            data["pos"] = (px, py)
        if "note" in payload:
            note = payload["note"]
            if not isinstance(note, str):
                return False
            if note.strip():
                data["note"] = note.strip()[:60]

        player.radio_count += 1
        player.radio_time = self.time_total
        self.radio_seq += 1
        message = {
            "id": self.radio_seq,
            "kind": "radio",
            "type": kind,
            "team": player.team,
            "side": player.side,
            "sender": player.name,
            "sender_id": player.pid,
            "data": data,
            "t": self.time_total,
            "deliver_at": self.time_total + config.RADIO_DELAY,
            "priority": RADIO_PRIORITY[kind],
        }
        self.radio.append(message)
        team_messages = [msg for msg in self.radio if msg["team"] == player.team]
        if len(team_messages) > config.RADIO_MAX_PER_MATCH_TEAM:
            self.radio.remove(team_messages[0])
        return True

    def add_bomb_event(self, kind: str, player: Optional[Player], site: str) -> None:
        texts = {
            "planted": f"Бомба заложена на точке {site}" + (f" ({player.name})" if player else ""),
            "defused": f"Бомба разминирована" + (f" ({player.name})" if player else ""),
            "exploded": "Бомба взорвалась!",
        }
        self._add_event(kind, texts.get(kind, kind))
        self.add_sound(self.bomb.x, self.bomb.y, kind, player.team if player else "",
                       player.pid if player else -1)

    def _add_event(self, kind: str, text: str) -> None:
        self.events.append({
            "type": kind, "text": text, "t": self.time_total,
        })
        if len(self.events) > 60:
            self.events = self.events[-60:]

    def _decay_effects(self, dt: float) -> None:
        for collection in (self.tracers, self.impacts, self.blasts, self.killfeed):
            for item in collection:
                item["ttl"] -= dt
            collection[:] = [item for item in collection if item["ttl"] > 0]
        for smoke in self.smokes:
            pass
        self.smokes[:] = [s for s in self.smokes if s.until > self.time_total]
        self.sounds[:] = [s for s in self.sounds if self.time_total - s["t"] <= 2.0]
        self.chat[:] = [m for m in self.chat if self.time_total - m["t"] <= 20.0]
        self.events[:] = [e for e in self.events if self.time_total - e["t"] <= 20.0]

    # ------------------------------------------------------------------
    # Утилиты
    # ------------------------------------------------------------------
    def alive_players(self, side: Optional[str] = None) -> List[Player]:
        if side is None:
            return [p for p in self.players if p.alive]
        return [p for p in self.players if p.alive and p.side == side]

    def run_to_end(self, max_ticks: int = 200_000) -> MatchResult:
        ticks = 0
        while not self.finished and ticks < max_ticks:
            self.tick()
            ticks += 1
        if not self.finished:
            self.finished = True
            s0, s1 = self.teams[0].score, self.teams[1].score
            self.winner = 0 if s0 > s1 else 1 if s1 > s0 else None
            self.is_draw = s0 == s1
        return self.result()

    def close(self) -> None:
        if self.trace is not None:
            self.trace.close()
        for player in self.players:
            if player.runner is not None:
                player.runner.close()

    def write_trace_result(self) -> None:
        if self.trace is None or self._trace_result_written or not self.finished:
            return
        self.trace.write("result", result=self.result().to_dict(),
                         bot_failures=self.bot_failures)
        self._trace_result_written = True
        self.trace.close()
