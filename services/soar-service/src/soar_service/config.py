from ipaddress import IPv4Network, IPv6Network, ip_network
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")
    redis_host: str = "redis"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_password_file: Path = Path("/run/secrets/redis_password")
    webhook_token_file: Path = Path("/run/secrets/soar_webhook_token")
    soar_block_ttl_seconds: int = Field(default=900, ge=1)
    soar_quarantine_ttl_seconds: int = Field(default=900, ge=1)
    # Blocking the Caddy gateway IP would lock out every user; protect monitoring too.
    soar_protected_cidrs: str = "172.30.30.10/32,172.30.50.0/24,127.0.0.0/8"
    log_level: str = "INFO"

    def protected_networks(self) -> tuple[IPv4Network | IPv6Network, ...]:
        return tuple(ip_network(cidr.strip()) for cidr in self.soar_protected_cidrs.split(","))


def read_secret(path: Path) -> SecretStr:
    value = path.read_text().strip()
    if not value:
        raise ValueError("Empty secret file")
    return SecretStr(value)
