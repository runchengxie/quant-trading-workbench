import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from market_data_service.app import create_app, create_app_from_env
from market_data_service.config import ServiceConfig
from market_data_service.redis_state import RedisQuoteStore


class Heartbeats:
    def __init__(self, value):
        self.value = value

    async def ping(self):
        return True

    async def get(self, name):
        return self.value


def _heartbeat(loop_seconds=0, success_seconds=0):
    now = datetime.now(UTC)
    return json.dumps(
        {
            "loopAt": (now - timedelta(seconds=loop_seconds)).isoformat(),
            "lastSuccessAt": (
                None
                if success_seconds is None
                else (now - timedelta(seconds=success_seconds)).isoformat()
            ),
            "successCount": int(success_seconds is not None),
            "failureCount": int(success_seconds is None),
        }
    )


@pytest.mark.parametrize(
    ("loop", "success", "reason"),
    [
        (12, 12, "collector_stale"),
        (-5, 0, "collector_stale"),
        (1, None, "upstream_stale"),
        (1, -5, "upstream_stale"),
        (1, 22, "upstream_stale"),
    ],
)
def test_readiness_requires_current_loop_and_recent_success(loop, success, reason):
    runtime = Heartbeats(_heartbeat(loop, success))
    store = RedisQuoteStore(runtime, max_age_seconds=10, heartbeat_ttl_seconds=8)
    client = TestClient(create_app(store=store, redis_client=runtime, collector=object()))
    unavailable = client.get("/readyz")
    assert unavailable.status_code == 503
    assert unavailable.json() == {"status": "not_ready", "redis": "ok", "collector": "stale"}
    assert unavailable.headers["X-Market-Data-Reason"] == reason
    assert client.get("/healthz").status_code == 200
    runtime.value = _heartbeat(1, 17)
    assert client.get("/readyz").status_code == 200
    runtime.value = _heartbeat(6, 1)
    assert client.get("/readyz").status_code == 200


@pytest.mark.parametrize(("age", "ttl"), [(10, 8), (3, 20)])
def test_readiness_deadlines_are_inclusive(age, ttl):
    async def check():
        now = datetime(2026, 1, 1, tzinfo=UTC)
        runtime = Heartbeats(None)
        store = RedisQuoteStore(runtime, max_age_seconds=age, heartbeat_ttl_seconds=ttl)
        success_age = max(2 * age, ttl)

        def set_times(loop, success):
            data = json.loads(_heartbeat())
            data["loopAt"] = (now - loop).isoformat()
            data["lastSuccessAt"] = (now - success).isoformat()
            runtime.value = json.dumps(data)

        loop = timedelta(seconds=ttl)
        success = timedelta(seconds=success_age)
        tick = timedelta(microseconds=1)
        set_times(loop, success)
        assert await store.heartbeat_issue(now=now) is None
        set_times(loop, success + tick)
        assert await store.heartbeat_issue(now=now) == "upstream_stale"
        set_times(loop + tick, success + tick)
        assert await store.heartbeat_issue(now=now) == "collector_stale"

    asyncio.run(check())


@pytest.mark.parametrize("count", [0.25, True, "1", float("inf")])
def test_malformed_count_is_not_a_healthy_heartbeat(count):
    payload = json.loads(_heartbeat())
    payload["successCount"] = count
    runtime = Heartbeats(json.dumps(payload))
    app = create_app(
        store=RedisQuoteStore(runtime),
        redis_client=runtime,
        require_collector_heartbeat=True,
    )
    response = TestClient(app, raise_server_exceptions=False).get("/readyz")
    assert response.status_code == 503
    assert response.headers["X-Market-Data-Reason"] == "collector_stale"


def test_bad_heartbeat_does_not_crash_readiness():
    runtime = Heartbeats("not a heartbeat")
    app = create_app(store=RedisQuoteStore(runtime), redis_client=runtime, collector=object())
    response = TestClient(app, raise_server_exceptions=False).get("/readyz")
    assert response.status_code == 503
    assert response.json()["redis"] == "ok"
    assert response.headers["X-Market-Data-Reason"] == "collector_stale"


def test_external_heartbeat_check_is_explicit_and_requires_redis(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("APCA_API_KEY_ID", raising=False)
    monkeypatch.delenv("APCA_API_SECRET_KEY", raising=False)
    monkeypatch.setenv("MARKET_DATA_REQUIRE_COLLECTOR_HEARTBEAT", "true")
    with pytest.raises(ValueError, match="Redis"):
        create_app_from_env()
    runtime = Heartbeats(None)
    client = TestClient(
        create_app(
            store=RedisQuoteStore(runtime),
            redis_client=runtime,
            require_collector_heartbeat=True,
        )
    )
    assert client.get("/healthz").json()["collectorConfigured"] is False
    assert client.get("/readyz").status_code == 503
    runtime.value = _heartbeat()
    assert client.get("/readyz").json()["collector"] == "healthy"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REDIS_HEARTBEAT_TTL_SECONDS", "0"),
        ("REDIS_HEARTBEAT_TTL_SECONDS", "-1"),
        ("REDIS_HEARTBEAT_TTL_SECONDS", "oops"),
        ("MARKET_DATA_REQUIRE_COLLECTOR_HEARTBEAT", "typo"),
    ],
)
def test_bad_heartbeat_config_is_rejected(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        ServiceConfig.from_env()


def test_redis_subscription_loss_closes_with_a_retry_code():
    class Unavailable:
        def pubsub(self):
            raise RedisConnectionError("temporary outage")

    app = create_app(store=RedisQuoteStore(Unavailable()))
    with TestClient(app).websocket_connect("/v1/stream?symbols=MSFT") as ws:
        event = ws.receive()
    assert event["type"] == "websocket.close"
    assert event["code"] == 1013
