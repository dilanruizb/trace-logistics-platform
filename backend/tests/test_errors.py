import marshmallow as ma
import pytest
from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import Blueprint

from app.core.errors import ConflictError, NotFoundError
from app.extensions import api


def assert_error_shape(body, code):
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str)
    assert body["error"]["message"]
    assert isinstance(body["error"]["details"], dict)


@pytest.fixture
def app(app):
    """Extend the base app with throwaway routes that raise errors."""

    @app.get("/api/v1/_test/not-found")
    def raise_not_found():
        raise NotFoundError("Pedido no encontrado.", details={"order_id": 42})

    @app.get("/api/v1/_test/conflict")
    def raise_conflict():
        raise ConflictError()

    @app.get("/api/v1/_test/boom")
    def raise_unexpected():
        raise RuntimeError("secret connection string postgres://user:pw@host")

    @app.get("/api/v1/_test/protected")
    @jwt_required()
    def protected():
        return {"ok": True}

    class PayloadSchema(ma.Schema):
        name = ma.fields.String(required=True)

    blp = Blueprint("errors_test", __name__)

    @blp.route("")
    class Validated(MethodView):
        @blp.arguments(PayloadSchema)
        def post(self, data):
            return data

    api.register_blueprint(blp, url_prefix="/api/v1/_test/validated")
    return app


def test_unknown_route_returns_404_json(client):
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.is_json
    assert_error_shape(response.get_json(), "not_found")


def test_method_not_allowed_returns_405_json(client):
    response = client.delete("/api/v1/health")

    assert response.status_code == 405
    body = response.get_json()
    assert_error_shape(body, "method_not_allowed")
    assert "GET" in body["error"]["details"]["allowed_methods"]
    assert "GET" in response.headers["Allow"]


def test_app_error_uses_its_status_code_and_details(client):
    response = client.get("/api/v1/_test/not-found")

    assert response.status_code == 404
    body = response.get_json()
    assert_error_shape(body, "not_found")
    assert body["error"]["message"] == "Pedido no encontrado."
    assert body["error"]["details"] == {"order_id": 42}


def test_app_error_default_message(client):
    response = client.get("/api/v1/_test/conflict")

    assert response.status_code == 409
    assert_error_shape(response.get_json(), "conflict")


def test_unhandled_exception_returns_500_without_leaking(client):
    response = client.get("/api/v1/_test/boom")

    assert response.status_code == 500
    body = response.get_json()
    assert_error_shape(body, "internal_server_error")
    assert body["error"]["details"] == {}
    raw = response.get_data(as_text=True)
    assert "secret" not in raw
    assert "RuntimeError" not in raw


def test_smorest_validation_error_returns_422_shape(client):
    response = client.post("/api/v1/_test/validated", json={})

    assert response.status_code == 422
    body = response.get_json()
    assert_error_shape(body, "validation_error")
    assert body["error"]["details"]["errors"]["json"]["name"]


def test_missing_jwt_returns_401_shape(client):
    response = client.get("/api/v1/_test/protected")

    assert response.status_code == 401
    assert_error_shape(response.get_json(), "authorization_required")


def test_invalid_jwt_returns_401_shape(client):
    response = client.get(
        "/api/v1/_test/protected", headers={"Authorization": "Bearer not-a-token"}
    )

    assert response.status_code == 401
    assert_error_shape(response.get_json(), "invalid_token")
