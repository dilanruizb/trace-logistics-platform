"""TRACE backend application factory."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, request

__version__ = "0.1.0"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application.

    ``config_name`` is one of ``development``, ``testing`` or ``production``;
    when omitted, ``APP_ENV`` is used.
    """
    from app.cli import register_cli
    from app.core import audit_context
    from app.core.config import get_config
    from app.core.errors import register_error_handlers, register_jwt_handlers
    from app.core.logging import configure_logging
    from app.extensions import api, cors, db, jwt, migrate, mongo

    app = Flask(__name__)
    app.config.from_object(get_config(config_name))
    configure_logging(app)
    if app.config["TRUSTED_PROXY_COUNT"] > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix

        count = app.config["TRUSTED_PROXY_COUNT"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=count, x_proto=count)  # type: ignore[method-assign]

    # Register models so metadata (and Alembic autogenerate) sees every table.
    from app import models  # noqa: F401

    db.init_app(app)
    migrate.init_app(app, db, directory=str(Path(app.root_path).parent / "migrations"))
    jwt.init_app(app)
    mongo.init_app(app)
    cors.init_app(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=True,
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    api.init_app(app)
    api.spec.components.security_scheme(
        "bearerAuth", {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
    )

    audit_context.init_app(app)
    register_error_handlers(app)
    register_jwt_handlers(jwt)
    _register_blueprints(api)
    register_cli(app)

    @app.after_request
    def _set_security_headers(response):
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        # API responses carry user data: never cached by browsers/proxies (OpenAPI docs excluded).
        if request.path.startswith("/api/v1/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    return app


def _register_blueprints(api) -> None:
    from app.core.health import blp as health_blp
    from app.modules.approvals.routes import approvals_blp, decisions_blp, policies_blp
    from app.modules.audit.routes import blp as audit_blp
    from app.modules.auth.routes import blp as auth_blp
    from app.modules.carriers.routes import blp as carriers_blp
    from app.modules.categories.routes import blp as categories_blp
    from app.modules.customers.routes import blp as customers_blp
    from app.modules.deliveries.routes import delivery_attempts_blp, shipment_deliveries_blp
    from app.modules.incidents.routes import incidents_blp, types_blp
    from app.modules.integrations.routes import blp as outbound_integrations_blp
    from app.modules.inventory.routes import blp as inventory_blp
    from app.modules.lots.routes import blp as lots_blp
    from app.modules.lots.routes import serials_blp
    from app.modules.notifications.routes import blp as notifications_blp
    from app.modules.notifications.routes import preferences_blp
    from app.modules.orders.routes import availability_blp, orders_blp, requests_blp
    from app.modules.picking.routes import differences_blp, order_picking_blp, picking_blp
    from app.modules.products.routes import blp as products_blp
    from app.modules.products.routes import identifiers_blp
    from app.modules.receipts.routes import discrepancies_blp, receipt_orders_blp, receipts_blp
    from app.modules.reports.routes import indicators_blp, portal_blp, reports_blp
    from app.modules.roles.routes import blp as roles_blp
    from app.modules.roles.routes import permissions_blp
    from app.modules.shipments.routes import (
        dispatches_blp,
        integrations_blp,
        order_shipments_blp,
        shipments_blp,
    )
    from app.modules.traceability.routes import blp as traceability_blp
    from app.modules.users.routes import blp as users_blp
    from app.modules.warehouses.routes import blp as warehouses_blp
    from app.modules.warehouses.routes import locations_blp

    api.register_blueprint(health_blp, url_prefix="/api/v1/health")
    api.register_blueprint(auth_blp, url_prefix="/api/v1/auth")
    api.register_blueprint(users_blp, url_prefix="/api/v1/users")
    api.register_blueprint(roles_blp, url_prefix="/api/v1/roles")
    api.register_blueprint(permissions_blp, url_prefix="/api/v1/permissions")
    api.register_blueprint(customers_blp, url_prefix="/api/v1/customers")
    api.register_blueprint(categories_blp, url_prefix="/api/v1/categories")
    api.register_blueprint(products_blp, url_prefix="/api/v1/products")
    api.register_blueprint(identifiers_blp, url_prefix="/api/v1/identifiers")
    api.register_blueprint(lots_blp, url_prefix="/api/v1/lots")
    api.register_blueprint(serials_blp, url_prefix="/api/v1/serials")
    api.register_blueprint(warehouses_blp, url_prefix="/api/v1/warehouses")
    api.register_blueprint(locations_blp, url_prefix="/api/v1/locations")
    api.register_blueprint(receipt_orders_blp, url_prefix="/api/v1/receipt-orders")
    api.register_blueprint(receipts_blp, url_prefix="/api/v1/receipts")
    api.register_blueprint(discrepancies_blp, url_prefix="/api/v1/discrepancies")
    api.register_blueprint(inventory_blp, url_prefix="/api/v1/inventory")
    api.register_blueprint(requests_blp, url_prefix="/api/v1/requests")
    api.register_blueprint(decisions_blp, url_prefix="/api/v1/requests")
    api.register_blueprint(approvals_blp, url_prefix="/api/v1/approvals")
    api.register_blueprint(policies_blp, url_prefix="/api/v1/approval-policies")
    api.register_blueprint(availability_blp, url_prefix="/api/v1/availability")
    api.register_blueprint(orders_blp, url_prefix="/api/v1/orders")
    api.register_blueprint(order_picking_blp, url_prefix="/api/v1/orders")
    api.register_blueprint(picking_blp, url_prefix="/api/v1/picking-orders")
    api.register_blueprint(differences_blp, url_prefix="/api/v1/picking-differences")
    api.register_blueprint(carriers_blp, url_prefix="/api/v1/carriers")
    api.register_blueprint(order_shipments_blp, url_prefix="/api/v1/orders")
    api.register_blueprint(shipments_blp, url_prefix="/api/v1/shipments")
    api.register_blueprint(shipment_deliveries_blp, url_prefix="/api/v1/shipments")
    api.register_blueprint(delivery_attempts_blp, url_prefix="/api/v1/delivery-attempts")
    api.register_blueprint(dispatches_blp, url_prefix="/api/v1/dispatches")
    api.register_blueprint(integrations_blp, url_prefix="/api/v1/integrations")
    api.register_blueprint(types_blp, url_prefix="/api/v1/incident-types")
    api.register_blueprint(incidents_blp, url_prefix="/api/v1/incidents")
    api.register_blueprint(audit_blp, url_prefix="/api/v1/audit")
    api.register_blueprint(reports_blp, url_prefix="/api/v1/reports")
    api.register_blueprint(indicators_blp, url_prefix="/api/v1/indicators")
    api.register_blueprint(portal_blp, url_prefix="/api/v1/portal")
    api.register_blueprint(traceability_blp, url_prefix="/api/v1/traceability")
    api.register_blueprint(notifications_blp, url_prefix="/api/v1/notifications")
    api.register_blueprint(preferences_blp, url_prefix="/api/v1/notification-preferences")
    api.register_blueprint(outbound_integrations_blp, url_prefix="/api/v1/integrations")
