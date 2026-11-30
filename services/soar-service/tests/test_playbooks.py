import pytest

from soar_service.config import Settings
from soar_service.playbooks import Action, Alert, plan


@pytest.mark.parametrize(
    "rule_id,labels,expected",
    [
        (
            "SR-01",
            {"user": "DEV-P03-A", "client_ip": "172.30.20.2"},
            [Action("quarantine_device", "DEV-P03-A"), Action("block_ip", "172.30.20.2")],
        ),
        ("SR-04", {"device_id": "DEV-P01-A"}, [Action("quarantine_device", "DEV-P01-A")]),
        ("SR-05", {"device_id": "DEV-P02-A"}, [Action("quarantine_device", "DEV-P02-A")]),
        ("SR-06", {"identity": "192.0.2.2", "dimension": "ip"}, [Action("block_ip", "192.0.2.2")]),
        ("SR-06", {"identity": "account", "dimension": "account"}, []),
        ("SR-02", {}, []),
        ("SR-03", {}, []),
        ("SR-07", {}, []),
    ],
)
def test_playbook_mapping(rule_id, labels, expected):
    firing = Alert(status="firing", labels={"rule_id": rule_id, **labels})
    assert plan(firing, Settings().protected_networks()) == (expected, [])
