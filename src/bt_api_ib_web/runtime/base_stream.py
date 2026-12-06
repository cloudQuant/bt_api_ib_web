"""MarketStreamPort-compliant stream lifecycle base for IB Web (I16-P06)."""

from __future__ import annotations

import queue
import threading
import time
import uuid
from collections import deque
from collections.abc import Sequence
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from bt_api_base.contracts.envelopes import EventPage, StreamEventEnvelope
from bt_api_base.contracts.ports import MarketStreamPort

__all__ = ['BaseDataStream', 'ConnectionState', 'IbWebStreamLifecycleBase']


class ConnectionState(Enum):
    DISCONNECTED = 'disconnected'
    CONNECTING = 'connecting'
    CONNECTED = 'connected'
    RECONNECTING = 'reconnecting'
    ERROR = 'error'


class IbWebStreamLifecycleBase:
    """Self-contained stream base implementing L0 ``MarketStreamPort`` without legacy BaseDataStream."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        self.data_queue = data_queue if data_queue is not None else queue.Queue()
        self.state = ConnectionState.DISCONNECTED
        self._running = False
        self._thread: threading.Thread | None = None
        self._stream_epoch = f'ibweb-{uuid.uuid4().hex[:12]}'
        self._seq = 0
        self._events: deque[StreamEventEnvelope] = deque(maxlen=4096)
        self._events_lock = threading.Lock()
        self.extra_kwargs = kwargs

    @property
    def stream_epoch(self) -> str:
        return self._stream_epoch

    @property
    def is_healthy(self) -> bool:
        return self.state == ConnectionState.CONNECTED and self._running

    def is_connected(self) -> bool:
        return self.state == ConnectionState.CONNECTED

    def start(self) -> None:
        if self._running and self._thread is not None and self._thread.is_alive():
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        disconnect_fn = getattr(self, 'disconnect', None)
        if callable(disconnect_fn):
            disconnect_fn()
        if (
            self._thread is not None
            and self._thread is not threading.current_thread()
            and self._thread.is_alive()
        ):
            self._thread.join(timeout=2.0)
        self._thread = None

    def wait_connected(self, timeout: float = 30.0, interval: float = 0.5) -> bool:
        step = float(interval) if isinstance(interval, (int, float)) and interval > 0 else 0.05
        deadline = time.monotonic() + max(0.0, float(timeout))
        while time.monotonic() <= deadline:
            if self.state == ConnectionState.CONNECTED:
                return True
            time.sleep(min(step, max(0.005, deadline - time.monotonic())))
        return self.state == ConnectionState.CONNECTED

    def push_data(self, payload: Any) -> None:
        if self.data_queue is not None:
            self.data_queue.put(payload)
        with self._events_lock:
            self._seq += 1
            self._events.append(
                StreamEventEnvelope(
                    route='IB_WEB',
                    account_id=str(getattr(self, 'account_id', '') or ''),
                    strategy_scope=None,
                    session_generation=0,
                    stream_epoch=self._stream_epoch,
                    sequence=self._seq,
                    dedup_key=f'{self._stream_epoch}:{self._seq}',
                    payload=payload,
                    coalesceable=False,
                    occurred_at_utc=datetime.now(UTC),
                )
            )

    def subscribe(
        self, topics: Sequence[str], *, ack_timeout_sec: float = 5.0
    ) -> tuple[str, ...]:
        del ack_timeout_sec
        accepted: list[str] = []
        sub_fn = getattr(self, 'subscribe_topics', None)
        parsed_dicts: list[dict[str, Any]] = []
        for t in topics:
            clean = str(t).strip()
            if not clean:
                continue
            accepted.append(clean)
            if clean.isdigit():
                parsed_dicts.append({'topic': 'market_data', 'conid': int(clean)})
            elif clean in {'account', 'order', 'pnl', 'trade'}:
                parsed_dicts.append({'topic': clean})
        if parsed_dicts and callable(sub_fn):
            sub_fn(parsed_dicts)
        return tuple(accepted)

    def poll_events(self, *, after_sequence: int = 0, limit: int = 256) -> EventPage:
        with self._events_lock:
            matched = [ev for ev in self._events if ev.sequence > after_sequence][: max(1, limit)]
            next_seq = matched[-1].sequence if matched else after_sequence
            has_more = any(ev.sequence > next_seq for ev in self._events)
        return EventPage(
            stream_epoch=self._stream_epoch,
            events=tuple(matched),
            next_after_sequence=next_seq,
            has_more=has_more,
        )

    def _run_loop(self) -> None:  # pragma: no cover - overridden by subclasses
        return


BaseDataStream = IbWebStreamLifecycleBase
assert isinstance(IbWebStreamLifecycleBase(), MarketStreamPort)
