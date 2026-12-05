"""Base threaded WebSocket data stream lifecycle primitives."""
from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from enum import Enum
from typing import Any

from bt_api_base.logging_factory import get_logger


class ConnectionState(Enum):
    """WebSocket connection lifecycle state."""

    DISCONNECTED = 'disconnected'
    CONNECTING = 'connecting'
    CONNECTED = 'connected'
    AUTHENTICATED = 'authenticated'
    ERROR = 'error'


class BaseDataStream(ABC):
    """Abstract base class for threaded IB Web data streams."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        """Initialize stream state, synchronization primitives, and logger."""
        self.data_queue = data_queue
        self.stream_name = kwargs.get('stream_name', self.__class__.__name__)
        self._running = False
        self._state = ConnectionState.DISCONNECTED
        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.logger = get_logger('ib_web_stream')

    @property
    def state(self) -> ConnectionState:
        """Return current thread-safe connection state."""
        with self._state_lock:
            return self._state

    @state.setter
    def state(self, new_state: ConnectionState) -> None:
        """Update connection state and log transition."""
        with self._state_lock:
            old_state = self._state
            self._state = new_state
        self.logger.info(
            f'{self.stream_name} state: {old_state.value} -> {new_state.value}'
        )

    @abstractmethod
    def connect(self) -> None:
        """Establish stream transport connection."""
        ...

    @abstractmethod
    def disconnect(self) -> None:
        """Close stream transport connection."""
        ...

    @abstractmethod
    def subscribe_topics(self, topics: list[dict[str, Any]]) -> None:
        """Subscribe to stream topics."""
        ...

    @abstractmethod
    def _run_loop(self) -> None: ...

    def start(self) -> None:
        """Start background run loop idempotently."""
        if self._running and self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Signal stop and disconnect stream immediately."""
        self._running = False
        self._stop_event.set()
        self.disconnect()

    def is_running(self) -> bool:
        """Return True while stream is marked active."""
        return self._running

    def push_data(self, data: Any) -> None:
        """Push normalized stream event onto data_queue if present."""
        if self.data_queue is not None:
            self.data_queue.put(data)

    def wait_connected(self, timeout: float = 30.0, interval: float = 0.5) -> bool:
        """Wait using a monotonic deadline until connected or timeout expires."""
        total_timeout = max(0.0, float(timeout))
        step = float(interval) if float(interval) > 0 else 0.05
        deadline = time.monotonic() + total_timeout
        while True:
            if self.state in (
                ConnectionState.CONNECTED,
                ConnectionState.AUTHENTICATED,
            ):
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._stop_event.is_set():
                break
            self._stop_event.wait(min(step, remaining))
        if self.state in (
            ConnectionState.CONNECTED,
            ConnectionState.AUTHENTICATED,
        ):
            return True
        self.logger.warning(
            f'{self.stream_name}: wait_connected timeout after {timeout}s'
        )
        return False
