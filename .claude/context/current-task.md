# Tarea actual: movimientos de inventario (verificación)

Alcance: entradas, salidas, transferencias entre depósitos, ajustes autorizados, trazabilidad, aislamiento multicliente.

Resultado: ya implementado en la Etapa 4 (`backend/app/modules/inventory/`, contrato
`docs/etapa4-inventario-contrato.md` §Movimientos/§Transferencias). No se duplicó código.

| Alcance | Implementación existente |
|---|---|
| Entradas | `RECEIPT` (recepciones), `POST /inventory/adjustments` con delta + |
| Salidas | `POST /inventory/issues`, consumo de reservas |
| Transferencias | `/inventory/transfers` (despacho, recepción, cancelación; estado en tránsito) |
| Ajustes autorizados | `POST /inventory/adjustments` con permiso `inventory.adjust` y motivo obligatorio |
| Trazabilidad | `GET /inventory/movements` (filtros, referencia, usuario), reversión compensatoria |
| Aislamiento | filtro por `customer_id`, pruebas `test_inventory_isolation.py` |

Abierto: decidir si los ajustes deben pasar además por el flujo de aprobaciones (Etapa 5).
