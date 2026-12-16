# Top-Down Tactics v1.0.1

## Fixes and additions

- Fix a navigation failure near wall corners that could leave bots stationary
  despite an available route.
- Add local settings for decision logs and full replays, with separate control
  for tournament matches. Logging is off by default.
- Add `--feedback-report` and a streaming `--analyze-losses` report. The latter
  separates recorded outcomes from suspicious behavior and supports interrupted
  full replays. Logs and reports remain local.
- Add `aegis_bot`, an initial bomb-mode bot with planting, defusing, bomb
  search, and response to enemy defuse sounds. Its strength is not yet proven:
  it lost both sides of a one-seed benchmark against `scripted_strong_bot`.

The existing limitations listed for v1.0.0 still apply.

---

# Top-Down Tactics v1.0.0

The first release of a deterministic top-down tactical game where Python bots
compete in matches and round-robin tournaments.

## Highlights

- Seven GUI languages with a persistent language selector; documentation in
  English, Russian, and Simplified Chinese.
- Bomb, hostage rescue, and VIP escort modes; customizable scenarios and maps.
- Tournament standings, map veto, reports, and playback speed controls.
- Benchmark scenarios, Elo ladders, tactical telemetry, and JSONL match traces
  that can be replayed and verified.
- Fog of war, sound, radio, economy, grenades, doors, destructible cover, and
  multi-level maps.
- A startup logo, menu background, resizable window, and camera controls.

## Getting started

Python 3.10+ and `pygame-ce` are required. See the [README](README.md) for
installation, controls, bot development, and command-line options.

## Limitations

- Bots run as trusted code in the game process; there is no security sandbox.
- Chinese and Japanese text require suitable system fonts.
- `information_use_ratio` and `decision_quality` are not yet calculated.
- Console output, reports, and bot-authored messages are not localized.
