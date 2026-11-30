import asyncio
import json
from unittest.mock import patch

import fakeredis.aioredis
import httpx
import pytest

from soar_service.api import MAX_BODY_BYTES, create_app
from soar_service.config import Settings


@pytest.fixture
async def receiver(tmp_path):
    token_file = tmp_path / "webhook_token"
    token_file.write_text("test-token\n")
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    app = create_app(Settings(webhook_token_file=token_file), redis)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://soar",
        headers={"Authorization": "Bearer test-token"},
    ) as client:
        yield client, redis
    await redis.aclose()


def alert(rule_id="SR-06", **labels):
    return {
        "status": "firing",
        "labels": {"rule_id": rule_id, "severity": "high", **labels},
        "fingerprint": "test-fingerprint",
        "startsAt": "2026-11-30T12:00:00Z",
    }


@pytest.mark.parametrize("authorization", ["", "Bearer wrong-token"])
async def test_auth_rejection(receiver, authorization):
    client, redis = receiver
    with patch("soar_service.api.event") as log:
        response = await client.post("/webhooks/grafana", json={"alerts": []}, headers={"Authorization": authorization})
    assert response.status_code == 401
    log.assert_called_once_with("soar.webhook_rejected")
    assert await redis.dbsize() == 0


async def test_ip_block_with_ttl_and_incident(receiver):
    client, redis = receiver
    with patch("soar_service.responder.event") as log:
        response = await client.post(
            "/webhooks/grafana",
            json={
                "alerts": [alert(identity="192.0.2.5", dimension="ip")],
                "extra": "ignored",
            },
        )
    assert response.status_code == 200
    assert await redis.get("soar:block:ip:192.0.2.5") == "SR-06"
    assert 0 < await redis.ttl("soar:block:ip:192.0.2.5") <= 900
    incidents = await redis.xrange("stream:soar-incidents")
    incident = json.loads(incidents[0][1]["data"])
    assert incident["ruleId"] == "SR-06" and incident["actions"] == ["block_ip"]
    assert incident["identity"] == "192.0.2.5" and incident["severity"] == "high"
    assert incident["incidentId"] and incident["occurredAt"]
    log.assert_any_call(
        "soar.action_executed", rule_id="SR-06", action="block_ip", client_ip="192.0.2.5", ttl_seconds=900
    )


async def test_device_quarantine_with_ttl(receiver):
    client, redis = receiver
    response = await client.post(
        "/webhooks/grafana",
        json={
            "alerts": [alert("SR-04", device_id="DEV-P01-A")],
        },
    )
    assert response.status_code == 200
    assert await redis.get("soar:quarantine:device:DEV-P01-A") == "SR-04"
    assert 0 < await redis.ttl("soar:quarantine:device:DEV-P01-A") <= 900


@pytest.mark.parametrize(
    "target", ["172.30.30.10", "172.30.50.25", "127.0.0.1", "::1", "0.0.0.0", "::", "::ffff:172.30.30.10", "invalid:ip"]
)
async def test_protected_or_invalid_ip_refused(receiver, target):
    client, redis = receiver
    with patch("soar_service.responder.event") as log:
        await client.post("/webhooks/grafana", json={"alerts": [alert(identity=target, dimension="ip")]})
    assert await redis.keys("soar:block:ip:*") == []
    assert await redis.xlen("stream:soar-incidents") == 1
    log.assert_any_call(
        "soar.action_skipped",
        rule_id="SR-06",
        action="block_ip",
        reason="invalid_ip" if target == "invalid:ip" else "protected_ip",
    )


async def test_invalid_device_refused(receiver):
    client, redis = receiver
    with patch("soar_service.responder.event") as log:
        await client.post("/webhooks/grafana", json={"alerts": [alert("SR-04", device_id="DEV-P01-A:other")]})
    assert await redis.keys("soar:quarantine:device:*") == []
    assert await redis.xlen("stream:soar-incidents") == 1
    log.assert_any_call("soar.action_skipped", rule_id="SR-04", action="quarantine_device", reason="invalid_device")


async def test_resolved_ignored(receiver):
    client, redis = receiver
    resolved = {**alert(identity="192.0.2.5", dimension="ip"), "status": "resolved"}
    await client.post("/webhooks/grafana", json={"alerts": [resolved]})
    assert await redis.dbsize() == 0


async def test_duplicate_idempotent_and_new_start_time_distinct(receiver):
    client, redis = receiver
    firing = alert(identity="192.0.2.5", dimension="ip")
    await client.post("/webhooks/grafana", json={"alerts": [firing]})
    await redis.expire("soar:block:ip:192.0.2.5", 30)
    await client.post("/webhooks/grafana", json={"alerts": [firing]})
    assert await redis.xlen("stream:soar-incidents") == 1
    assert 0 < await redis.ttl("soar:block:ip:192.0.2.5") <= 30
    assert 0 < await redis.ttl((await redis.keys("soar:seen:*"))[0]) <= 3600
    firing["startsAt"] = "2026-11-30T13:00:00Z"
    await client.post("/webhooks/grafana", json={"alerts": [firing]})
    assert await redis.xlen("stream:soar-incidents") == 2


async def test_unknown_rule_ignored(receiver):
    client, redis = receiver
    with patch("soar_service.responder.event") as log:
        await client.post("/webhooks/grafana", json={"alerts": [alert("SR-99")]})
    log.assert_called_once_with("soar.unknown_rule", rule_id="SR-99")
    assert await redis.dbsize() == 0


async def test_body_limit_and_malformed_payload(receiver):
    client, redis = receiver
    assert (await client.post("/webhooks/grafana", content=b" " * (MAX_BODY_BYTES + 1))).status_code == 413
    assert (await client.post("/webhooks/grafana", content=b"invalid")).status_code == 422
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    assert await redis.dbsize() == 0


async def test_concurrent_duplicates_open_one_incident(receiver):
    client, redis = receiver
    notification = {"alerts": [alert(identity="192.0.2.5", dimension="ip")]}
    responses = await asyncio.gather(*[client.post("/webhooks/grafana", json=notification) for _ in range(2)])
    assert all(response.status_code == 200 for response in responses)
    assert await redis.xlen("stream:soar-incidents") == 1
