"""Authorization coverage (security finding A-1): every ``/api/v1`` route is either on a short,
explicit allowlist of public routes or requires authentication AND a permission.

Three independent checks over ``app.url_map``:

1. metadata: ``require_permission`` leaves a ``security`` marker (and the permission codes) in the
   view function; a route without it that is not allowlisted fails the test, so a new route cannot
   ship unclassified;
2. behaviour: without a token every protected route answers 401 (never reaches the service);
3. behaviour: an authenticated user with NO role gets 403 on every permission-guarded route.
"""

from __future__ import annotations

import re

import pytest

from app import create_app
from tests.helpers import assert_error

ANY_UUID = "00000000-0000-4000-8000-000000000001"
API_PREFIX = "/api/v1"

# Public on purpose (everything else must authenticate and hold a permission).
PUBLIC_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/auth/login"): "credentials in the body; rate limited",
    ("POST", "/api/v1/auth/refresh"): "refresh cookie + CSRF double submit",
    ("POST", "/api/v1/auth/logout"): "refresh cookie + CSRF double submit",
    ("GET", "/api/v1/health"): "liveness/dependency probe",
    ("GET", "/api/v1/health/ready"): "readiness probe (no internal details)",
    (
        "POST",
        "/api/v1/integrations/carriers/<string:carrier_code>/tracking",
    ): "carrier webhook, authenticated by HMAC signature",
    ("GET", "/api/docs/openapi.json"): "OpenAPI (disabled/blocked in production)",
    ("GET", "/api/docs/swagger"): "Swagger UI (disabled/blocked in production)",
}
# Authenticated (valid session) but without a specific permission: the data is the caller's own.
AUTH_ONLY_ROUTES: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/auth/me"): "own profile",
    ("POST", "/api/v1/auth/logout-all"): "own sessions",
}
# Authenticated; the permission depends on the data (carrier vs internal, incident type...), so
# the service checks it (``require_permission()`` without codes). Covered per module in
# ``test_shipments_access`` / ``test_deliveries_access`` / ``test_incidents_access``.
SERVICE_CHECKED_ROUTES: dict[tuple[str, str], str] = {
    (
        "PATCH",
        "/api/v1/shipments/<uuid:shipment_id>",
    ): "shipments.manage or carrier shipments.track",
    (
        "POST",
        "/api/v1/shipments/<uuid:shipment_id>/delivery-attempts",
    ): "deliveries.record (carrier or internal)",
    (
        "POST",
        "/api/v1/shipments/<uuid:shipment_id>/reschedule",
    ): "deliveries.manage",
    (
        "POST",
        "/api/v1/delivery-attempts/<uuid:attempt_id>/evidences",
    ): "deliveries.record",
    (
        "POST",
        "/api/v1/delivery-attempts/<uuid:attempt_id>/evidences/<uuid:evidence_id>/void",
    ): "deliveries.manage",
    ("POST", "/api/v1/incidents/<uuid:incident_id>/close"): "depends on the incident type",
}
IGNORED_PREFIXES = ("/static/",)


def _routes() -> list[tuple[str, str, str, object]]:
    app = create_app("testing")
    found = []
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith(IGNORED_PREFIXES):
            continue
        view = app.view_functions[rule.endpoint]
        view_class = getattr(view, "view_class", None)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            handler = getattr(view_class, method.lower(), None) if view_class else view
            found.append((method, rule.rule, rule.endpoint, handler))
    return found


ROUTES = _routes()


def _manual_doc(handler) -> dict:
    return (getattr(handler, "_apidoc", None) or {}).get("manual_doc", {})


def _guarded(handler) -> bool:
    return _manual_doc(handler).get("security") == [{"bearerAuth": []}]


def _permissions(handler) -> list[str]:
    description = _manual_doc(handler).get("description", "")
    return (
        re.findall(r"`([a-z_]+\.[a-z_]+)`", description)
        if "Permisos requeridos" in description
        else []
    )


def _concrete(rule: str) -> str:
    path = re.sub(r"<uuid:[^>]+>", ANY_UUID, rule)
    path = re.sub(r"<int:[^>]+>", "1", path)
    return re.sub(r"<(?:string:|path:)?[^>]+>", "x", path)


def _is_public(method: str, rule: str) -> bool:
    return (method, rule) in PUBLIC_ROUTES or not rule.startswith(API_PREFIX)


def test_there_are_routes_to_check():
    assert len(ROUTES) > 150
    assert any(rule.startswith(API_PREFIX) for _, rule, _, _ in ROUTES)


def test_every_route_is_classified_as_public_or_guarded():
    unclassified = []
    for method, rule, endpoint, handler in ROUTES:
        if (method, rule) in PUBLIC_ROUTES:
            assert not _guarded(handler), f"{method} {rule} is allowlisted but guarded: clean up"
            continue
        if rule.startswith("/api/docs"):
            continue
        if not _guarded(handler):
            unclassified.append(f"{method} {rule} ({endpoint})")
    assert unclassified == [], (
        "Routes without require_permission and not in PUBLIC_ROUTES: " + ", ".join(unclassified)
    )


def test_every_api_route_requires_a_permission_unless_explicitly_auth_only():
    missing = []
    for method, rule, endpoint, handler in ROUTES:
        if not rule.startswith(API_PREFIX) or (method, rule) in PUBLIC_ROUTES:
            continue
        if (method, rule) in {**AUTH_ONLY_ROUTES, **SERVICE_CHECKED_ROUTES}:
            assert not _permissions(handler), f"{method} {rule} declares permissions: reclassify"
            continue
        if not _permissions(handler):
            missing.append(f"{method} {rule} ({endpoint})")
    assert missing == [], "Routes that authenticate but ask for no permission: " + ", ".join(
        missing
    )


def test_allowlists_have_no_stale_entries():
    existing = {(method, rule) for method, rule, _, _ in ROUTES}
    assert set(PUBLIC_ROUTES) <= existing, set(PUBLIC_ROUTES) - existing
    assert set(AUTH_ONLY_ROUTES) <= existing, set(AUTH_ONLY_ROUTES) - existing
    assert set(SERVICE_CHECKED_ROUTES) <= existing, set(SERVICE_CHECKED_ROUTES) - existing
    assert not set(PUBLIC_ROUTES) & set(AUTH_ONLY_ROUTES) & set(SERVICE_CHECKED_ROUTES)


def test_public_allowlist_is_minimal():
    # Only these entry points may be reachable without a session (docs excluded from production).
    api_public = {rule for (_, rule) in PUBLIC_ROUTES if rule.startswith(API_PREFIX)}
    assert api_public == {
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/health",
        "/api/v1/health/ready",
        "/api/v1/integrations/carriers/<string:carrier_code>/tracking",
    }


@pytest.mark.parametrize(
    ("method", "rule"),
    [(m, r) for m, r, _, _ in ROUTES if r.startswith(API_PREFIX) and not _is_public(m, r)],
)
def test_protected_route_rejects_requests_without_token(client, method, rule):
    response = client.open(_concrete(rule), method=method, json={})
    assert_error(response, 401)


@pytest.mark.usefixtures("demo_data")
def test_authenticated_user_without_roles_is_forbidden_everywhere(client, make_user):
    _, headers = make_user("sin-roles@qa.test")
    unexpected = []
    for method, rule, _, _handler in ROUTES:
        if not rule.startswith(API_PREFIX) or _is_public(method, rule):
            continue
        if (method, rule) in AUTH_ONLY_ROUTES:
            continue
        response = client.open(_concrete(rule), method=method, json={}, headers=headers)
        # Service-checked routes may answer 422/404 to an empty body / unknown id, never success.
        allowed = (403, 404, 422) if (method, rule) in SERVICE_CHECKED_ROUTES else (403,)
        if response.status_code not in allowed:
            unexpected.append((method, rule, response.status_code))
    assert unexpected == []


@pytest.mark.usefixtures("demo_data")
def test_carrier_webhook_rejects_unsigned_and_badly_signed_requests(client):
    path = "/api/v1/integrations/carriers/APICO/tracking"
    unsigned = client.post(path, json={"events": []})
    assert unsigned.status_code in (401, 404), unsigned.get_json()
    bad = client.post(
        path, json={"events": []}, headers={"X-Trace-Signature": "sha256=" + "0" * 64}
    )
    assert bad.status_code in (401, 404), bad.get_json()
