"""Песочница для ботов: изоляция ошибок, лимит времени, логирование.

Вызовы ботов выполняются в потоке симуляции (это в разы дешевле, чем
гонять состояние через рабочие потоки). Зависание обнаруживает отдельный
сторожевой поток: если бот не уложился в лимит, в поток симуляции
асинхронно выбрасывается ``BotTimeout``, который перехватывается вокруг
вызова. Движок использует сведения об ошибках и таймаутах для завершения
матча техническим поражением команды.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import config

# Более частая передача GIL ускоряет обмен с потоками-сторожами.
try:
    if sys.getswitchinterval() > 0.0005:
        sys.setswitchinterval(0.0005)
except Exception:
    pass


class BotTimeout(BaseException):
    """Служебное исключение для прерывания зависшего бота."""


def _async_raise(thread_id: int, exc_type: type) -> None:
    if not thread_id:
        return
    try:
        result = ctypes.pythonapi.PyThreadState_SetAsyncExc(
            ctypes.c_ulong(thread_id), ctypes.py_object(exc_type)
        )
        if result > 1:  # Не удалось — снимаем исключение.
            ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread_id), None)
    except Exception:
        pass


class BotLog:
    """Потокобезопасный лог ошибок ботов + буфер для интерфейса."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.recent: List[Tuple[float, str, str, str]] = []

    def write(self, team: str, method: str, text: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{stamp}] {team}::{method}: {text}\n"
        with self._lock:
            try:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError:
                pass
            self.recent.append((time.time(), team, method, text))
            if len(self.recent) > 100:
                self.recent = self.recent[-100:]

    def clear_recent(self) -> None:
        with self._lock:
            self.recent.clear()


_LOG: Optional[BotLog] = None


def get_log() -> BotLog:
    global _LOG
    if _LOG is None:
        _LOG = BotLog(config.LOGS_DIR / "bot_errors.log")
    return _LOG


class _Watchdog:
    """Единый сторожевой поток для всех активных вызовов ботов."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: Dict[int, Tuple[Any, int, float, str]] = {}
        self._thread: Optional[threading.Thread] = None
        self._stop = False

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="bot-watchdog")
        self._thread.start()

    def arm(self, runner: "BotRunner", thread_id: int, deadline: float, method: str) -> None:
        self._ensure_thread()
        with self._lock:
            self._active[id(runner)] = (runner, thread_id, deadline, method)

    def disarm(self, runner: "BotRunner") -> None:
        with self._lock:
            self._active.pop(id(runner), None)

    def _loop(self) -> None:
        while not self._stop:
            time.sleep(0.001)
            if not self._active:
                continue
            now = time.perf_counter()
            expired = []
            with self._lock:
                for key, item in list(self._active.items()):
                    if now >= item[2]:
                        expired.append(item)
                        self._active.pop(key, None)
                        runner, thread_id, _, method = item
                        runner.timed_out = True
                        runner.last_error = f"превышен лимит в {method}()"
                        _async_raise(thread_id, BotTimeout)
            for runner, _, _, method in expired:
                get_log().write(runner.team, method,
                                "таймаут: бот не ответил за отведённое время")

    def stop(self) -> None:
        self._stop = True


_WATCHDOG = _Watchdog()


class BotRunner:
    """Обёртка над экземпляром бота с таймаутом и перехватом ошибок."""

    def __init__(self, bot: Any, team: str, index: int,
                 timeout: float = config.BOT_CALL_TIMEOUT):
        self.bot = bot
        self.team = team
        self.index = index
        self.timeout = timeout
        self.dead = False
        self.disabled = False          # отключён до конца текущего раунда
        self.timeouts = 0
        self.errors = 0
        self.total_errors = 0
        self.last_error: str = ""
        self.timed_out = False
        self.last_call_duration = 0.0
        self.total_call_duration = 0.0
        self.decision_calls = 0
        self.decision_duration = 0.0
        self._pending: Optional[Tuple[str, Any]] = None

    # ------------------------------------------------------------------
    def _fail(self, method: str) -> None:
        self.errors += 1
        self.total_errors += 1
        get_log().write(self.team, method, self.last_error)
        # Матч проверяет ошибку после вызовов ботов текущего тика.
        self.disabled = True
        if self.total_errors > config.BOT_MAX_ERRORS_PER_MATCH:
            self.dead = True

    def call(self, method: str, *args: Any, timeout: Optional[float] = None) -> Any:
        if self.dead or self.disabled or self.bot is None:
            return None
        fn = getattr(self.bot, method, None)
        if not callable(fn):
            return None
        limit = self.timeout if timeout is None else timeout
        self.timed_out = False
        started = time.perf_counter()
        _WATCHDOG.arm(self, threading.get_ident(), started + limit, method)
        try:
            result = fn(*args)
        except BotTimeout:
            self.dead = True
            self.timeouts += 1
            self.last_error = f"превышен лимит {int(limit * 1000)} мс в {method}()"
            get_log().write(self.team, method, self.last_error)
            return None
        except BaseException as exc:  # noqa: BLE001 — намеренно ловим всё
            self.last_error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            self.last_error = self.last_error.strip()
            self._fail(method)
            return None
        finally:
            _WATCHDOG.disarm(self)
            elapsed = time.perf_counter() - started
            self.last_call_duration = elapsed
            self.total_call_duration += elapsed
            if method == "update":
                self.decision_calls += 1
                self.decision_duration += elapsed

        # Если сторож уже сработал, а бот успел вернуться — считаем его упавшим.
        if self.timed_out:
            self.dead = True
            self.timeouts += 1
            self.last_error = f"превышен лимит в {method}()"
            get_log().write(self.team, method, self.last_error)
            return None
        return result

    # ------------------------------------------------------------------
    def new_round(self) -> None:
        """Сброс временных блокировок перед новым раундом."""
        self.disabled = False

    def close(self) -> None:
        pass

    def __del__(self) -> None:  # pragma: no cover
        pass
