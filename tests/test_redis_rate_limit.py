"""Integration tests against the Redis service provided by GitHub Actions."""
from uuid import uuid4

import pytest
from redis import Redis

from app import rate_limit


@pytest.fixture()
def shared_redis(monkeypatch):
    url = "redis://127.0.0.1:6379/15"
    client = Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
    try:
        client.ping()
    except Exception as exc:
        pytest.skip("The optional Redis integration service is not available: " + exc.__class__.__name__)
    client.flushdb()
    monkeypatch.setenv("REDIS_URL", url)
    rate_limit._redis_client.cache_clear()
    yield client
    client.flushdb()
    client.close()
    rate_limit._redis_client.cache_clear()


def test_shared_redis_sliding_window_blocks_at_configured_limit(shared_redis, monkeypatch):
    monkeypatch.setenv("UNFOLD_MATERIALIZE_RPM", "2")
    owner = "redis-test-" + uuid4().hex
    first = rate_limit.check_user_request(owner, "materialize", "192.0.2.10")
    second = rate_limit.check_user_request(owner, "materialize", "192.0.2.10")
    third = rate_limit.check_user_request(owner, "materialize", "192.0.2.10")

    assert first == (True, 0)
    assert second == (True, 0)
    assert third[0] is False
    assert 1 <= third[1] <= 60


def test_shared_redis_limits_are_scoped_by_owner_and_ip(shared_redis, monkeypatch):
    monkeypatch.setenv("UNFOLD_SEARCH_RPM", "1")
    suffix = uuid4().hex
    owner_a = "owner-a-" + suffix
    owner_b = "owner-b-" + suffix

    assert rate_limit.check_user_request(owner_a, "search", "192.0.2.10") == (True, 0)
    assert rate_limit.check_user_request(owner_a, "search", "192.0.2.10")[0] is False
    assert rate_limit.check_user_request(owner_b, "search", "192.0.2.10") == (True, 0)
    assert rate_limit.check_user_request(owner_a, "search", "192.0.2.11") == (True, 0)


def test_redis_records_expire_after_sliding_window(shared_redis, monkeypatch):
    monkeypatch.setenv("UNFOLD_CODE_REFINE_RPM", "1")
    owner = "expiry-test-" + uuid4().hex
    rate_limit.check_user_request(owner, "code_refine", "192.0.2.20")
    assert shared_redis.dbsize() == 1

    keys = shared_redis.keys("unfold:ratelimit:*")
    assert len(keys) == 1
    ttl = shared_redis.ttl(keys[0])
    assert 1 <= ttl <= 65
