"""Потоковая запись наблюдений и ответов ботов в JSONL."""

from __future__ import annotations

import json
from typing import TextIO


class TraceWriter:
    def __init__(self, stream: TextIO) -> None:
        self.stream = stream

    def write(self, event_type: str, **fields) -> None:
        entry = {"type": event_type, **fields}
        self.stream.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")
