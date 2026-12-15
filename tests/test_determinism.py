import time
import unittest

from engine import config
from engine.match import Match
from tests.helpers import PairBot, make_match, make_spec


def snapshot(match: Match):
    return {
        "tick": match.tick_count,
        "round": match.round_no,
        "phase": match.phase,
        "score": (match.teams[0].score, match.teams[1].score),
        "bomb": (match.bomb.state, round(match.bomb.x, 4), round(match.bomb.y, 4)),
        "players": [
            (p.name, round(p.x, 5), round(p.y, 5), p.hp, p.armor, p.ammo,
             p.alive, p.kills, p.deaths, p.weapon_key, p.has_bomb)
            for p in match.players
        ],
        "history": [(r.number, r.winner_team, r.reason) for r in match.round_results],
    }


class DeterminismTests(unittest.TestCase):
    def test_fixed_tick_advances_exactly_one_step(self):
        match = make_match(seed=1)
        self.assertEqual(match.tick_count, 0)
        match.tick()
        self.assertEqual(match.tick_count, 1)
        self.assertAlmostEqual(match.time_total, config.TICK_DT)
        self.assertAlmostEqual(match.time, config.TICK_DT)
        match.close()

    def test_same_seed_same_world(self):
        first = make_match(team_size=2, seed=2024, bot_class=PairBot)
        second = make_match(team_size=2, seed=2024, bot_class=PairBot)
        try:
            for _ in range(1800):
                first.tick()
                second.tick()
            self.assertEqual(snapshot(first), snapshot(second))
        finally:
            first.close()
            second.close()

    def test_bot_calls_do_not_depend_on_wall_clock(self):
        # Реальные паузы между тиками не влияют на симуляцию: она живёт
        # на фиксированном шаге и не использует time.time().
        slow = make_match(seed=99, bot_class=PairBot)
        replay = make_match(seed=99, bot_class=PairBot)
        try:
            for index in range(600):
                slow.tick()
                if index % 100 == 0:
                    time.sleep(0.002)
            for _ in range(600):
                replay.tick()
            self.assertEqual(snapshot(slow), snapshot(replay))
        finally:
            slow.close()
            replay.close()

    def test_teams_have_unique_names_and_players(self):
        spec_a = make_spec("alpha", PairBot)
        spec_b = make_spec("beta", PairBot)
        match = Match(spec_a, spec_b, team_size=3, seed=5)
        try:
            names = [p.name for p in match.players]
            self.assertEqual(len(names), 6)
            self.assertEqual(len(set(names)), 6)
            self.assertEqual([p.pid for p in match.players], list(range(6)))
            self.assertEqual(len(match.players_by_id), 6)
            self.assertEqual(match.teams[0].side, config.ATTACK)
            self.assertEqual(match.teams[1].side, config.DEFENSE)
        finally:
            match.close()


if __name__ == "__main__":
    unittest.main()
