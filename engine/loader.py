"""Обнаружение и загрузка ботов из папки bots/.

Каждый .py-файл (кроме __init__.py и шаблонов) — отдельная команда.
Имя команды = имя файла без расширения.
"""

from __future__ import annotations

import importlib.util
import inspect
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional, Tuple

from . import config
from .sandbox import BotRunner, BotTimeout, get_log

IGNORED_PREFIXES = ("_", "template")


@dataclass
class TeamSpec:
    name: str
    path: Path
    bot_class: Optional[type] = None
    load_error: str = ""

    @property
    def ok(self) -> bool:
        return self.bot_class is not None and not self.load_error

    @property
    def display_name(self) -> str:
        return self.name.replace("_", " ")


def _should_ignore(path: Path) -> bool:
    if path.name.startswith("__"):
        return True
    if path.name.lower().startswith(IGNORED_PREFIXES):
        return True
    if path.suffix != ".py":
        return True
    return False


def _module_name(path: Path) -> str:
    return f"tbt_bot_{path.stem}_{abs(hash(str(path.resolve()))) % 100000}"


def load_bot_module(path: Path):
    """Загружает модуль бота по пути, не кэшируя его между матчами."""
    sys.path.insert(0, str(config.ROOT_DIR))
    name = _module_name(path)
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"не удалось создать спецификацию модуля для {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def find_bot_class(module) -> Optional[type]:
    candidate = getattr(module, "Bot", None)
    if inspect.isclass(candidate) and callable(getattr(candidate, "update", None)):
        return candidate
    for name, obj in module.__dict__.items():
        if name.startswith("__"):
            continue
        if (inspect.isclass(obj) and obj.__module__ == module.__name__
                and callable(getattr(obj, "update", None))):
            return obj
    return None


def discover_bots(bots_dir: Path = config.BOTS_DIR) -> List[TeamSpec]:
    """Сканирует папку и возвращает спецификации команд."""
    bots_dir = Path(bots_dir)
    result: List[TeamSpec] = []
    if not bots_dir.exists():
        return result
    for path in sorted(bots_dir.glob("*.py")):
        if _should_ignore(path):
            continue
        team = TeamSpec(name=path.stem, path=path)
        try:
            module = load_bot_module(path)
            bot_class = find_bot_class(module)
            if bot_class is None:
                raise AttributeError("в файле нет класса Bot с методом update()")
            team.bot_class = bot_class
        except BaseException as exc:  # noqa: BLE001
            team.load_error = f"{type(exc).__name__}: {exc}"
            get_log().write(team.name, "import", traceback.format_exc())
        result.append(team)
    return result


def _limited_call(fn, timeout: float) -> Tuple[bool, Any, str, bool]:
    """Вызов с таймаутом (для конструкторов ботов)."""
    box: dict = {"done": False, "result": None, "error": ""}

    def target():
        try:
            box["result"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["error"] = f"{type(exc).__name__}: {exc}"
            get_log().write("constructor", "setup", traceback.format_exc())
        finally:
            box["done"] = True

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if not box["done"]:
        return False, None, f"конструктор не ответил за {timeout:.1f} с", True
    if box["error"]:
        return False, None, box["error"], False
    return True, box["result"], "", False


@dataclass
class BotBundle:
    """Готовый набор ботов одной команды для матча."""

    name: str
    runners: List[BotRunner] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    constructor_timeouts: int = 0

    @property
    def active(self) -> bool:
        return any(r.bot is not None and not r.dead for r in self.runners)


def instantiate_team(
    spec: TeamSpec,
    team_size: int,
    seed: int,
    timeout: float = config.BOT_SETUP_TIMEOUT,
    captain_only: bool = False,
) -> BotBundle:
    """Создаёт ``team_size`` экземпляров бота одной команды."""
    bundle = BotBundle(name=spec.name)
    if spec.bot_class is None:
        bundle.errors.append(spec.load_error or "класс бота не найден")
        return bundle

    for index in range(1 if captain_only else team_size):
        ok, bot, error, timed_out = _limited_call(spec.bot_class, timeout)
        if not ok:
            bundle.constructor_timeouts += int(timed_out)
            bundle.errors.append(f"игрок {index + 1}: {error}")
            # Сохраняем состав команды; Match зафиксирует техническое поражение.
            bundle.runners.append(BotRunner(None, spec.name, index))
            continue
        runner = BotRunner(bot, spec.name, index)
        setup_info = {
            "team": spec.name,
            "index": index,
            "team_size": team_size,
            "seed": seed,
        }
        try:
            runner.call("setup", setup_info, timeout=timeout)
        except BotTimeout:
            if not runner.timed_out:
                raise
            runner.dead = True
            if not runner.timeouts:
                runner.timeouts += 1
            if not runner.last_error:
                runner.last_error = "превышен лимит в setup()"
            get_log().write(spec.name, "setup", runner.last_error)
        bundle.runners.append(runner)
    return bundle


def load_teams(bots_dir: Path = config.BOTS_DIR) -> List[TeamSpec]:
    return discover_bots(bots_dir)


def describe_teams(specs: List[TeamSpec]) -> str:
    lines = []
    for spec in specs:
        status = "OK" if spec.ok else f"ОШИБКА: {spec.load_error}"
        lines.append(f"{spec.name:<20} {status}")
    return "\n".join(lines)
