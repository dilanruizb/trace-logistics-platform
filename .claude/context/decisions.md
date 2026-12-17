# Decisiones del proyecto

- Usuarios: `customer_id` NULL = interno, no NULL = externo (inmutable). Rol con `customer_id` NULL = global.
- Fuera de alcance → 404; `customer_id` ajeno → 403. Auditoría en MongoDB.
- Sin productos generales: todo producto tiene cliente; SKU único por cliente. TRACE no genera EAN/UPC (solo INTERNAL y QR).
- Transferencia de propietario de producto con operaciones → 409 `product_has_operations`.
- Usuarios de cliente: solo lectura + CRUD/cancelación de sus órdenes; resto 403 `internal_user_required`.
- Mercadería dañada completa la orden y entra BLOCKED. Lote bloqueado/cuarentena → rechazo; liberar exige
  `lots.release` (interno) + motivo + auditoría.
- Ubicaciones `inbound_blocked` / `outbound_blocked` (outbound excluye reservas y salidas).
- `Idempotency-Key` obligatorio en recepciones.
- Reversiones: no se revierten REVERSAL, transferencias ni recepciones (se corrigen con ajustes).
