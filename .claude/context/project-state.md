# TRACE — Estado del proyecto

## Etapas
1. Entorno: COMPLETADA (main, 387c111).
2. Seguridad: COMPLETADA (feature/authentication, a6f519b). No integrada a develop.
3. Catálogo: COMPLETADA (feature/customer-management, aa82120). Contrato `docs/etapa3-catalogo-contrato.md`.
4. Depósitos e inventario: COMPLETADA (feature/inventory, d81a980). Contrato `docs/etapa4-inventario-contrato.md`.
5. Pedidos y picking: COMPLETADA (feature/orders, 8005b52). Contrato `docs/etapa5-pedidos-contrato.md`.
6. Despachos y transporte: en curso (otro hilo).
7. Entregas y evidencias: pendiente.
8. Incidencias: pendiente.
9. Auditoría y trazabilidad: pendiente (auditoría de eventos ya existe en Mongo, `app/core/events.py`).
10. Portal y reportes: pendiente.
11. Integración, calidad y despliegue: pendiente.

Cada rama se apila sobre la anterior (2→3→4→5). `develop` sigue en 387c111: falta integrar.

## Pendientes reales
- Integrar las ramas de etapas en `develop`.
- CI de GitHub Actions no corrió en los pushes anteriores.
- Recepción solo de no esperados deja la orden PARTIALLY_RECEIVED (abierto).

## Última actualización
2026-12-17: reorganización de contexto (`.claude/`), verificación de movimientos de inventario.

## Próxima tarea
Etapa 6: despachos y transporte.
