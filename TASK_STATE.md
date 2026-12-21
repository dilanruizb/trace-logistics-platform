# TRACE - Estado actual

## Etapa
Etapa 5 (pedidos y picking) cerrada; Etapa 6 (despachos y transporte) en curso en otro hilo.

## Completado
- Entorno, seguridad (auth/RBAC/multicliente), catálogo (clientes, categorías, productos, lotes y series).
- Depósitos, ubicaciones, recepciones, discrepancias e inventario.
- Movimientos de inventario: ingresos (recepciones, ajustes +), egresos, reubicaciones, cambios de estado,
  transferencias entre depósitos, ajustes (permiso `inventory.adjust`), reversiones compensatorias, trazabilidad.
- Reservas (FEFO, sin duplicados bajo concurrencia) e integración con pedidos, aprobaciones y picking.

## En desarrollo
- Despachos y transporte (Etapa 6, otro hilo).

## Pendiente
- Ver `.claude/context/project-state.md`.

## Reglas
- Respetar arquitectura existente.
- No modificar módulos ajenos a la tarea.
- No duplicar funcionalidades.
- Ejecutar pruebas antes de finalizar.

## Último commit
8005b52 (feature/orders) — docs: contrato y estado de la Etapa 5
