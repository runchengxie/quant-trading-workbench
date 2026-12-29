"""Keep real Redis tests off each other's keys and Pub/Sub channels."""

from uuid import uuid4

import pytest

from market_data_service import redis_state


@pytest.fixture(autouse=True)
def scoped_redis(monkeypatch):
    prefix = f"test:{uuid4().hex}:"
    for name in ("QUOTE_KEY_PREFIX", "QUOTE_CHANNEL", "HEARTBEAT_KEY"):
        monkeypatch.setattr(redis_state, name, prefix + getattr(redis_state, name))
