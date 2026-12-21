"""Reproductions of defects found in Etapa 11. Fixed; kept as regression tests."""

from __future__ import annotations

import uuid
import warnings

import pytest

from app.extensions import db
from app.modules.integrations import services as integration_services
from app.modules.notifications.emit import emit
from app.modules.notifications.models import NotificationOutbox


@pytest.mark.usefixtures("demo_data")
def test_d1_enqueue_webhooks_does_not_use_deprecated_sqlalchemy_api(app, demo_data):
    with app.app_context():
        emit("incident.opened", demo_data["andina"], "incident", uuid.uuid4(), {"number": "X"})
        db.session.flush()
        outbox_row = db.session.query(NotificationOutbox).one()
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            integration_services.enqueue_webhooks(outbox_row)
        db.session.rollback()
        db.session.remove()
