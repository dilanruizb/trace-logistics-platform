"""Etapa 5 — approval decisions: segregation of duties, one decision per version, withdraw
invalidates earlier approvals, quantities of the last approver, rejection, pending inbox."""

from __future__ import annotations

import pytest

from tests.helpers import (
    ANDINA_USER,
    AUDITOR,
    PLATA_USER,
    SUPERVISOR,
    assert_error,
    mongo_events,
)
from tests.orders_helpers import (
    API,
    approve,
    create_policy,
    create_product,
    create_request,
    get_order,
    get_request,
    line_body,
    ok,
    order_env,
    reject,
    scalar,
    stocked,
    submit,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, make_user, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh = env["wh"]
    env["pid"] = create_product(client, admin_headers, env["andina"], sku="APR-1")["id"]
    env["pid2"] = create_product(client, admin_headers, env["andina"], sku="APR-2")["id"]
    env["plata_pid"] = create_product(client, admin_headers, env["plata"], sku="APR-P")["id"]
    for pid in (env["pid"], env["pid2"]):
        stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], pid, 20)
    env["supervisor"] = auth_headers(SUPERVISOR)
    env["supervisor2_id"], env["supervisor2"] = make_user(
        "supervisor2@trace.local", role="SUPERVISOR"
    )
    return env


def _submitted(client, headers, env, lines=None, customer="andina"):
    request = create_request(
        client,
        headers,
        env["wh"]["warehouse"],
        lines or [(env["pid"], 10)],
        customer_id=env[customer],
    )
    return ok(submit(client, headers, request["id"]))


def _two_approvals(client, admin_headers, env, **extra):
    ok(
        create_policy(
            client, admin_headers, customer_id=env["andina"], required_approvals=2, **extra
        ),
        201,
    )


def _pending_numbers(client, headers, **params):
    page = ok(client.get(f"{API}/approvals/pending", query_string=params, headers=headers))
    return [item["number"] for item in page["items"]]


# =========================================================================== segregation
def test_requester_cannot_approve_own_request(client, admin_headers, env):
    request = _submitted(client, admin_headers, env)
    assert_error(approve(client, admin_headers, request["id"]), 403, "self_approval_not_allowed")
    assert_error(reject(client, admin_headers, request["id"]), 403, "self_approval_not_allowed")
    assert get_request(client, admin_headers, request["id"])["status"] == "SUBMITTED"


def test_self_approval_allowed_by_policy(client, admin_headers, env):
    ok(
        create_policy(client, admin_headers, customer_id=env["andina"], allow_self_approval=True),
        201,
    )
    request = _submitted(client, admin_headers, env)
    assert request["self_approval_allowed"] is True
    converted = ok(approve(client, admin_headers, request["id"], notes="Autoaprobado"))
    assert converted["status"] == "CONVERTED"
    assert converted["approvals"][0]["approver"]["full_name"] == "Admin TRACE"
    assert converted["approvals"][0]["notes"] == "Autoaprobado"


# =========================================================================== decisions
def test_two_approvers_and_one_decision_per_version(client, admin_headers, env):
    _two_approvals(client, admin_headers, env)
    request = _submitted(client, admin_headers, env)
    assert request["required_approvals"] == 2

    first = ok(approve(client, env["supervisor"], request["id"]))
    assert first["status"] == "SUBMITTED" and first["order_id"] is None
    assert [(a["decision"], a["counts"]) for a in first["approvals"]] == [("APPROVED", True)]
    assert_error(
        approve(client, env["supervisor"], request["id"]), 409, "approval_already_recorded"
    )
    assert_error(reject(client, env["supervisor"], request["id"]), 409, "approval_already_recorded")

    second = ok(approve(client, env["supervisor2"], request["id"]))
    assert second["status"] == "CONVERTED" and second["order_number"] == "PED-000001"
    assert len(second["approvals"]) == 2
    assert_error(approve(client, env["supervisor2"], request["id"]), 409, "request_not_pending")


def test_withdraw_invalidates_previous_approvals(client, admin_headers, env):
    _two_approvals(client, admin_headers, env)
    request = _submitted(client, admin_headers, env)
    ok(approve(client, env["supervisor"], request["id"]))
    ok(
        client.post(
            f"{API}/requests/{request['id']}/withdraw",
            json={"reason": "Cambiar cantidades"},
            headers=admin_headers,
        )
    )
    ok(submit(client, admin_headers, request["id"]))
    detail = get_request(client, admin_headers, request["id"])
    assert detail["version"] == 2
    assert [(a["request_version"], a["counts"]) for a in detail["approvals"]] == [(1, False)]

    # The earlier approver decides again on the new version; two new approvals are needed.
    again = ok(approve(client, env["supervisor"], request["id"]))
    assert again["status"] == "SUBMITTED"
    assert sorted((a["request_version"], a["counts"]) for a in again["approvals"]) == [
        (1, False),
        (2, True),
    ]
    assert ok(approve(client, env["supervisor2"], request["id"]))["status"] == "CONVERTED"


def test_approved_quantities_of_the_last_approver(client, admin_headers, env):
    _two_approvals(client, admin_headers, env)
    request = _submitted(client, admin_headers, env, [(env["pid"], 10), (env["pid2"], 6)])
    first_line, second_line = (line["id"] for line in request["lines"])

    ok(
        approve(
            client,
            env["supervisor"],
            request["id"],
            lines=[{"line_id": first_line, "approved_quantity": "4"}],
        )
    )
    converted = ok(
        approve(
            client,
            env["supervisor2"],
            request["id"],
            lines=[
                {"line_id": first_line, "approved_quantity": "7"},
                {"line_id": second_line, "approved_quantity": "0"},
            ],
        )
    )
    order = get_order(client, admin_headers, converted["order_id"])
    assert [
        (line["requested_quantity"], line["approved_quantity"], line["reserved_quantity"])
        for line in order["lines"]
    ] == [("10.000", "7.000", "7.000"), ("6.000", "0.000", "0.000")]
    assert order["status"] == "RESERVED"


def test_omitted_lines_are_approved_as_requested(client, admin_headers, env):
    _two_approvals(client, admin_headers, env)
    request = _submitted(client, admin_headers, env, [(env["pid"], 10), (env["pid2"], 6)])
    first_line = request["lines"][0]["id"]
    ok(
        approve(
            client,
            env["supervisor"],
            request["id"],
            lines=[{"line_id": first_line, "approved_quantity": "1"}],
        )
    )
    # The last approver sends no lines: everything as requested.
    converted = ok(approve(client, env["supervisor2"], request["id"]))
    order = get_order(client, admin_headers, converted["order_id"])
    assert [line["approved_quantity"] for line in order["lines"]] == ["10.000", "6.000"]


@pytest.mark.parametrize(
    ("make_lines", "code"),
    [
        (
            lambda ids: [{"line_id": ids[0], "approved_quantity": "11"}],
            "approved_exceeds_requested",
        ),
        (
            lambda ids: [
                {"line_id": ids[0], "approved_quantity": "0"},
                {"line_id": ids[1], "approved_quantity": "0"},
            ],
            "nothing_approved",
        ),
        (lambda ids: [{"line_id": ids[0], "approved_quantity": "-1"}], "validation_error"),
        (lambda ids: [{"line_id": ids[0], "approved_quantity": "1.5"}], "validation_error"),
        (
            lambda ids: [
                {"line_id": ids[0], "approved_quantity": "1"},
                {"line_id": ids[0], "approved_quantity": "2"},
            ],
            "validation_error",
        ),
        (
            lambda ids: [
                {"line_id": "00000000-0000-4000-8000-000000000000", "approved_quantity": "1"}
            ],
            "validation_error",
        ),
    ],
)
def test_invalid_approved_quantities(client, admin_headers, env, make_lines, code):
    request = _submitted(client, admin_headers, env, [(env["pid"], 10), (env["pid2"], 6)])
    ids = [line["id"] for line in request["lines"]]
    assert_error(
        approve(client, env["supervisor"], request["id"], lines=make_lines(ids)), 422, code
    )
    detail = get_request(client, admin_headers, request["id"])
    assert detail["status"] == "SUBMITTED" and detail["approvals"] == []


def test_reject_with_reason(client, admin_headers, env):
    request = _submitted(client, admin_headers, env)
    assert_error(reject(client, env["supervisor"], request["id"], reason="no"), 422)
    assert_error(
        client.post(f"{API}/requests/{request['id']}/reject", json={}, headers=env["supervisor"]),
        422,
    )
    rejected = ok(
        reject(client, env["supervisor"], request["id"], reason="Cliente con deuda", notes="Ver")
    )
    assert rejected["status"] == "REJECTED"
    assert rejected["rejection_reason"] == "Cliente con deuda"
    [decision] = rejected["approvals"]
    assert (
        decision["decision"] == "REJECTED" and decision["rejection_reason"] == "Cliente con deuda"
    )
    assert decision["approver"]["full_name"] == "Sofía Supervisora"
    # Terminal.
    assert_error(approve(client, env["supervisor2"], request["id"]), 409, "request_not_pending")
    assert_error(reject(client, env["supervisor2"], request["id"]), 409, "request_not_pending")
    assert_error(
        client.post(
            f"{API}/requests/{request['id']}/cancel", json={"reason": "x"}, headers=admin_headers
        ),
        409,
        "request_not_cancellable",
    )


def test_rejection_after_a_partial_approval(client, admin_headers, env):
    _two_approvals(client, admin_headers, env)
    request = _submitted(client, admin_headers, env)
    ok(approve(client, env["supervisor"], request["id"]))
    rejected = ok(reject(client, env["supervisor2"], request["id"], reason="Sin presupuesto"))
    assert rejected["status"] == "REJECTED" and rejected["order_id"] is None
    assert [a["decision"] for a in rejected["approvals"]] == ["APPROVED", "REJECTED"]


def test_draft_and_cancelled_requests_are_not_pending(client, admin_headers, env):
    draft = create_request(
        client, admin_headers, env["wh"]["warehouse"], [(env["pid"], 1)], customer_id=env["andina"]
    )
    assert_error(approve(client, env["supervisor"], draft["id"]), 409, "request_not_pending")
    ok(
        client.post(
            f"{API}/requests/{draft['id']}/cancel", json={"reason": "x"}, headers=admin_headers
        )
    )
    assert_error(approve(client, env["supervisor"], draft["id"]), 409, "request_not_pending")


# =========================================================================== access
def test_customer_users_and_users_without_permission(client, admin_headers, auth_headers, env):
    request = _submitted(client, admin_headers, env)
    andina = auth_headers(ANDINA_USER)
    for response in (
        approve(client, andina, request["id"]),
        reject(client, andina, request["id"]),
        client.get(f"{API}/approvals/pending", headers=andina),
    ):
        assert_error(response, 403, "internal_user_required")
    auditor = auth_headers(AUDITOR)
    assert_error(approve(client, auditor, request["id"]), 403, "forbidden")
    assert_error(client.get(f"{API}/approvals/pending", headers=auditor), 403, "forbidden")
    # A customer user holding approvals.decide is still rejected (internal only).
    assert_error(approve(client, auth_headers(PLATA_USER), request["id"]), 403)


def test_scoped_approver_only_reaches_its_customer(client, admin_headers, make_user, env):
    andina_request = _submitted(client, admin_headers, env)
    plata_request = _submitted(client, admin_headers, env, [(env["plata_pid"], 1)], "plata")
    _, headers = make_user(
        "aprobador.andina@trace.local",
        ["approvals.decide", "requests.read"],
        role_scope=env["andina"],
    )
    assert _pending_numbers(client, headers) == [andina_request["number"]]
    assert_error(approve(client, headers, plata_request["id"]), 404, "not_found")
    assert ok(approve(client, headers, andina_request["id"]))["status"] == "CONVERTED"


def test_pending_inbox(client, admin_headers, env):
    _two_approvals(client, admin_headers, env)
    by_admin = _submitted(client, admin_headers, env)
    by_supervisor = _submitted(client, env["supervisor"], env, [(env["pid2"], 1)])
    create_request(  # draft: never pending
        client, admin_headers, env["wh"]["warehouse"], [(env["pid"], 1)], customer_id=env["andina"]
    )

    # Own requests are excluded (no self-approval).
    assert _pending_numbers(client, admin_headers) == [by_supervisor["number"]]
    assert _pending_numbers(client, env["supervisor"]) == [by_admin["number"]]
    assert _pending_numbers(client, env["supervisor2"]) == [
        by_admin["number"],
        by_supervisor["number"],
    ]
    # Once decided on the version, it leaves the decider's inbox (still in the others').
    ok(approve(client, env["supervisor2"], by_admin["id"]))
    assert _pending_numbers(client, env["supervisor2"]) == [by_supervisor["number"]]
    assert _pending_numbers(client, env["supervisor"]) == [by_admin["number"]]
    # Filters.
    assert _pending_numbers(client, env["supervisor2"], request_type="INBOUND") == []
    assert _pending_numbers(client, env["supervisor2"], customer_id=str(env["andina"])) == [
        by_supervisor["number"]
    ]
    assert_error(
        client.get(f"{API}/approvals/pending", query_string={"status": "X"}, headers=admin_headers),
        422,
    )


def test_pending_inbox_includes_own_when_self_approval_allowed(client, admin_headers, env):
    ok(
        create_policy(client, admin_headers, customer_id=env["andina"], allow_self_approval=True),
        201,
    )
    own = _submitted(client, admin_headers, env)
    assert _pending_numbers(client, admin_headers) == [own["number"]]


def test_pending_inbox_ordered_by_priority(client, admin_headers, env):
    numbers = []
    for priority in ("LOW", "URGENT", "NORMAL", "HIGH"):
        request = create_request(
            client,
            admin_headers,
            env["wh"]["warehouse"],
            [line_body(env["pid"], 1)],
            customer_id=env["andina"],
            priority=priority,
        )
        ok(submit(client, admin_headers, request["id"]))
        numbers.append((priority, request["number"]))
    by_priority = dict(numbers)
    assert _pending_numbers(client, env["supervisor"]) == [
        by_priority["URGENT"],
        by_priority["HIGH"],
        by_priority["NORMAL"],
        by_priority["LOW"],
    ]


# =========================================================================== atomicity
def test_failed_inbound_conversion_leaves_nothing(app, client, admin_headers, env):
    request = create_request(
        client,
        admin_headers,
        env["wh"]["warehouse"],
        [(env["pid"], 3)],
        customer_id=env["andina"],
        request_type="INBOUND",
    )
    ok(submit(client, admin_headers, request["id"]))
    receipt_orders = scalar(app, "SELECT count(*) FROM receipt_orders")
    ok(client.post(f"{API}/products/{env['pid']}/disable", headers=admin_headers))

    assert_error(approve(client, env["supervisor"], request["id"]), 409, "product_inactive")
    detail = get_request(client, admin_headers, request["id"])
    assert detail["status"] == "SUBMITTED" and detail["approvals"] == []
    assert scalar(app, "SELECT count(*) FROM receipt_orders") == receipt_orders
    assert scalar(app, "SELECT count(*) FROM request_approvals") == 0
    assert mongo_events("approval.approved") == []


def test_failed_outbound_conversion_leaves_nothing(app, client, admin_headers, env):
    other = order_env(client, admin_headers, {"andina": env["andina"], "plata": env["plata"]}, "B2")
    request = create_request(
        client,
        admin_headers,
        other["wh"]["warehouse"],
        [(env["pid"], 3)],
        customer_id=env["andina"],
    )
    ok(submit(client, admin_headers, request["id"]))
    ok(client.post(f"{API}/warehouses/{other['wh']['warehouse']}/disable", headers=admin_headers))

    assert_error(approve(client, env["supervisor"], request["id"]), 409, "warehouse_inactive")
    detail = get_request(client, admin_headers, request["id"])
    assert detail["status"] == "SUBMITTED" and detail["approvals"] == []
    for table in ("orders", "order_lines", "order_events", "request_approvals"):
        assert scalar(app, f"SELECT count(*) FROM {table}") == 0, table  # noqa: S608
    assert scalar(app, "SELECT count(*) FROM inventory_reservations") == 0
