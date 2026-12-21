"""Outbound integration endpoints: CRUD, permissions, customer scope, URL validation (SSRF,
https in production, credentials in the URL) and secret handling."""

from __future__ import annotations

import ipaddress
import socket
import uuid

import pytest

from tests.audit_helpers import audit_rows
from tests.helpers import ANDINA_USER, assert_error, mongo_events
from tests.notifications_helpers import API

pytestmark = pytest.mark.usefixtures("demo_data")

SECRET_ENV = "QA_HOOK_SECRET"
SECRET_VALUE = "qa-secret-value-NEVER-EXPOSE-9f3a"
PUBLIC_URL = "https://hooks.example.com/trace"


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv(SECRET_ENV, SECRET_VALUE)
    monkeypatch.setenv("QA_OTHER_SECRET", "other-secret-value")


@pytest.fixture
def public_dns(monkeypatch):
    """Resolve every host to a public address (no real DNS in the test environment)."""

    real = socket.getaddrinfo

    def fake(host, port, *args, **kwargs):
        try:
            ipaddress.ip_address(host.strip("[]"))
        except ValueError:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return real(host, port, *args, **kwargs)  # IP literals resolve to themselves

    monkeypatch.setattr("app.modules.integrations.outbound.socket.getaddrinfo", fake)


def body(customer_id, **extra):
    data = {
        "customer_id": str(customer_id),
        "name": f"Webhook {uuid.uuid4().hex[:6]}",
        "url": PUBLIC_URL,
        "event_types": ["incident.opened", "shipment.dispatched"],
        "secret_env": SECRET_ENV,
        "is_active": True,
    }
    data.update(extra)
    return data


def create(client, headers, customer_id, **extra):
    return client.post(
        f"{API}/integrations/endpoints", json=body(customer_id, **extra), headers=headers
    )


def created(client, headers, customer_id, **extra):
    response = create(client, headers, customer_id, **extra)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


# --------------------------------------------------------------------------- CRUD
def test_create_get_list_and_patch_an_endpoint(client, admin_headers, demo_data, public_dns):
    endpoint = created(client, admin_headers, demo_data["andina"], name="ERP")
    assert endpoint["customer_id"] == str(demo_data["andina"])
    assert endpoint["name"] == "ERP" and endpoint["url"] == PUBLIC_URL
    assert endpoint["event_types"] == ["incident.opened", "shipment.dispatched"]
    assert endpoint["secret_env"] == SECRET_ENV and endpoint["secret_configured"] is True
    assert endpoint["is_active"] is True
    assert SECRET_VALUE not in str(endpoint)
    assert not {"secret", "secret_value", "signature"} & set(endpoint)

    got = client.get(f"{API}/integrations/endpoints/{endpoint['id']}", headers=admin_headers)
    assert got.status_code == 200 and got.get_json() == endpoint
    listing = client.get(f"{API}/integrations/endpoints", headers=admin_headers).get_json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == endpoint["id"]
    assert (
        client.get(
            f"{API}/integrations/endpoints?is_active=false", headers=admin_headers
        ).get_json()["total"]
        == 0
    )

    patched = client.patch(
        f"{API}/integrations/endpoints/{endpoint['id']}",
        json={"name": "ERP v2", "event_types": ["order.approved"], "is_active": False},
        headers=admin_headers,
    )
    assert patched.status_code == 200, patched.get_json()
    assert patched.get_json()["name"] == "ERP v2" and patched.get_json()["is_active"] is False
    assert patched.get_json()["event_types"] == ["order.approved"]
    # No physical delete endpoint exists.
    assert (
        client.delete(
            f"{API}/integrations/endpoints/{endpoint['id']}", headers=admin_headers
        ).status_code
        == 405
    )


def test_duplicate_name_for_the_same_customer_is_409_but_allowed_for_another(
    client, admin_headers, demo_data, public_dns
):
    created(client, admin_headers, demo_data["andina"], name="Dup")
    assert_error(
        create(client, admin_headers, demo_data["andina"], name="Dup"),
        409,
        "integration_endpoint_name_exists",
    )
    assert create(client, admin_headers, demo_data["plata"], name="Dup").status_code == 201


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"event_types": []}, "validation_error"),
        ({"event_types": ["nope.nope"]}, "validation_error"),
        ({"secret_env": "minuscula"}, "validation_error"),
        ({"secret_env": "1BAD"}, "validation_error"),
        ({"name": "   "}, "validation_error"),
        ({"url": "x" * 600}, "validation_error"),
        ({"secret_env": None}, "secret_env_required"),
        ({"secret_env": "JWT_SECRET_KEY"}, "secret_env_reserved"),
        ({"secret_env": "DATABASE_URL"}, "secret_env_reserved"),
        ({"secret_env": "SMTP_PASSWORD"}, "secret_env_reserved"),
        ({"secret_env": "MONGO_URI"}, "secret_env_reserved"),
        ({"secret_env": "QA_NOT_DEFINED_ANYWHERE"}, "secret_env_not_set"),
        ({"surprise": 1}, "validation_error"),
    ],
)
def test_endpoint_validation(client, admin_headers, demo_data, public_dns, override, code):
    assert_error(create(client, admin_headers, demo_data["andina"], **override), 422, code)


def test_inactive_endpoint_may_omit_the_secret_but_cannot_be_activated_without_one(
    client, admin_headers, demo_data, public_dns
):
    endpoint = created(client, admin_headers, demo_data["andina"], secret_env=None, is_active=False)
    assert endpoint["secret_env"] is None and endpoint["secret_configured"] is False
    assert_error(
        client.patch(
            f"{API}/integrations/endpoints/{endpoint['id']}",
            json={"is_active": True},
            headers=admin_headers,
        ),
        422,
        "secret_env_required",
    )
    activated = client.patch(
        f"{API}/integrations/endpoints/{endpoint['id']}",
        json={"is_active": True, "secret_env": SECRET_ENV},
        headers=admin_headers,
    )
    assert activated.status_code == 200 and activated.get_json()["is_active"] is True


def test_patch_rejects_empty_unknown_and_bad_changes(client, admin_headers, demo_data, public_dns):
    endpoint = created(client, admin_headers, demo_data["andina"])
    url = f"{API}/integrations/endpoints/{endpoint['id']}"
    for bad in ({}, {"customer_id": str(demo_data["plata"])}, {"id": str(uuid.uuid4())}):
        assert_error(client.patch(url, json=bad, headers=admin_headers), 422, "validation_error")
    assert_error(
        client.patch(url, json={"url": "http://127.0.0.1/x"}, headers=admin_headers),
        422,
        "integration_host_not_allowed",
    )
    assert_error(
        client.patch(url, json={"secret_env": "JWT_SECRET_KEY"}, headers=admin_headers),
        422,
        "secret_env_reserved",
    )
    unchanged = client.get(url, headers=admin_headers).get_json()
    assert unchanged["url"] == PUBLIC_URL and unchanged["secret_env"] == SECRET_ENV


def test_unknown_or_inactive_customer_is_rejected(client, admin_headers, demo_data, public_dns):
    assert_error(create(client, admin_headers, uuid.uuid4()), 422, "customer_inactive")
    client.post(f"{API}/customers/{demo_data['plata']}/disable", headers=admin_headers)
    assert_error(create(client, admin_headers, demo_data["plata"]), 422, "customer_inactive")


def test_secret_value_is_never_stored_audited_or_published(
    client, app, admin_headers, demo_data, public_dns
):
    endpoint = created(client, admin_headers, demo_data["andina"])
    client.patch(
        f"{API}/integrations/endpoints/{endpoint['id']}",
        json={"name": "Renombrado"},
        headers=admin_headers,
    )
    rows = audit_rows(app, "entity_type = 'integration_endpoints'")
    assert [r["operation"] for r in rows] == ["INSERT", "UPDATE"]
    assert SECRET_VALUE not in str(rows)
    events = mongo_events("integration_endpoint.created") + mongo_events(
        "integration_endpoint.updated"
    )
    assert len(events) == 2 and SECRET_VALUE not in str(events)
    assert events[0]["payload"]["host"] == "hooks.example.com"
    assert "url" not in events[0]["payload"]  # only the host, never path/query


# --------------------------------------------------------------------------- permissions / scope
def test_endpoints_require_authentication_and_the_permission(
    client, auth_headers, make_user, demo_data
):
    assert_error(client.get(f"{API}/integrations/endpoints"), 401)
    for headers in (auth_headers("operador@trace.local"), auth_headers("supervisor@trace.local")):
        assert_error(client.get(f"{API}/integrations/endpoints", headers=headers), 403, "forbidden")
        assert_error(client.get(f"{API}/integrations/status", headers=headers), 403, "forbidden")
        assert_error(
            client.post(
                f"{API}/integrations/endpoints", json=body(demo_data["andina"]), headers=headers
            ),
            403,
            "forbidden",
        )


def test_external_users_get_internal_user_required_even_holding_the_permission(
    client, make_user, auth_headers, admin_headers, demo_data, public_dns
):
    endpoint = created(client, admin_headers, demo_data["andina"])
    _, external = make_user(
        "externo-int@qa.test",
        ["integrations.manage"],
        customer_id=demo_data["andina"],
        role_scope=demo_data["andina"],
    )
    for method, path, payload in (
        ("get", "/integrations/endpoints", None),
        ("post", "/integrations/endpoints", body(demo_data["andina"])),
        ("get", f"/integrations/endpoints/{endpoint['id']}", None),
        ("patch", f"/integrations/endpoints/{endpoint['id']}", {"name": "x"}),
        ("post", f"/integrations/endpoints/{endpoint['id']}/test", None),
        ("get", "/integrations/deliveries", None),
        ("post", f"/integrations/deliveries/{uuid.uuid4()}/retry", None),
        ("get", "/integrations/status", None),
    ):
        kwargs = {"headers": external}
        if payload is not None:
            kwargs["json"] = payload
        assert_error(
            getattr(client, method)(f"{API}{path}", **kwargs), 403, "internal_user_required"
        )
    # The plain customer user does not even hold the permission.
    assert_error(
        client.get(f"{API}/integrations/endpoints", headers=auth_headers(ANDINA_USER)),
        403,
        "internal_user_required",
    )


def test_scoped_internal_user_only_manages_endpoints_of_its_customer(
    client, make_user, admin_headers, demo_data, public_dns
):
    andina_ep = created(client, admin_headers, demo_data["andina"], name="A")
    plata_ep = created(client, admin_headers, demo_data["plata"], name="B")
    _, scoped = make_user(
        "scoped-int@qa.test", ["integrations.manage"], role_scope=demo_data["andina"]
    )
    listing = client.get(f"{API}/integrations/endpoints", headers=scoped).get_json()
    assert [i["id"] for i in listing["items"]] == [andina_ep["id"]]
    assert (
        client.get(f"{API}/integrations/endpoints/{andina_ep['id']}", headers=scoped).status_code
        == 200
    )
    # Out of scope by id -> 404 (existence not revealed)
    for method, suffix, payload in (
        ("get", "", None),
        ("patch", "", {"name": "hack"}),
        ("post", "/test", None),
    ):
        kwargs = {"headers": scoped}
        if payload is not None:
            kwargs["json"] = payload
        assert_error(
            getattr(client, method)(
                f"{API}/integrations/endpoints/{plata_ep['id']}{suffix}", **kwargs
            ),
            404,
        )
    # Explicit customer outside the scope -> 403 customer_scope_violation
    assert_error(create(client, scoped, demo_data["plata"]), 403, "customer_scope_violation")
    assert_error(
        client.get(
            f"{API}/integrations/endpoints?customer_id={demo_data['plata']}", headers=scoped
        ),
        403,
        "customer_scope_violation",
    )
    assert_error(
        client.get(f"{API}/integrations/status?customer_id={demo_data['plata']}", headers=scoped),
        403,
        "customer_scope_violation",
    )
    assert create(client, scoped, demo_data["andina"], name="mine").status_code == 201
    assert (
        client.get(
            f"{API}/integrations/endpoints/{plata_ep['id']}", headers=admin_headers
        ).get_json()["name"]
        == "B"
    )


# --------------------------------------------------------------------------- URL validation (SSRF)
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080/hook",
        "https://127.0.0.1/hook",
        "http://localhost/hook",
        "http://localhost:5000/api/v1/auth/login",
        "http://[::1]/hook",
        "http://10.0.0.5/hook",
        "http://172.16.0.9/hook",
        "http://192.168.1.10/hook",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/hook",
        "http://0.0.0.0/hook",
        "http://[::ffff:127.0.0.1]/hook",
        "http://[::ffff:10.0.0.1]/hook",
        "http://[fe80::1]/hook",
        "http://[fd00::1]/hook",
        "http://224.0.0.1/hook",
    ],
)
def test_private_loopback_and_metadata_hosts_are_rejected(client, admin_headers, demo_data, url):
    error = assert_error(create(client, admin_headers, demo_data["andina"], url=url), 422)
    assert error["code"] in ("integration_host_not_allowed", "integration_url_invalid")
    assert error["code"] == "integration_host_not_allowed"
    assert (
        client.get(f"{API}/integrations/endpoints", headers=admin_headers).get_json()["total"] == 0
    )


def test_a_hostname_that_resolves_to_a_private_address_is_rejected(
    client, admin_headers, demo_data, monkeypatch
):
    def private(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", port))]

    monkeypatch.setattr("app.modules.integrations.outbound.socket.getaddrinfo", private)
    assert_error(
        create(client, admin_headers, demo_data["andina"], url="https://rebind.example.com/x"),
        422,
        "integration_host_not_allowed",
    )


def test_a_hostname_with_any_private_address_among_several_is_rejected(
    client, admin_headers, demo_data, monkeypatch
):
    def mixed(host, port, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0)),
        ]

    monkeypatch.setattr("app.modules.integrations.outbound.socket.getaddrinfo", mixed)
    assert_error(
        create(client, admin_headers, demo_data["andina"], url="https://mixed.example.com/x"),
        422,
        "integration_host_not_allowed",
    )


def test_unresolvable_host_is_rejected(client, admin_headers, demo_data, monkeypatch):
    def fail(*args, **kwargs):
        raise socket.gaierror("no such host")

    monkeypatch.setattr("app.modules.integrations.outbound.socket.getaddrinfo", fail)
    assert_error(
        create(client, admin_headers, demo_data["andina"], url="https://nope.invalid/x"),
        422,
        "integration_host_unresolvable",
    )


@pytest.mark.parametrize(
    "url",
    [
        "ftp://hooks.example.com/x",
        "file:///etc/passwd",
        "gopher://hooks.example.com/",
        "javascript:alert(1)",
        "https://",
        "hooks.example.com/x",
        "https://user:password@hooks.example.com/x",
        "https://user@hooks.example.com/x",
        "https://hooks.example.com/a b",
        "https://hooks.example.com:notaport/x",
    ],
)
def test_malformed_or_non_http_urls_and_credentials_are_rejected(
    client, admin_headers, demo_data, public_dns, url
):
    response = create(client, admin_headers, demo_data["andina"], url=url)
    assert response.status_code == 422, response.get_json()
    assert response.get_json()["error"]["code"] in ("integration_url_invalid", "validation_error")


def test_public_https_url_is_accepted(client, admin_headers, demo_data, public_dns):
    assert create(client, admin_headers, demo_data["andina"]).status_code == 201


def test_https_is_mandatory_when_the_environment_requires_it(
    client, app, admin_headers, demo_data, public_dns
):
    app.config["INTEGRATIONS_REQUIRE_HTTPS"] = True  # what ProductionConfig sets
    assert_error(
        create(client, admin_headers, demo_data["andina"], url="http://hooks.example.com/x"),
        422,
        "integration_url_not_https",
    )
    assert create(client, admin_headers, demo_data["andina"]).status_code == 201


def test_private_hosts_flag_is_refused_by_the_production_configuration(monkeypatch):
    from app.core.config import ProductionConfig

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INTEGRATIONS_ALLOW_PRIVATE_HOSTS", "true")
    config = ProductionConfig()
    with pytest.raises(RuntimeError, match="INTEGRATIONS_ALLOW_PRIVATE_HOSTS"):
        config.validate()
    assert config.INTEGRATIONS_REQUIRE_HTTPS is True
