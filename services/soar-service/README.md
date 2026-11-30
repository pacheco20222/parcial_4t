# SOAR service

Receives Grafana firing alerts at `POST /webhooks/grafana` with a bearer token.
`GET /healthz` is an intentional public liveness endpoint. Webhook bodies are capped
at 256 KiB. Redis atomically records containment, one incident and a one-hour dedupe
marker per fingerprint/start time (stable labels when fingerprint is absent).

| Rule | Automated response |
|---|---|
| SR-01 | Quarantine device (`user`), block `client_ip`, open incident |
| SR-04, SR-05 | Quarantine `device_id`, open incident |
| SR-06 | Block `identity` only for `dimension=ip`; open incident for either dimension |
| SR-02, SR-03, SR-07 | Incident notification only |

Resolved alerts are ignored; unknown rules only log. IPs are canonicalized and devices
must match `DEV-P\d{2}-[A-Z]`. Loopback, unspecified and protected CIDRs cannot be
blocked. Ops enforces IP blocks; telemetry stores quarantined readings as suspect
without changing point status. MQTT credentials are not revoked automatically.
Incidents are JSON in `stream:soar-incidents` (`data`, MAXLEN ~1000).

| Environment variable | Default |
|---|---|
| `REDIS_HOST`, `REDIS_PORT` | `redis`, `6379` |
| `REDIS_PASSWORD_FILE` | `/run/secrets/redis_password` |
| `WEBHOOK_TOKEN_FILE` | `/run/secrets/soar_webhook_token` |
| `SOAR_BLOCK_TTL_SECONDS`, `SOAR_QUARANTINE_TTL_SECONDS` | `900`, `900` |
| `SOAR_PROTECTED_CIDRS` | `172.30.30.10/32,172.30.50.0/24,127.0.0.0/8` |
| `LOG_LEVEL` | `INFO` |

Protecting Caddy prevents blocking every dashboard user; monitoring stays reachable.
Secrets are read from files, never logged. Redis errors return 503 for Grafana retry.

Offline checks: `uv run --frozen --offline ruff check .`,
`uv run --frozen --offline mypy src`, `uv run --frozen --offline pytest`.
