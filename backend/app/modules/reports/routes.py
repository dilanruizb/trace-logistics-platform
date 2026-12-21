"""Reports, indicators and portal endpoints. No business logic here: see services / portal."""

from __future__ import annotations

import marshmallow as ma
from flask import Response, send_file
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.reports import indicators, portal, services
from app.modules.reports.filters import EXPORT, READ
from app.modules.reports.schemas import (
    IndicatorQuerySchema,
    IndicatorSchema,
    PortalDocumentPageSchema,
    PortalDocumentsQuerySchema,
    PortalOverviewQuerySchema,
    PortalOverviewSchema,
    ReportCatalogItemSchema,
    ReportExportQuerySchema,
    ReportQuerySchema,
    ReportResultSchema,
)

reports_blp = Blueprint(
    "reports", __name__, description="Reportes operativos (consulta paginada y exportación)."
)
indicators_blp = Blueprint(
    "indicators", __name__, description="Indicadores operativos con fórmula y base de cálculo."
)
portal_blp = Blueprint(
    "portal", __name__, description="Portal de clientes: resumen y documentos descargables."
)

_FILE_RESPONSES = {
    "200": {
        "description": "Archivo (Content-Disposition: attachment)",
        "content": {"application/octet-stream": {}},
    }
}


@reports_blp.route("")
class ReportCatalog(MethodView):
    @require_permission(READ)
    @reports_blp.response(200, ReportCatalogItemSchema(many=True))
    def get(self):
        """Catálogo de reportes disponibles para el usuario"""
        return services.list_reports(current_auth())


@reports_blp.route("/<string:code>")
class ReportData(MethodView):
    @require_permission(READ)
    @reports_blp.arguments(ReportQuerySchema, location="query", unknown=ma.RAISE)
    @reports_blp.response(200, ReportResultSchema)
    @reports_blp.alt_response(403, description="internal_user_required | customer_scope_violation")
    @reports_blp.alt_response(404, description="not_found")
    @reports_blp.alt_response(422, description="invalid_date_range")
    def get(self, args, code):
        """Ejecutar un reporte (filas paginadas, resumen y filtros aplicados)"""
        return services.run_report(current_auth(), code, args)


@reports_blp.route("/<string:code>/export")
class ReportExportView(MethodView):
    @require_permission(EXPORT)
    @reports_blp.arguments(ReportExportQuerySchema, location="query", unknown=ma.RAISE)
    @reports_blp.doc(responses=_FILE_RESPONSES)
    @reports_blp.alt_response(422, description="invalid_date_range | export_too_large")
    def get(self, args, code):
        """Exportar un reporte completo a CSV o XLSX (`format=csv|xlsx`)"""
        fmt = args.pop("format")
        exported = services.export_report(current_auth(), code, args, fmt)
        response = Response(exported.content, mimetype=exported.content_type)
        response.headers["Content-Disposition"] = f'attachment; filename="{exported.file_name}"'
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


@indicators_blp.route("")
class IndicatorList(MethodView):
    @require_permission(READ)
    @indicators_blp.arguments(IndicatorQuerySchema, location="query", unknown=ma.RAISE)
    @indicators_blp.response(200, IndicatorSchema(many=True))
    def get(self, args):
        """Indicadores operativos (sin muestra: `value` nulo y `available` falso)"""
        return indicators.list_indicators(current_auth(), args)


@portal_blp.route("/overview")
class PortalOverview(MethodView):
    @require_permission(READ)
    @portal_blp.arguments(PortalOverviewQuerySchema, location="query", unknown=ma.RAISE)
    @portal_blp.response(200, PortalOverviewSchema)
    def get(self, args):
        """Resumen del cliente (internos: `customer_id` obligatorio)"""
        return portal.overview(current_auth(), args)


@portal_blp.route("/documents")
class PortalDocuments(MethodView):
    @require_permission(READ)
    @portal_blp.arguments(PortalDocumentsQuerySchema, location="query", unknown=ma.RAISE)
    @portal_blp.response(200, PortalDocumentPageSchema)
    def get(self, args):
        """Documentos descargables del cliente (evidencias vigentes y adjuntos)"""
        return portal.list_documents(current_auth(), args)


@portal_blp.route("/documents/<string:kind>/<uuid:document_id>/download")
class PortalDocumentDownload(MethodView):
    @require_permission(READ)
    @portal_blp.doc(responses=_FILE_RESPONSES)
    @portal_blp.alt_response(404, description="not_found (inexistente o fuera de alcance)")
    def get(self, kind, document_id):
        """Descargar un documento dentro del alcance del usuario"""
        document = portal.document_file(current_auth(), kind, document_id)
        response = send_file(
            document.path,
            mimetype=document.content_type,
            as_attachment=True,
            download_name=document.file_name,
            conditional=False,
            etag=False,
            max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response
