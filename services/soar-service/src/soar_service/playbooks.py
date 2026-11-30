import re
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Alert(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: str
    labels: dict[str, str]
    fingerprint: str | None = None
    starts_at: str | None = Field(default=None, alias="startsAt")


class Webhook(BaseModel):
    model_config = ConfigDict(extra="ignore")
    alerts: list[Alert]


ActionName = Literal["block_ip", "quarantine_device"]
PLAYBOOKS: dict[str, tuple[tuple[ActionName, str], ...]] = {
    "SR-01": (("quarantine_device", "user"), ("block_ip", "client_ip")),
    "SR-02": (),
    "SR-03": (),
    "SR-04": (("quarantine_device", "device_id"),),
    "SR-05": (("quarantine_device", "device_id"),),
    "SR-06": (("block_ip", "identity"),),
    "SR-07": (),
}


@dataclass(frozen=True)
class Action:
    name: ActionName
    target: str

    @property
    def target_field(self) -> str:
        return "client_ip" if self.name == "block_ip" else "device_id"

    @property
    def key(self) -> str:
        prefix = "soar:block:ip" if self.name == "block_ip" else "soar:quarantine:device"
        return f"{prefix}:{self.target}"


def validate_target(
    name: ActionName, target: str, protected: tuple[IPv4Network | IPv6Network, ...]
) -> tuple[str | None, str]:
    if name == "quarantine_device":
        return (target, "") if re.fullmatch(r"DEV-P\d{2}-[A-Z]", target, flags=re.ASCII) else (None, "invalid_device")
    try:
        address = ip_address(target)
    except ValueError:
        return None, "invalid_ip"
    # IPv4-mapped IPv6 must share the IPv4 protection and enforcement identity.
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_loopback or address.is_unspecified or any(address in network for network in protected):
        return None, "protected_ip"
    return str(address), ""


def plan(
    alert: Alert, protected: tuple[IPv4Network | IPv6Network, ...]
) -> tuple[list[Action], list[tuple[ActionName, str]]]:
    actions: list[Action] = []
    skipped: list[tuple[ActionName, str]] = []
    for name, label in PLAYBOOKS[alert.labels["rule_id"]]:
        if alert.labels["rule_id"] == "SR-06" and alert.labels.get("dimension") != "ip":
            continue
        target, reason = validate_target(name, alert.labels.get(label, ""), protected)
        if target is None:
            skipped.append((name, reason))
        else:
            actions.append(Action(name, target))
    return actions, skipped
