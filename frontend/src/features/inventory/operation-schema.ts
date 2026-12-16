import { z } from "zod"

import {
  formatQuantity,
  normalizeQuantity,
  quantityError,
  requiresIntegerQuantity,
} from "@/lib/quantity"
import type {
  AdjustableStatus,
  InventoryBalance,
  InventoryMovement,
  StockStatus,
} from "@/types/inventory"
import type { InventoryOperation } from "@/features/inventory/use-inventory"

export type OperationKind = InventoryOperation["kind"]

/** Pares válidos de cambio de estado (contrato de la Etapa 4). */
export const STATUS_TRANSITIONS: Record<StockStatus, readonly StockStatus[]> = {
  AVAILABLE: ["BLOCKED", "INSPECTION"],
  BLOCKED: ["AVAILABLE"],
  INSPECTION: ["AVAILABLE", "BLOCKED"],
  IN_TRANSIT: [],
}

/** Nombre de la operación según el par de estados. */
export function statusChangeLabel(from: StockStatus, to: StockStatus): string {
  if (from === "AVAILABLE" && to === "BLOCKED") return "Bloqueo"
  if (from === "BLOCKED" && to === "AVAILABLE") return "Desbloqueo"
  if (from === "AVAILABLE" && to === "INSPECTION") return "Envío a inspección"
  if (from === "INSPECTION" && to === "AVAILABLE") return "Liberación de inspección"
  return "Bloqueo desde inspección"
}

/** Cantidad que se puede mover de un saldo: en AVAILABLE se respeta lo reservado. */
export function movableQuantity(balance: InventoryBalance): string {
  return balance.stock_status === "AVAILABLE" ? balance.available_quantity : balance.quantity
}

/** La cantidad del saldo debe ser entera (unidad discreta o producto con serie). */
export function balanceRequiresInteger(balance: InventoryBalance): boolean {
  return requiresIntegerQuantity(balance.unit_of_measure, balance.serial_id ? "SERIAL" : null)
}

/**
 * Formulario de operación sobre un saldo: cambio de ubicación, cambio de estado, egreso o ajuste
 * (con signo). Es una ayuda al usuario: el backend valida stock, reservas y ubicación.
 */
export function operationSchema(kind: OperationKind, balance: InventoryBalance) {
  const integer = balanceRequiresInteger(balance)
  const max = movableQuantity(balance)
  return z
    .object({
      quantity: z.string().transform(normalizeQuantity),
      to_location_id: z.string(),
      to_status: z.string(),
      reason: z.string().trim().max(500, "Máximo 500 caracteres."),
    })
    .superRefine((values, ctx) => {
      const issue = (path: string, message: string) =>
        ctx.addIssue({ code: "custom", path: [path], message })

      if (kind === "adjustment") {
        const problem = quantityError(values.quantity, { integer, signed: true })
        if (problem) issue("quantity", problem)
        else if (Number(values.quantity) < 0 && -Number(values.quantity) > Number(max)) {
          issue(
            "quantity",
            `No se puede descontar más de lo disponible en el saldo (${formatQuantity(max)}).`
          )
        } else if (balance.serial_id && Math.abs(Number(values.quantity)) !== 1) {
          issue("quantity", "Un producto con serie se ajusta de a 1 unidad.")
        }
        if (values.reason.length < 5) {
          issue("reason", "El motivo debe tener al menos 5 caracteres.")
        }
        return
      }

      const problem = quantityError(values.quantity, { integer, max })
      if (problem) issue("quantity", problem)
      else if (balance.serial_id && Number(values.quantity) !== 1) {
        issue("quantity", "Un producto con serie se mueve de a 1 unidad.")
      }

      if (kind === "relocation") {
        if (values.to_location_id === "") issue("to_location_id", "Elegí la ubicación destino.")
        else if (values.to_location_id === balance.location_id) {
          issue("to_location_id", "La ubicación destino debe ser distinta de la actual.")
        }
      }
      if (kind === "status") {
        if (!STATUS_TRANSITIONS[balance.stock_status].includes(values.to_status as StockStatus)) {
          issue("to_status", "Elegí un estado destino válido.")
        }
      }
      if ((kind === "status" || kind === "issue") && values.reason === "") {
        issue("reason", "Ingresá el motivo.")
      }
    })
}

export type OperationFormInput = z.input<ReturnType<typeof operationSchema>>
export type OperationFormValues = z.output<ReturnType<typeof operationSchema>>

/** Esquema de ajustes (alias para las pruebas y los formularios de ajuste). */
export function adjustmentSchema(balance: InventoryBalance) {
  return operationSchema("adjustment", balance)
}

/** Cuerpo de la operación a partir del saldo y del formulario. */
export function toOperation(
  kind: OperationKind,
  balance: InventoryBalance,
  values: OperationFormValues,
  includeCustomer: boolean
): InventoryOperation {
  const key = {
    ...(includeCustomer ? { customer_id: balance.customer_id } : {}),
    product_id: balance.product_id,
    lot_id: balance.lot_id,
    serial_id: balance.serial_id,
    location_id: balance.location_id,
  }
  const reason = values.reason === "" ? null : values.reason
  switch (kind) {
    case "relocation":
      return {
        kind,
        body: {
          ...key,
          to_location_id: values.to_location_id,
          quantity: values.quantity,
          stock_status: balance.stock_status,
          reason,
        },
      }
    case "status":
      return {
        kind,
        body: {
          ...key,
          quantity: values.quantity,
          from_status: balance.stock_status,
          to_status: values.to_status as StockStatus,
          reason: values.reason,
        },
      }
    case "issue":
      return {
        kind,
        body: {
          ...key,
          quantity: values.quantity,
          stock_status: balance.stock_status,
          reason: values.reason,
        },
      }
    case "adjustment":
      return {
        kind,
        body: {
          ...key,
          stock_status: balance.stock_status as AdjustableStatus,
          quantity_delta: values.quantity.startsWith("+")
            ? values.quantity.slice(1)
            : values.quantity,
          reason: values.reason,
        },
      }
  }
}

/**
 * Un movimiento se puede revertir si no es una reversión, una recepción ni parte de una
 * transferencia, y todavía no fue revertido. El backend vuelve a verificarlo.
 */
export function isReversible(
  movement: Pick<InventoryMovement, "movement_type" | "reversed_by_movement_id">
): boolean {
  return (
    !["REVERSAL", "RECEIPT", "TRANSFER_OUT", "TRANSFER_IN"].includes(movement.movement_type) &&
    movement.reversed_by_movement_id === null
  )
}

export const OPERATION_FIELDS = ["quantity", "to_location_id", "to_status", "reason"] as const

export const OPERATION_CODE_FIELDS = {
  insufficient_stock: "quantity",
  stock_held_by_discrepancy: "quantity",
  warehouse_inactive: "to_location_id",
  location_inactive: "to_location_id",
  location_inbound_blocked: "to_location_id",
  location_outbound_blocked: "quantity",
  location_not_storable: "to_location_id",
  location_customer_mismatch: "to_location_id",
  location_capacity_exceeded: "to_location_id",
  invalid_status_transition: "to_status",
} as const

/** Alias de campos del backend hacia el formulario (`quantity_delta` ⇒ `quantity`). */
export const OPERATION_FIELD_ALIASES = {
  quantity_delta: "quantity",
} as const
