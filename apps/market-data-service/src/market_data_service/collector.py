from __future__ import annotations

import threading
from datetime import UTC, datetime
from inspect import isawaitable
from typing import Any, Protocol

from .contracts import QuoteStatus
from .providers.alpaca import quote_from_trade
from .redis_state import CollectorHeartbeat
from .state import QuoteStore


class StockStream(Protocol):
    def subscribe_trades(self, handler, *symbols: str) -> None: ...

    def run(self) -> None: ...

    def stop(self) -> None: ...


class StreamingProvider(Protocol):
    @property
    def provider_symbols(self) -> tuple[str, ...]: ...

    @property
    def quote_status(self) -> QuoteStatus: ...

    def create_stream(self) -> StockStream: ...


class QuoteSink(Protocol):
    def put_quote(self, quote: Any) -> Any: ...


class HeartbeatSink(Protocol):
    def write_heartbeat(self, heartbeat: CollectorHeartbeat): ...


class AlpacaCollector:
    def __init__(
        self,
        provider: StreamingProvider,
        store: QuoteSink | QuoteStore,
        *,
        heartbeat_sink: HeartbeatSink | None = None,
        reconnect_delay_seconds: float = 1.0,
    ) -> None:
        self._provider = provider
        self._store: Any = store
        self._stream: StockStream | None = None
        self._thread: threading.Thread | None = None
        self._heartbeat_sink = heartbeat_sink
        self._reconnect_delay_seconds = reconnect_delay_seconds
        self._stop_event = threading.Event()
        self._last_success_at: datetime | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return

        stream = self._provider.create_stream()

        async def handle_trade(trade) -> None:
            accepted = False
            try:
                quote = quote_from_trade(trade, status=self._provider.quote_status)
                if hasattr(self._store, "put_quote"):
                    result = self._store.put_quote(quote)
                else:
                    result = self._store.put(quote)
                if isawaitable(result):
                    result = await result
                # The in-memory sink returns None. Redis explicitly rejects older trades.
                accepted = result is not False
            finally:
                if self._heartbeat_sink is not None:
                    now = datetime.now(UTC)
                    if accepted:
                        self._last_success_at = now
                    self._heartbeat_sink.write_heartbeat(
                        CollectorHeartbeat(
                            loop_at=now,
                            last_success_at=self._last_success_at,
                            success_count=int(accepted),
                            failure_count=int(not accepted),
                        )
                    )

        stream.subscribe_trades(handle_trade, *self._provider.provider_symbols)
        self._stop_event.clear()
        self._stream = stream
        self._thread = threading.Thread(
            target=self._run_stream,
            args=(stream, handle_trade),
            name="alpaca-stock-data-stream",
            daemon=True,
        )
        self._thread.start()

    def _run_stream(self, stream: StockStream, handler: Any) -> None:
        while not self._stop_event.is_set():
            self._stream = stream
            try:
                stream.run()
                return
            except Exception:
                if self._stop_event.wait(self._reconnect_delay_seconds):
                    return
                while not self._stop_event.is_set():
                    try:
                        next_stream = self._provider.create_stream()
                        next_stream.subscribe_trades(
                            handler, *self._provider.provider_symbols
                        )
                    except Exception:
                        if self._stop_event.wait(self._reconnect_delay_seconds):
                            return
                        continue
                    stream = next_stream
                    break

    def stop(self) -> None:
        self._stop_event.set()
        stream = self._stream
        thread = self._thread
        if stream is not None:
            stream.stop()
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)
        self._stream = None
        self._thread = None
