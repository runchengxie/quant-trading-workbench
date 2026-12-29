"""Exercise the ASGI endpoint with a real, isolated Redis Pub/Sub subscription."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from redis import asyncio as redis_asyncio

from market_data_service import redis_state
from market_data_service.app import create_app
from market_data_service.contracts import Quote
from market_data_service.redis_state import RedisQuoteStore, quote_key

REDIS_URL = os.getenv("REDIS_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not REDIS_URL, reason="REDIS_URL is required"),
]


@asynccontextmanager
async def _stream(app, ticker):
    receive, send = asyncio.Queue(), asyncio.Queue()
    await receive.put({"type": "websocket.connect"})
    scope = {
        "type": "websocket",
        "path": "/v1/stream",
        "headers": [],
        "query_string": f"symbols={ticker}".encode(),
        "scheme": "ws",
        "subprotocols": [],
    }
    task = asyncio.create_task(app(scope, receive.get, send.put))
    try:
        assert (await asyncio.wait_for(send.get(), 3))["type"] == "websocket.accept"

        async def next_quote():
            message = await asyncio.wait_for(send.get(), 3)
            assert message["type"] == "websocket.send"
            return json.loads(message["text"])

        yield next_quote
        await receive.put({"type": "websocket.disconnect", "code": 1000})
        # No tick follows this disconnect. It must still release the subscriber.
        await asyncio.wait_for(task, 2)
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("wait_for_expiry", [False, True])
def test_stream_bootstrap_change_idle_disconnect_and_reconnect(wait_for_expiry):
    async def scenario():
        client = redis_asyncio.from_url(REDIS_URL, decode_responses=True)
        ticker = "T" + uuid4().hex[:9].upper()
        code = ticker + ".US"
        store = RedisQuoteStore(client, max_age_seconds=0.5 if wait_for_expiry else 60)
        app = create_app(store=store, redis_client=client)

        async def publish(price):
            quote = Quote(code, price, datetime.now(UTC), "fixture")
            assert await store.put_quote(quote)
            await store.publish_quote(quote)

        async def subscribers():
            return (await client.pubsub_numsub(redis_state.QUOTE_CHANNEL))[0][1]

        try:
            initial = await subscribers()
            await publish(101)
            async with _stream(app, ticker) as next_quote:
                assert (await next_quote())["price"] == 101
                assert await subscribers() == initial + 1
                await publish(102)
                current = await next_quote()
                assert current["price"] == 102
                assert current["freshness"] == "current"
                if wait_for_expiry:
                    stale = await next_quote()
                    assert stale == {**current, "freshness": "stale"}
                    await publish(103)
                    assert (await next_quote())["freshness"] == "current"
            assert await subscribers() == initial
            await publish(104)
            async with _stream(app, ticker) as next_quote:
                assert (await next_quote())["price"] == 104
            assert await subscribers() == initial
        finally:
            await client.delete(quote_key(code))
            await client.aclose()

    asyncio.run(scenario())
