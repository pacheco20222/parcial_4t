import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import WatchError

from .config import Settings
from .logging import event
from .playbooks import PLAYBOOKS, Action, Alert, plan


class Responder:
    def __init__(self, redis: Redis, settings: Settings) -> None:
        self.redis = redis
        self.settings = settings
        self.protected = settings.protected_networks()

    def ttl(self, action: Action) -> int:
        if action.name == "block_ip":
            return self.settings.soar_block_ttl_seconds
        return self.settings.soar_quarantine_ttl_seconds

    async def handle(self, alert: Alert) -> None:
        if alert.status != "firing":
            return
        rule_id = alert.labels.get("rule_id", "")
        if rule_id not in PLAYBOOKS:
            event("soar.unknown_rule", rule_id=rule_id)
            return
        identity = [alert.fingerprint or alert.labels, alert.starts_at]
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        actions, skipped = plan(alert, self.protected)
        incident: dict[str, object] = {
            "incidentId": str(uuid4()),
            "ruleId": rule_id,
            "severity": alert.labels.get("severity", "unknown"),
            "actions": [action.name for action in actions],
            **{
                key: value
                for key, value in alert.labels.items()
                if key in {"user", "client_ip", "device_id", "identity", "dimension"}
            },
            "occurredAt": datetime.now(UTC).isoformat(),
        }
        if not await self.persist(f"soar:seen:{digest}", rule_id, actions, incident):
            return
        for action_name, reason in skipped:
            event("soar.action_skipped", rule_id=rule_id, action=action_name, reason=reason)
        for action in actions:
            event(
                "soar.action_executed",
                rule_id=rule_id,
                action=action.name,
                ttl_seconds=self.ttl(action),
                **{action.target_field: action.target},
            )
        event(
            "soar.incident_opened", rule_id=rule_id, incident_id=incident["incidentId"], severity=incident["severity"]
        )

    async def persist(self, key: str, rule_id: str, actions: list[Action], incident: dict[str, object]) -> bool:
        # One transaction makes dedupe, containment and incident recording retry-safe.
        for attempt in range(3):
            async with self.redis.pipeline(transaction=True) as pipe:
                try:
                    await pipe.watch(key)
                    if await pipe.exists(key):
                        return False
                    cast(Callable[[], None], pipe.multi)()
                    pipe.set(key, "1", nx=True, ex=3600)
                    for action in actions:
                        pipe.set(action.key, rule_id, ex=self.ttl(action))
                    pipe.xadd("stream:soar-incidents", {"data": json.dumps(incident)}, maxlen=1000, approximate=True)
                    await pipe.execute()
                    return True
                except WatchError:
                    if attempt == 2:
                        raise
        return False
