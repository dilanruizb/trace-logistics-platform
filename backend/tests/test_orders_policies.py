"""Etapa 5 — approval policies: most specific active policy, freezing on submit, no-approval
policies (AUTO_APPROVED + immediate conversion), uniqueness, permissions and scope."""

from __future__ import annotations

import pytest

from tests.helpers import ANDINA_USER, AUDITOR, SUPERVISOR, assert_error
from tests.orders_helpers import (
    API,
    approve,
    create_policy,
    create_product,
    create_request,
    get_order,
    ok,
    order_env,
    stocked,
    submit,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    env["pid"] = create_product(client, admin_headers, env["andina"], sku="POL-A")["id"]
    env["plata_pid"] = create_product(client, admin_headers, env["plata"], sku="POL-P")["id"]
    return env


def _policies(client, headers, **params):
    query = {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in params.items()}
    return ok(client.get(f"{API}/approval-policies", query_string=query, headers=headers))


def _global_policy(client, headers):
    [policy] = [p for p in _policies(client, headers)["items"] if p["customer_id"] is None]
    return policy


def _submitted(client, headers, env, customer="andina", request_type="DISPATCH"):
    pid = env["pid"] if customer == "andina" else env["plata_pid"]
    request = create_request(
        client,
        headers,
        env["wh"]["warehouse"],
        [(pid, 1)],
        customer_id=env[customer],
        request_type=request_type,
    )
    return ok(submit(client, headers, request["id"]))


def test_default_global_policy(client, admin_headers, env):
    page = _policies(client, admin_headers)
    assert page["total"] == 1
    policy = page["items"][0]
    assert policy["customer_id"] is None and policy["customer_name"] is None
    assert policy["request_type"] is None and policy["is_active"] is True
    assert policy["requires_approval"] is True and policy["required_approvals"] == 1
    assert policy["allow_self_approval"] is False


def test_most_specific_active_policy_applies(client, admin_headers, env):
    type_policy = ok(
        create_policy(client, admin_headers, request_type="DISPATCH", required_approvals=2), 201
    )
    ok(
        create_policy(client, admin_headers, customer_id=env["andina"], required_approvals=3),
        201,
    )
    exact = ok(
        create_policy(
            client,
            admin_headers,
            customer_id=env["andina"],
            request_type="PICKUP",
            requires_approval=True,
            required_approvals=1,
            allow_self_approval=True,
        ),
        201,
    )
    assert exact["customer_name"] == "Distribuidora Andina S.A."

    def frozen(customer, request_type):
        request = _submitted(client, admin_headers, env, customer, request_type)
        return request["required_approvals"], request["self_approval_allowed"]

    assert frozen("andina", "PICKUP") == (1, True)  # customer + type
    assert frozen("andina", "DISPATCH") == (3, False)  # customer
    assert frozen("plata", "DISPATCH") == (2, False)  # type
    assert frozen("plata", "INBOUND") == (1, False)  # global

    # Disabled policies do not apply: the next most specific one does.
    ok(client.post(f"{API}/approval-policies/{type_policy['id']}/disable", headers=admin_headers))
    assert frozen("plata", "DISPATCH") == (1, False)
    ok(client.post(f"{API}/approval-policies/{exact['id']}/disable", headers=admin_headers))
    assert frozen("andina", "PICKUP") == (3, False)


def test_without_any_active_policy_one_approval_is_required(client, admin_headers, env):
    default = _global_policy(client, admin_headers)
    ok(client.post(f"{API}/approval-policies/{default['id']}/disable", headers=admin_headers))
    request = _submitted(client, admin_headers, env)
    assert (request["required_approvals"], request["self_approval_allowed"]) == (1, False)


def test_policy_is_frozen_on_submit(client, admin_headers, auth_headers, env):
    request = _submitted(client, admin_headers, env)
    default = _global_policy(client, admin_headers)
    ok(
        client.patch(
            f"{API}/approval-policies/{default['id']}",
            json={"required_approvals": 3},
            headers=admin_headers,
        )
    )
    # The draft preview follows the policy; the submitted request keeps its frozen values.
    draft = create_request(
        client, admin_headers, env["wh"]["warehouse"], [(env["pid"], 1)], customer_id=env["andina"]
    )
    assert draft["required_approvals"] == 3
    detail = ok(client.get(f"{API}/requests/{request['id']}", headers=admin_headers))
    assert detail["required_approvals"] == 1
    converted = ok(approve(client, auth_headers(SUPERVISOR), request["id"]))
    assert converted["status"] == "CONVERTED"


def test_no_approval_policy_auto_approves_and_converts(client, admin_headers, env):
    wh = env["wh"]
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 5)
    ok(
        create_policy(
            client,
            admin_headers,
            customer_id=env["andina"],
            requires_approval=False,
        ),
        201,
    )
    request = create_request(
        client, admin_headers, wh["warehouse"], [(env["pid"], 4)], customer_id=env["andina"]
    )
    assert request["required_approvals"] == 0  # preview
    converted = ok(submit(client, admin_headers, request["id"]))
    assert converted["status"] == "CONVERTED" and converted["required_approvals"] == 0
    [approval] = converted["approvals"]
    assert approval["decision"] == "AUTO_APPROVED" and approval["approver"] is None
    assert approval["counts"] is True and approval["request_version"] == 1
    order = get_order(client, admin_headers, converted["order_id"])
    assert order["status"] == "RESERVED" and order["lines"][0]["reserved_quantity"] == "4.000"


def test_duplicate_active_policy_conflicts(client, admin_headers, env):
    first = ok(
        create_policy(client, admin_headers, customer_id=env["andina"], request_type="INBOUND"),
        201,
    )
    assert_error(
        create_policy(client, admin_headers, customer_id=env["andina"], request_type="INBOUND"),
        409,
        "approval_policy_already_exists",
    )
    assert_error(create_policy(client, admin_headers), 409, "approval_policy_already_exists")
    # Disable, create a new one; re-enabling the old one conflicts.
    ok(client.post(f"{API}/approval-policies/{first['id']}/disable", headers=admin_headers))
    ok(
        create_policy(client, admin_headers, customer_id=env["andina"], request_type="INBOUND"),
        201,
    )
    assert_error(
        client.post(f"{API}/approval-policies/{first['id']}/enable", headers=admin_headers),
        409,
        "approval_policy_already_exists",
    )
    assert len(_policies(client, admin_headers, is_active=False)["items"]) == 1
    assert _policies(client, admin_headers, customer_id=env["andina"])["total"] == 2


@pytest.mark.parametrize(
    "body",
    [
        {"required_approvals": 0},
        {"required_approvals": 4},
        {"required_approvals": "2"},
        {"request_type": "RETURN"},
        {"customer_id": "no-uuid"},
        {"is_active": False},
        {"customer_id": "00000000-0000-4000-8000-000000000000"},
    ],
)
def test_policy_validation(client, admin_headers, env, body):
    body = {"request_type": "PICKUP", **body}
    assert_error(create_policy(client, admin_headers, **body), 422, "validation_error")


def test_policy_update_only_rules(client, admin_headers, env):
    policy = ok(create_policy(client, admin_headers, customer_id=env["andina"]), 201)
    url = f"{API}/approval-policies/{policy['id']}"
    updated = ok(
        client.patch(
            url, json={"required_approvals": 2, "allow_self_approval": True}, headers=admin_headers
        )
    )
    assert updated["required_approvals"] == 2 and updated["allow_self_approval"] is True
    for body in (
        {"customer_id": str(env["plata"])},
        {"request_type": "DISPATCH"},
        {"required_approvals": 5},
    ):
        assert_error(client.patch(url, json=body, headers=admin_headers), 422, "validation_error")
    assert ok(client.get(url, headers=admin_headers))["required_approvals"] == 2
    assert_error(
        client.get(
            f"{API}/approval-policies/00000000-0000-4000-8000-000000000000", headers=admin_headers
        ),
        404,
        "not_found",
    )


def test_policy_permissions(client, admin_headers, auth_headers, env):
    supervisor = auth_headers(SUPERVISOR)
    # approvals.decide reads, only approvals.manage writes.
    assert _policies(client, supervisor)["total"] == 1
    assert_error(create_policy(client, supervisor, customer_id=env["andina"]), 403, "forbidden")
    default = _global_policy(client, admin_headers)
    assert_error(
        client.patch(
            f"{API}/approval-policies/{default['id']}",
            json={"required_approvals": 2},
            headers=supervisor,
        ),
        403,
        "forbidden",
    )
    assert_error(
        client.post(f"{API}/approval-policies/{default['id']}/disable", headers=supervisor),
        403,
        "forbidden",
    )
    # Neither permission.
    assert_error(client.get(f"{API}/approval-policies", headers=auth_headers(AUDITOR)), 403)
    # Customer users: internal only (even reading).
    andina = auth_headers(ANDINA_USER)
    for response in (
        client.get(f"{API}/approval-policies", headers=andina),
        client.get(f"{API}/approval-policies/{default['id']}", headers=andina),
        create_policy(client, andina, customer_id=env["andina"]),
    ):
        assert_error(response, 403, "internal_user_required")


def test_scoped_policy_manager(client, admin_headers, make_user, env):
    plata_policy = ok(create_policy(client, admin_headers, customer_id=env["plata"]), 201)
    _, headers = make_user(
        "politicas.andina@trace.local",
        ["approvals.manage", "approvals.decide"],
        role_scope=env["andina"],
    )
    ok(create_policy(client, headers, customer_id=env["andina"], required_approvals=2), 201)
    assert_error(
        create_policy(client, headers, customer_id=env["plata"]), 403, "customer_scope_violation"
    )
    # The default (global) policies need a global scope.
    assert_error(
        create_policy(client, headers, request_type="INBOUND"), 403, "customer_scope_violation"
    )
    default = _global_policy(client, admin_headers)
    assert_error(
        client.patch(
            f"{API}/approval-policies/{default['id']}",
            json={"required_approvals": 2},
            headers=headers,
        ),
        403,
        "customer_scope_violation",
    )
    # Sees the global policy and Andina's, never Plata's.
    visible = {p["customer_id"] for p in _policies(client, headers)["items"]}
    assert visible == {None, str(env["andina"])}
    assert_error(client.get(f"{API}/approval-policies/{plata_policy['id']}", headers=headers), 404)
    assert_error(
        client.get(
            f"{API}/approval-policies",
            query_string={"customer_id": str(env["plata"])},
            headers=headers,
        ),
        403,
        "customer_scope_violation",
    )
