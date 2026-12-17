"""Incident endpoints: ``/incident-types`` and ``/incidents``. No business logic: see services."""

from __future__ import annotations

import marshmallow as ma
from flask import send_file
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.incidents import services
from app.modules.incidents.schemas import (
    IncidentAssigneeListSchema,
    IncidentAssigneeQuerySchema,
    IncidentAssignSchema,
    IncidentCloseSchema,
    IncidentCommentCreateSchema,
    IncidentCommentListSchema,
    IncidentCommentSchema,
    IncidentCreateSchema,
    IncidentDetailSchema,
    IncidentEvidenceFileSchema,
    IncidentEvidenceFormSchema,
    IncidentEvidenceSchema,
    IncidentEvidenceVoidSchema,
    IncidentListQuerySchema,
    IncidentPageSchema,
    IncidentPrioritySchema,
    IncidentReopenSchema,
    IncidentResolveSchema,
    IncidentSummaryQuerySchema,
    IncidentSummarySchema,
    IncidentTimelineSchema,
    IncidentTransitionSchema,
    IncidentTypeCreateSchema,
    IncidentTypeListQuerySchema,
    IncidentTypeListSchema,
    IncidentTypeSchema,
    IncidentTypeUpdateSchema,
)

READ, CREATE, MANAGE = services.READ, services.CREATE, services.MANAGE
CONFIGURE, REOPEN = services.CONFIGURE, services.REOPEN

types_blp = Blueprint(
    "incident_types", __name__, description="Tipos de incidencia (configurables)."
)
incidents_blp = Blueprint(
    "incidents", __name__, description="Incidencias: alta, seguimiento, resolución y cierre."
)


# --------------------------------------------------------------------------- types
@types_blp.route("")
class IncidentTypes(MethodView):
    @require_permission(READ)
    @types_blp.arguments(IncidentTypeListQuerySchema, location="query", unknown=ma.RAISE)
    @types_blp.response(200, IncidentTypeListSchema)
    def get(self, args):
        """Listar tipos de incidencia"""
        return services.list_types(current_auth(), args)

    @require_permission(CONFIGURE, internal_only=True)
    @types_blp.arguments(IncidentTypeCreateSchema)
    @types_blp.response(201, IncidentTypeSchema)
    def post(self, data):
        """Crear un tipo de incidencia (409 incident_type_code_already_exists)"""
        return services.create_type(current_auth(), data)


@types_blp.route("/<uuid:type_id>")
class IncidentTypeById(MethodView):
    @require_permission(CONFIGURE, internal_only=True)
    @types_blp.arguments(IncidentTypeUpdateSchema)
    @types_blp.response(200, IncidentTypeSchema)
    def patch(self, data, type_id):
        """Modificar un tipo (el código y is_system no cambian)"""
        return services.update_type(current_auth(), type_id, data)


@types_blp.route("/<uuid:type_id>/disable")
class IncidentTypeDisable(MethodView):
    @require_permission(CONFIGURE, internal_only=True)
    @types_blp.response(200, IncidentTypeSchema)
    def post(self, type_id):
        """Desactivar un tipo (409 incident_type_in_use si es de sistema con abiertas)"""
        return services.set_type_active(current_auth(), type_id, False)


@types_blp.route("/<uuid:type_id>/enable")
class IncidentTypeEnable(MethodView):
    @require_permission(CONFIGURE, internal_only=True)
    @types_blp.response(200, IncidentTypeSchema)
    def post(self, type_id):
        """Reactivar un tipo"""
        return services.set_type_active(current_auth(), type_id, True)


# --------------------------------------------------------------------------- incidents
@incidents_blp.route("")
class Incidents(MethodView):
    @require_permission(READ)
    @incidents_blp.arguments(IncidentListQuerySchema, location="query", unknown=ma.RAISE)
    @incidents_blp.response(200, IncidentPageSchema)
    def get(self, args):
        """Listar incidencias (clientes: solo las suyas)"""
        return services.list_incidents(current_auth(), args)

    @require_permission(CREATE)
    @incidents_blp.arguments(IncidentCreateSchema)
    @incidents_blp.response(201, IncidentDetailSchema)
    def post(self, data):
        """Reportar una incidencia (clientes: sobre lo propio)"""
        return services.create_incident(current_auth(), data)


@incidents_blp.route("/summary")
class IncidentSummary(MethodView):
    @require_permission(READ)
    @incidents_blp.arguments(IncidentSummaryQuerySchema, location="query", unknown=ma.RAISE)
    @incidents_blp.response(200, IncidentSummarySchema)
    def get(self, args):
        """Conteos por estado y prioridad dentro del alcance del usuario"""
        return services.summary(current_auth(), args)


@incidents_blp.route("/assignees")
class IncidentAssignees(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @incidents_blp.arguments(IncidentAssigneeQuerySchema, location="query", unknown=ma.RAISE)
    @incidents_blp.response(200, IncidentAssigneeListSchema)
    def get(self, args):
        """Responsables posibles: usuarios internos activos con incidents.manage"""
        return services.list_assignees(current_auth(), args)


@incidents_blp.route("/<uuid:incident_id>")
class IncidentById(MethodView):
    @require_permission(READ)
    @incidents_blp.response(200, IncidentDetailSchema)
    def get(self, incident_id):
        """Detalle de una incidencia (404 fuera del alcance)"""
        return services.get_incident(current_auth(), incident_id)


@incidents_blp.route("/<uuid:incident_id>/timeline")
class IncidentTimeline(MethodView):
    @require_permission(READ)
    @incidents_blp.response(200, IncidentTimelineSchema)
    def get(self, incident_id):
        """Historial cronológico (clientes: sin eventos internos)"""
        return services.timeline(current_auth(), incident_id)


@incidents_blp.route("/<uuid:incident_id>/assign")
class IncidentAssign(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @incidents_blp.arguments(IncidentAssignSchema)
    @incidents_blp.response(200, IncidentDetailSchema)
    def post(self, data, incident_id):
        """Asignar o reasignar el responsable (interno activo con incidents.manage)"""
        return services.assign(current_auth(), incident_id, data)


@incidents_blp.route("/<uuid:incident_id>/transition")
class IncidentTransition(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @incidents_blp.arguments(IncidentTransitionSchema)
    @incidents_blp.response(200, IncidentDetailSchema)
    def post(self, data, incident_id):
        """Cambiar de estado: IN_ANALYSIS o IN_RESOLUTION (409 invalid_incident_transition)"""
        return services.transition(current_auth(), incident_id, data)


@incidents_blp.route("/<uuid:incident_id>/priority")
class IncidentPriority(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @incidents_blp.arguments(IncidentPrioritySchema)
    @incidents_blp.response(200, IncidentDetailSchema)
    def post(self, data, incident_id):
        """Cambiar la prioridad (con motivo)"""
        return services.change_priority(current_auth(), incident_id, data)


@incidents_blp.route("/<uuid:incident_id>/resolve")
class IncidentResolve(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @incidents_blp.arguments(IncidentResolveSchema)
    @incidents_blp.response(200, IncidentDetailSchema)
    def post(self, data, incident_id):
        """Resolver (IN_RESOLUTION -> RESOLVED). No modifica operaciones confirmadas"""
        return services.resolve(current_auth(), incident_id, data)


@incidents_blp.route("/<uuid:incident_id>/close")
class IncidentClose(MethodView):
    @require_permission(internal_only=True)
    @incidents_blp.arguments(IncidentCloseSchema)
    @incidents_blp.response(200, IncidentDetailSchema)
    @incidents_blp.doc(
        description=(
            "Permisos: `incidents.manage`; si el tipo requiere aprobación de cierre, "
            "`incidents.approve_closure` y un usuario distinto de quien resolvió."
        )
    )
    def post(self, data, incident_id):
        """Cerrar (RESOLVED -> CLOSED)"""
        return services.close(current_auth(), incident_id, data)


@incidents_blp.route("/<uuid:incident_id>/reopen")
class IncidentReopen(MethodView):
    @require_permission(REOPEN, internal_only=True)
    @incidents_blp.arguments(IncidentReopenSchema)
    @incidents_blp.response(200, IncidentDetailSchema)
    def post(self, data, incident_id):
        """Reabrir una incidencia resuelta o cerrada (con motivo)"""
        return services.reopen(current_auth(), incident_id, data)


# --------------------------------------------------------------------------- comments
@incidents_blp.route("/<uuid:incident_id>/comments")
class IncidentComments(MethodView):
    @require_permission(READ)
    @incidents_blp.response(200, IncidentCommentListSchema)
    def get(self, incident_id):
        """Comentarios (clientes: solo los públicos)"""
        return services.list_comments(current_auth(), incident_id)

    @require_permission(CREATE)
    @incidents_blp.arguments(IncidentCommentCreateSchema)
    @incidents_blp.response(201, IncidentCommentSchema)
    def post(self, data, incident_id):
        """Agregar un comentario (clientes: siempre público)"""
        return services.add_comment(current_auth(), incident_id, data)


# --------------------------------------------------------------------------- evidences
@incidents_blp.route("/<uuid:incident_id>/evidences")
class IncidentEvidences(MethodView):
    @require_permission(CREATE)
    @incidents_blp.arguments(IncidentEvidenceFormSchema, location="form")
    @incidents_blp.arguments(IncidentEvidenceFileSchema, location="files")
    @incidents_blp.response(201, IncidentEvidenceSchema)
    def post(self, form, files, incident_id):
        """Adjuntar una evidencia (JPEG, PNG o WEBP; PDF solo como DOCUMENT; 10 MB)"""
        return services.add_evidence(current_auth(), incident_id, form, files.get("file"))


@incidents_blp.route("/<uuid:incident_id>/evidences/<uuid:evidence_id>/download")
class IncidentEvidenceDownload(MethodView):
    @require_permission(READ)
    @incidents_blp.doc(
        responses={
            "200": {
                "description": "Archivo (Content-Disposition: attachment)",
                "content": {"application/octet-stream": {}},
            }
        }
    )
    def get(self, incident_id, evidence_id):
        """Descargar una evidencia (anuladas: solo internos con incidents.manage)"""
        evidence = services.evidence_file(current_auth(), incident_id, evidence_id)
        response = send_file(
            evidence.path,
            mimetype=evidence.content_type,
            as_attachment=True,
            download_name=evidence.file_name,
            conditional=False,
            etag=False,
            max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


@incidents_blp.route("/<uuid:incident_id>/evidences/<uuid:evidence_id>/void")
class IncidentEvidenceVoid(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @incidents_blp.arguments(IncidentEvidenceVoidSchema)
    @incidents_blp.response(200, IncidentEvidenceSchema)
    def post(self, data, incident_id, evidence_id):
        """Anular una evidencia (el archivo y su hash permanecen)"""
        return services.void_evidence(current_auth(), incident_id, evidence_id, data)
