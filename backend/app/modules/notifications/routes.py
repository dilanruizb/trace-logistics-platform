"""Notification endpoints (own notifications and preferences). No business logic: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.notifications import services
from app.modules.notifications.schemas import (
    NotificationListQuerySchema,
    NotificationPageSchema,
    NotificationSchema,
    PreferencesSchema,
    PreferencesUpdateSchema,
    ReadAllResultSchema,
    UnreadCountSchema,
)

READ = services.READ

blp = Blueprint("notifications", __name__, description="Notificaciones propias.")
preferences_blp = Blueprint(
    "notification_preferences", __name__, description="Preferencias de notificación propias."
)


@blp.route("")
class Notifications(MethodView):
    @require_permission(READ)
    @blp.arguments(NotificationListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, NotificationPageSchema)
    def get(self, args):
        """Listar mis notificaciones (paginadas; unread_only)"""
        return services.list_notifications(current_auth(), args)


@blp.route("/unread-count")
class UnreadCount(MethodView):
    @require_permission(READ)
    @blp.response(200, UnreadCountSchema)
    def get(self):
        """Cantidad de notificaciones propias sin leer"""
        return services.unread_count(current_auth())


@blp.route("/read-all")
class ReadAll(MethodView):
    @require_permission(READ)
    @blp.response(200, ReadAllResultSchema)
    def post(self):
        """Marcar todas mis notificaciones como leídas"""
        return services.mark_all_read(current_auth())


@blp.route("/<uuid:notification_id>/read")
class MarkRead(MethodView):
    @require_permission(READ)
    @blp.response(200, NotificationSchema)
    def post(self, notification_id):
        """Marcar una notificación propia como leída (idempotente; 404 si no es mía)"""
        return services.mark_read(current_auth(), notification_id)


@preferences_blp.route("")
class Preferences(MethodView):
    @require_permission(READ)
    @preferences_blp.response(200, PreferencesSchema)
    def get(self):
        """Mis preferencias por evento y canal (con valores por defecto)"""
        return services.preferences_view(current_auth())

    @require_permission(READ)
    @preferences_blp.arguments(PreferencesUpdateSchema)
    @preferences_blp.response(200, PreferencesSchema)
    def put(self, data):
        """Actualizar mis preferencias (upsert de las combinaciones enviadas)"""
        return services.update_preferences(current_auth(), data)
