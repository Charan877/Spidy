"""Lightweight thread-safe typed internal event bus."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List


@dataclass(frozen=True)
class Event:
    """Immutable internal event passed between services and UI bridge."""

    topic: str
    payload: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


Subscriber = Callable[[Event], None]


class EventBus:
    """Thread-safe publish/subscribe bus with subscriber error isolation."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: Dict[str, List[Subscriber]] = defaultdict(list)

    def subscribe(self, topic: str, callback: Subscriber) -> Callable[[], None]:
        with self._lock:
            self._subscribers[topic].append(callback)

        def _unsubscribe() -> None:
            with self._lock:
                if callback in self._subscribers.get(topic, []):
                    self._subscribers[topic].remove(callback)

        return _unsubscribe

    def publish(self, topic: str, payload: Dict[str, Any] | None = None) -> Event:
        event = Event(topic=topic, payload=dict(payload or {}))
        with self._lock:
            targets = list(self._subscribers.get(topic, ())) + list(
                self._subscribers.get("*", ())
            )
        for cb in targets:
            try:
                cb(event)
            except Exception:
                # Never allow a faulty UI/observer subscriber to crash core services.
                pass
        return event
