# Top-Down Tactics

**English** | [Русский](README.ru.md) | [简体中文](README.zh-CN.md)

[Release notes](RELEASE_NOTES.md)

A top-down tactical shooter for **bots versus bots**. Players do not control
characters; they watch Python programs compete in single matches or a
round-robin tournament with standings, a protocol, and a winner screen.

- Two teams of 3 or 5 bots; first to 11 round wins, at most 20 rounds.
  Sides switch after round 10; 10:10 is a draw.
- A 1280×768 map decorated as Verona, Italy, with cobblestones, tiled roofs,
  stone walls, cafés, fountains, cypresses, and lamps.
- Solid and penetrable walls, bombsites A and B, planting and defusing.
- Counter-Strike-style economy: $800 starting money; rewards for kills,
  wins, losses, planting, and defusing; pistols, SMGs, rifles, AWP, armor,
  HE, smoke, and flash grenades.
- Fog of war: each bot has its own 110° field of view, wall raycasts, smoke,
  hearing, and teammate reports.
- Navigation accounts for player radius; a stuck bot attempts to slide around
  obstacles. Spread, hit probability, and the first wall on the aim line are
  available to bots. Every player has a knife and can notice nearby enemies.
- Bots are trusted and run in the game's process. An error or timeout by any
  player results in a technical loss for that team.
- Round-robin tournament: 3/1/0 points, round-difference tie-break, speed
  controls, and a protocol in `reports/`.
- Deterministic simulation at a fixed 60 Hz, independent of display FPS and
  playback speed. The window scales and the camera supports zoom and panning.

## Development plan

The project tests logic, mathematics, tactics, and creative thinking rather
than just reaction speed. See [PLAN.md](PLAN.md) for the development plan.
Anti-cheat sandboxing is outside the current scope.

## Installation

Python 3.10+ and `pygame-ce` are required (tested with Python 3.13).

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

`pygame-ce` is imported as `pygame`. Do not install classic `pygame` and
`pygame-ce` together.

## Launch and controls

```bash
python main.py
```

The startup logo is loaded from `ui/assets/logo.png`, displayed for two
seconds, then faded out. The menu background comes from
`ui/assets/menu_background.jpg`, scaled without distortion and center-cropped.
If either file cannot be loaded, a warning is emitted and the logo is skipped
or the standard background is used.

The main menu offers a single match, a tournament, or exit. The flag at the
top right selects English (default), Russian, Simplified Chinese, Japanese,
German, French, or Spanish. The choice persists in the per-user settings file:
`%APPDATA%\TopDownTactics\settings.json` on Windows, or
`$XDG_CONFIG_HOME/TopDownTactics/settings.json` (default
`~/.config/TopDownTactics/settings.json`) elsewhere. Chinese and Japanese
need installed system fonts with the corresponding characters; a warning is
emitted when none is found. Console output, reports, and bot-authored
messages are not translated.

| Screen | Controls |
|---|---|
| Anywhere | `F11`, `F`, or `Alt+Enter`: fullscreen |
| Menu | `Enter`: match; `T`: tournament; `Esc`: exit |
| Team selection | click cards; `M`: random opponents; `S`: team size; `Enter`: start |
| Tournament selection | click rows; select all/none; `S`: team size; `Enter`: start |
| Team/tournament selection | wheel, `PgUp`/`PgDn`, `Home`/`End`, or list buttons: browse teams |
| Match/tournament | `1`, `2`, `5`: playback speed; `0`: instant; `Space`: pause; `Esc`: menu |
| Camera | wheel or `+`/`-`: zoom; arrows or `WASD`: pan; drag with right/middle mouse; `C`/`Home`: center |
| Single match | `R`: restart with the same teams and seed |
| Tournament | `P`: save protocol; after the final, `Enter`: new tournament |

Matches start at real-time speed. Changing playback speed only changes how
many fixed simulation ticks are calculated per frame. The window starts
maximized with the normal window frame and taskbar, and can be resized.
The logical 1600×800 canvas preserves its proportions; black bars may appear.
The match view shows the map, objectives, players, health, armor, weapons,
vision, shots, explosions, score, timer, roster, kill feed, and chat. Tournament
standings and progress appear on the right. Camera zoom does not scale the
top bar or sidebar.

## Console mode

The GUI is optional; console modes are useful for bot debugging and CI.

```bash
python main.py --list-bots
python main.py --match my_bot ak_bot --size 5 --seed 42
python main.py --tournament
python main.py --tournament --teams my_bot,ak_bot,awp_bot --size 3
python main.py --bench-ladder random_bot greedy_bot turtle_bot rusher_bot --seed 42
```

| Flag | Meaning |
|---|---|
| `--list-bots` | List teams and loading errors |
| `--match A B` | Run one match |
| `--stuck-report [PATH]` | Report movement attempts without progress for `--match` |
| `--trace PATH` | Save JSONL observations and bot responses for `--match` |
| `--verify-trace PATH` | Replay a trace and verify observations and result |
| `--feedback-report TRACE` | Build a local analysis package from a completed trace |
| `--analyze-losses TRACE` | Stream a report on lost rounds |
| `--tournament` | Run a round-robin tournament |
| `--tournament-maps PATH` | JSON map pool for tournament or GUI pick/ban |
| `--teams A,B,C` | Select tournament teams |
| `--size 3\|5` | Bots per team |
| `--seed N` | Fixed seed |
| `--legacy-info` | Use the previous information model in GUI, match, or tournament |
| `--mode bomb\|hostage\|vip` | Bomb (default), hostage rescue, or VIP escort |
| `--site-policy all\|random` | All bombsites or one random active site each round |
| `--team-separation` | Enable gentle separation of overlapping teammates |
| `--bench A B` | Compare teams in regular matches, swapping sides |
| `--bench-ladder A B ...` | Compare every selected pair and build a shared Elo ladder |
| `--bench-seeds N` | Number of seeds (default 20) |
| `--bench-scenarios PATH` | External JSON scenario set |
| `--bench-suite` | Built-in duel, eco, post-plant, retake, execute, fake, 1v2, and 3v5 situations |

Console matches run without playback delays. Results and report/protocol paths
are printed when they finish.

With `--tournament-maps PATH`, captains alternately ban maps until one remains.
The pool has the same format as `--bench-scenarios`, including lineups and
loadouts. A bot without `map_veto` chooses a ban pseudorandomly using the seed;
an error, timeout, or invalid choice causes a technical loss. The protocol
records the choices, their source, and the selected scenario's SHA-256. See
[BOT_API_DOCS.md](BOT_API_DOCS.md) for the bot contract.

`--team-separation` is available in the GUI, matches, tournaments, and
benchmarks; it is off by default. Overlapping teammates move apart at up to
40 px/s per player without crossing walls or fire. Forced movement interrupts
planting and defusing.

`--match A B --stuck-report [PATH]` creates a new report, by default
`reports/stuck_report.md`; it does not overwrite existing files. An episode
is a movement command with less than 0.05 px progress per tick for at least
0.6 seconds. The report does not infer a cause.

`--trace PATH` creates a new JSONL file and does not overwrite one. Its version
1 header contains match parameters and the initial map. `call`/`return` pairs
record bot observations, replies, and state after the call. `world` records
the initial world and every tick, including RNG and player knowledge; bot
memory and derived caches are not saved. The final `result` contains the
outcome and errors. `--verify-trace PATH` replays without the original bots
and checks world snapshots, observations, call order, and result, using the
same engine version and settings. Creation errors and errors/timeouts during
calls are replayed; a late asynchronous timeout outside a call might not be.
Interrupted traces lack `result`; bot responses must be JSON serializable.

The GUI's **Settings** screen controls automatic local match logs: **Off**
(default), **Bot decisions** (exact observations, responses, runtime status,
and result), or **Full replay** (also records every world tick and supports
`--verify-trace`). Tournament matches can be included separately. Logs are
written to `reports/`; no data is sent anywhere. Use
`python main.py --feedback-report reports/match_....jsonl` to turn a completed
log into a local JSON package for review. Decision logs omit per-tick world
snapshots and cannot be verified as full replays. Their `duration_ms` measures
time spent inside each bot method; the feedback package summarizes `update`
call mean, p95, and maximum. Compare that timing with the returned movement
action and subsequent positions to distinguish slow decisions from blocked
movement.

`python main.py --analyze-losses reports\match_....jsonl` streams a new
`.losses.json` beside the trace without overwriting existing files. Round
outcomes are separate from suspicious episodes sampled about once per game
second; inactivity and movement without progress do not prove a loss's cause.
For interrupted full replays only rounds completed in the last snapshot count;
interrupted decision logs cannot establish completed rounds. `aegis_bot` targets
the bomb mode. After planting, it spreads out, reacts to enemy steps and shots,
and remembers a previously seen bomb position and defuse sound. Its coordinated
site choices and guard positions vary between rounds; it can hold a clear view
of the bomb instead of rushing a defuse sound. It also buys and uses HE grenades.
It does not reveal hidden information or
guarantee a win. Compare improvements against the same opponents and seeds on
both sides.

In `--mode hostage`, CT escorts a hostage from the first site to the CT spawn
zone; T wins on timeout. In `--mode vip`, T escorts the selected VIP to the
first site; CT wins if the VIP dies or time expires. These modes work both
headlessly and in the GUI. Bot actions and visibility are documented in
[BOT_API_DOCS.md](BOT_API_DOCS.md).

For example, `python main.py --match my_bot ak_bot --mode hostage` runs a
headless hostage match; `python main.py --mode hostage` opens the GUI in
that mode.

## Benchmark and telemetry

For example, `python main.py --bench my_bot ak_bot --seed 42` runs two matches
per seed for 20 seeds and saves a JSON report. Win rate includes a 95%
bootstrap interval over seed pairs; an interval is not calculated for one
seed. `greedy_bot` pursues visible opponents, `turtle_bot` holds a position,
and `scripted_strong_bot` coordinates attack sites, distributes defense, and
reports contacts. Its name is not proof of strength: measure it separately.

Each pair and scenario starts at Elo 1500 and updates after each match with
K=32, including single technical losses but excluding double forfeits. The
report stores `elo_initial`, `elo_k`, `elo_matches`, `summary[team].elo`,
and ratings before and after each match. Runs and scenarios are independent;
match order affects Elo. `--bench-ladder` also maintains shared ratings across
the selected pairs: `ratings` gives final values, `pairings` contains pair
reports, and `ladder_elo` contains before/after values. Team order affects
this ladder. With a scenario suite or external set, each scenario has a
separate ladder.

Ordinary win rates and results include technical losses. `clean_seed_pairs`,
`clean_matches`, `clean_win_rate`, and `clean_win_rate_ci95` exclude an
entire seed pair if either match has an error, timeout, or technical loss.
The rate is `null` if no clean pair exists.

The JSON report defines:

- `decisions` per team: `calls` and `duration_ms` for `update` calls, including
  errors and timeouts. `decision_calls`, `decision_duration_ms`, and the
  call-weighted `decision_mean_ms` summarize them. The mean is `null` when
  there are no calls and depends on operating-system load.
- `round_wins`, `spending_per_round_win`, and `grenades_per_round_win`: total
  round wins, all successful spending per win, and all grenade throws per
  win. They include incomplete matches and are `null` when there are no
  wins; they do not prove that spending or throws caused a victory.
- `planted_rounds`, `planted_round_wins`, and `plant_conversion`: completed
  attacking rounds with a plant, wins in those rounds, and their ratio.
  Scenarios starting with a planted bomb count; unfinished rounds do not.
  The ratio is `null` if there were no plants.
- `rounds_with_contact` and `first_contact_mean_seconds`: the first `update`
  in which a living bot personally sees an enemy, measured in simulated
  seconds from the live phase. The mean covers completed rounds with contact
  only and is `null` otherwise; hearing and radio are not visual contact.
- `matches[].heatmaps`: per-team `[column, row, samples]` triples on a 40×24
  grid. Each living player contributes once per live tick after movement and
  grenades, including unfinished rounds up to a forfeit. `position_samples`
  is the total, `visited_zone_match_total` sums unique cells per match, and
  `map_coverage_fraction_mean` averages the fraction of all 960 cells,
  including walls. Grid and tick parameters are in `heatmap`.
- A trade is a kill of an enemy who killed the killer's teammate in the same
  round within the previous five simulated seconds. Distance and intent are
  not inferred. `trade_kills`, `trade_deaths`, and `trade_ratio` include events
  before a forfeit; the ratio is `null` with no trade deaths. The window is
  recorded in `trade_window_seconds`.
- `radio_attempted`, `radio_accepted`, `radio_rejected`, and `radio_types`
  count attempts and accepted messages, including before a forfeit. Acceptance
  does not prove delivery or use.
- `information_use_ratio` and `decision_quality` are `null`: an action alone
  does not establish what information influenced it or which action was
  optimal. Decision quality is deferred to a future release.
- `matches[].economy_history` records side, player names, and money before and
  after buying (`before_buy`, `after_buy`) and awards (`before_award`,
  `after_award`) for each started round. Player order follows the team roster;
  missing award snapshots after a forfeit are `null`.
- `matches[].bot_failures` records the team, player, method, and message for
  loading, construction, setup, and call failures. Round, tick, and simulated
  time are `null` before a match; the method is `null` if a late timeout's
  method is unknown. Exception details may include a traceback.

## Scenarios and maps

Use `--bench-scenarios C:\path\scenarios.json` for an external set, or
`python main.py --bench my_bot ak_bot --bench-suite --seed 42` for eight
built-in situations:

- `duel`: 1v1 near A; `eco`: pistols, no armor or buying.
- `post_plant`: bomb on A with 20 seconds, 3v3; `retake`: the same at 2v3.
- `execute`: 3v3 attacking and defending near A; `fake`: 3v3 split between
  A and B, with both sites available. `fake` neither forces nor scores intent.
- `1v2` and `3v5`: asymmetric lineups at standard spawns.

Each is a full match with the initial conditions repeated every round; team
sizes remain with teams after side switches. The suite requires bomb mode and
`--site-policy all`.

The JSON is an object with `format_version: 1` and a nonempty `scenarios`
array. Each scenario has a unique `name`, 24×40 `tiles` (0 floor, 1 wall,
2 penetrable wall), `attack_spawns` and `defense_spawns` coordinate arrays,
and `sites` containing unique uppercase Latin `name`, `pos: [x, y]`, and
`radius`. A and B are required; additional sites are allowed. Positions are
pixels and each tile is 32 px. Each side needs enough spawn points for its
team. Scenarios are validated before play and each report includes a SHA-256.

Optional scenario fields:

- `levels`: a 24×40 grid of 0/1 indicating upper-floor surfaces; the lower
  floor remains underneath. `ladders` contains entries such as
  `{"id":"stairs","lower":[c,r],"upper":[c,r]}`. Ordinary movement cannot
  leave the upper floor; use `{"climb":"stairs"}` at a landing.
  `attack_spawn_levels` and `defense_spawn_levels` specify each spawn's
  floor; site `level` is 0 or 1. All default to 0. `nav` is for the bot's
  floor, and `Navigator.action` routes between floors. Knife, pickup, and
  objective interactions require the same floor. Doors are controlled from
  their specified floor (default 0); closed doors block both floors in
  projection. Upper platforms, ladders, and player floor numbers are shown in
  the GUI; overlapping upper-floor players are offset and connected to their
  actual position. Replay files preserve these details.
- `covers`, for example `{"id":"pillar","cell":[21,2],"material":"support",
  "collapse_cells":[[22,2]]}`: destroying a support blocks the listed cells
  on both floors until the next round and kills players intersecting them.
  Bombs, weapons, and hostages move to the nearest geometrically free cell on
  the same floor. Collapse cells cannot overlap bombsites or other dynamic
  objects; a free cell must remain on each existing floor after all possible
  collapses. Under honest information, rubble and navigation changes are
  disclosed only after observation.
- `team_sizes: {"attack":3,"defense":5}` overrides `--size` with 1–5 players
  per initial side. Sizes stay with teams after switching sides and the
  paired match swaps the advantage. Both spawn lists must accommodate the
  larger team. Actual sizes appear in `initial_side_sizes`.
- `planted_bomb: {"site":"A","pos":[x,y],"timer":20}` starts every round
  with a planted bomb and no planting reward; its timer starts after buying.
  Its position must be reachable and inside the site; the timer must be
  positive and no longer than normal. Only bomb mode with all sites is
  supported.
- `loadouts` fixes a weapon, ammo, reserve, armor, helmet, money, and defuse
  kit for each side, for example `{"attack":{"weapon":"glock","ammo":3,
  "reserve":2,"armor":0,"helmet":false,"money":0,"defuse_kit":false},
  "defense":{"weapon":"p250","ammo":5,"reserve":1,"armor":0,
  "helmet":false,"money":0,"defuse_kit":false}}`. Both sides need every
  field, within the game's limits. There are no grenades or purchases;
  pickups and rewards still work. Loadouts follow sides after a switch.
  Without them, the regular economy applies.
- `doors`, for example `{"id":"door_1","cell":[21,2],"state":"closed"}`:
  the cell must be empty; state is `open` (default) or `closed`. Optional
  `kind` is `door` (default) or `window`; a closed window allows sight and
  bullets but blocks movement. Doors reset each round and are match-local.
- Other `covers` include `{"id":"crate","cell":[21,2],"material":"wood"}`;
  supported materials are `wood`, `plaster`, `barrel`, `gas`, and `alarm`.
  Barrels and gas cylinders explode; alarms make noise. IDs and cells for
  dynamic objects must be unique; objects reset each round.

`--site-policy random` reproducibly picks one active bombsite per round and
records it in the results. To save the standard map as an external scenario:

```python
import json
from pathlib import Path
from engine.map import GameMap

m = GameMap()
scenario = {
    "name": "standard",
    "tiles": m.tiles,
    "attack_spawns": m.attack_spawns,
    "defense_spawns": m.defense_spawns,
    "sites": [{"name": s.name, "pos": s.pos, "radius": s.radius} for s in m.sites],
}
Path("scenarios.json").write_text(json.dumps({
    "format_version": 1, "scenarios": [scenario],
}), encoding="utf-8")
```

## Your own bots

Each `.py` file in `bots/` is a team named after the file. A minimal bot:

```python
from engine import bot_api as api


class Bot:
    def update(self, state):
        enemy = api.closest_enemy(state)
        if enemy is None:
            return {"move": (0.0, 0.0)}
        return {"aim": enemy["pos"], "shoot": True}
```

See [BOT_API_DOCS.md](BOT_API_DOCS.md) for lifecycle, observations, actions,
helpers, economy, weapons, grenades, recipes, and limitations. The commented
`bots/template_bot.py` is excluded by the loader. Add a bot file alongside
the bundled teams to use it in the menu and tournaments.

`update` runs roughly 20 times per second with a 50 ms limit per decision;
`setup`, `buy_intent`, `on_round_start`, and `buy` have a one-second limit.
An import, constructor, or method error or a timeout by any instance causes
its team to forfeit; the cause is logged and reported. If both teams fail on
loading or in the same tick, both lose and receive zero points; the round
score remains as it was. Empty actions and weak play are not errors. Bots are
not isolated from the engine: run trusted code only.

## Structure and tests

```text
main.py          GUI and console entry point
engine/          simulation, map, physics, combat, economy, bots, tournament
ui/              interface, renderer, city graphics, translations, assets
bots/            bundled and user bot teams
tests/           unittest suite
logs/            bot error log
reports/         match, benchmark, and tournament reports
BOT_API_DOCS.md  bot API documentation
PLAN.md          development plan
```

The `engine/` modules are `config.py` (balance and limits), `geometry.py`
(vectors and intersections), `map.py` (map, sight, smoke and navigation),
`physics.py` (movement and collisions), `weapons.py`, `entities.py`,
`combat.py`, `economy.py`, `round.py`, `state.py` (bot observations),
`sandbox.py` (timeouts, errors and logs, not isolation), `loader.py`,
`bot_api.py`, `match.py`, and `tournament.py`. In `ui/`, `app.py` handles
menus and input, `city.py` draws Verona, and `renderer.py` draws the match,
tournament, HUD and camera.

`engine` does not import `pygame`; the simulation can run without a display.
The UI handles input and rendering only. One tick is always 1/60 second, and
city decoration does not affect collision, raycasts, or objective positions.
Combat randomness uses `random.Random(seed)`; action priority is derived
independently from the seed, round and tick, varying which team acts first.
Actions remain sequential within a tick. Opponents with
the same player index decide on the same ticks. Bots receive a seed in `setup`
and should use their own seeded RNG. Equal seeds and actions yield the same
match. Tournament match seeds are `seed + index * 7919`.

```bash
python -m unittest discover -s tests -t .
```

The suite covers geometry, visibility, navigation, physics, combat, grenades,
economy, rounds, bot loading and failures, tournaments, determinism, the bot
API, and UI. UI tests require `pygame-ce`; a dummy SDL video driver can be
used in headless environments.

## Reports and troubleshooting

- `reports/match_YYYYmmdd_HHMMSS.txt`: console match results and rounds.
- `reports/tournament_YYYYmmdd_HHMMSS.txt`: fixtures, standings, rules, and
  winner; saved automatically after the final or via `P` in the interface.
- `logs/bot_errors.log`: bot import, constructor, method, and timeout errors;
  created when needed.

| Problem | Solution |
|---|---|
| `ModuleNotFoundError: pygame` | Run `pip install -r requirements.txt`. |
| Fewer than two teams loaded | Add at least two `.py` files with a `Bot` class to `bots/`. |
| Text displays incorrectly in Windows console | Use Windows Terminal or `chcp 65001`. |
| Technical loss | Check `logs/bot_errors.log` for a loading error, exception, or timeout. |
| A match is not reproducible | Avoid global `random` and wall-clock time in bots; use the seed from `setup`. |
| The window does not fit | Resize it or press `F11`; the interface scales automatically. |
| Chinese/Japanese characters are missing | Install a suitable CJK system font and restart. |

This educational project is written in Python. Its only external runtime
dependency is `pygame-ce`.
