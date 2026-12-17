import { z } from "zod"

import { normalizeQuantity, quantityError, requiresIntegerQuantity } from "@/lib/quantity"
import { optionalDate, optionalEmail, optionalText } from "@/lib/zod-helpers"
import { TRACKING_TYPES, UNITS_OF_MEASURE } from "@/types/products"
import {
  PRIORITIES,
  REQUEST_TYPES,
  type DestinationInput,
  type OperationRequest,
  type RequestCreate,
  type RequestType,
} from "@/types/requests"

/** Máximo de líneas por solicitud (contrato: 1..200). */
export const MAX_REQUEST_LINES = 200

const lineSchema = z.object({
  product_id: z.string(),
  /** Datos del producto elegido (solo para mostrar y validar; no se envían). */
  product_label: z.string(),
  unit_of_measure: z.union([z.enum(UNITS_OF_MEASURE), z.literal("")]),
  tracking_type: z.union([z.enum(TRACKING_TYPES), z.literal("")]),
  lot_id: z.string(),
  quantity: z.string().transform(normalizeQuantity),
  notes: optionalText(500),
})

export const destinationSchema = z.object({
  recipient_name: optionalText(200),
  address: optionalText(300),
  city: optionalText(100),
  province: optionalText(100),
  postal_code: optionalText(20),
  country_code: z
    .string()
    .trim()
    .toUpperCase()
    .refine((value) => value === "" || /^[A-Z]{2}$/.test(value), "Código de 2 letras (p. ej. AR).")
    .transform((value) => (value === "" ? null : value)),
  phone: optionalText(50),
  email: optionalEmail(),
})

/** Se cargó algún dato del destino (el país por defecto no cuenta). */
export function destinationHasData(destination: Record<string, string | null>): boolean {
  return Object.entries(destination).some(
    ([key, value]) => key !== "country_code" && value !== null
  )
}

/** `requireCustomer`: el usuario interno debe elegir el cliente. */
export function requestSchema(requireCustomer: boolean) {
  return z
    .object({
      customer_id: z.string(),
      request_type: z.union([z.enum(REQUEST_TYPES), z.literal("")]),
      warehouse_id: z.string().min(1, "Elegí el depósito."),
      priority: z.enum(PRIORITIES),
      required_date: optionalDate(),
      supplier_name: optionalText(200),
      notes: optionalText(1000),
      destination: destinationSchema,
      lines: z
        .array(lineSchema)
        .min(1, "Agregá al menos un producto.")
        .max(MAX_REQUEST_LINES, `Hasta ${MAX_REQUEST_LINES} líneas por solicitud.`),
    })
    .superRefine((values, ctx) => {
      if (requireCustomer && values.customer_id === "") {
        ctx.addIssue({ code: "custom", path: ["customer_id"], message: "Elegí el cliente." })
      }
      if (values.request_type === "") {
        ctx.addIssue({
          code: "custom",
          path: ["request_type"],
          message: "Elegí el tipo de solicitud.",
        })
      }
      const destination = values.destination
      const hasDestination = destinationHasData(destination)
      if (values.request_type === "DISPATCH") {
        if (!destination.recipient_name) {
          ctx.addIssue({
            code: "custom",
            path: ["destination", "recipient_name"],
            message: "Ingresá el destinatario.",
          })
        }
        if (!destination.address) {
          ctx.addIssue({
            code: "custom",
            path: ["destination", "address"],
            message: "Ingresá la dirección de entrega.",
          })
        }
      }
      if (values.request_type === "PICKUP" && hasDestination && !destination.recipient_name) {
        ctx.addIssue({
          code: "custom",
          path: ["destination", "recipient_name"],
          message: "Ingresá quién retira (o dejá vacíos los datos de retiro).",
        })
      }
      if (values.request_type === "INBOUND" && !values.supplier_name) {
        ctx.addIssue({
          code: "custom",
          path: ["supplier_name"],
          message: "Ingresá el proveedor.",
        })
      }

      const seen = new Set<string>()
      values.lines.forEach((line, index) => {
        if (line.product_id === "") {
          ctx.addIssue({
            code: "custom",
            path: ["lines", index, "product_id"],
            message: "Elegí el producto.",
          })
        } else {
          const key = `${line.product_id}|${line.lot_id}`
          if (seen.has(key)) {
            ctx.addIssue({
              code: "custom",
              path: ["lines", index, "product_id"],
              message: line.lot_id
                ? "El producto con ese lote ya está en otra línea."
                : "El producto ya está en otra línea.",
            })
          }
          seen.add(key)
        }
        const problem = quantityError(line.quantity, {
          integer: requiresIntegerQuantity(
            line.unit_of_measure || null,
            line.tracking_type || null
          ),
        })
        if (problem) {
          ctx.addIssue({ code: "custom", path: ["lines", index, "quantity"], message: problem })
        }
      })
    })
}

export type RequestFormInput = z.input<ReturnType<typeof requestSchema>>
export type RequestFormValues = z.output<ReturnType<typeof requestSchema>>
export type RequestLineInput = RequestFormInput["lines"][number]

/** El tipo usa destino (DISPATCH obligatorio, PICKUP opcional). */
export function usesDestination(type: RequestType | ""): boolean {
  return type === "DISPATCH" || type === "PICKUP"
}

/** El tipo consulta disponibilidad (sale mercadería del depósito). */
export function isOutbound(type: RequestType | ""): boolean {
  return type === "DISPATCH" || type === "PICKUP"
}

export function emptyLine(): RequestLineInput {
  return {
    product_id: "",
    product_label: "",
    unit_of_measure: "",
    tracking_type: "",
    lot_id: "",
    quantity: "",
    notes: "",
  }
}

const EMPTY_DESTINATION: RequestFormInput["destination"] = {
  recipient_name: "",
  address: "",
  city: "",
  province: "",
  postal_code: "",
  country_code: "AR",
  phone: "",
  email: "",
}

export function emptyRequestForm(customerId: string): RequestFormInput {
  return {
    customer_id: customerId,
    request_type: "",
    warehouse_id: "",
    priority: "NORMAL",
    required_date: "",
    supplier_name: "",
    notes: "",
    destination: { ...EMPTY_DESTINATION },
    lines: [emptyLine()],
  }
}

/** Valores del formulario a partir de una solicitud existente (edición en `DRAFT`). */
export function requestToForm(request: OperationRequest): RequestFormInput {
  const destination = request.destination
  return {
    customer_id: request.customer_id,
    request_type: request.request_type,
    warehouse_id: request.warehouse_id,
    priority: request.priority,
    required_date: request.required_date ?? "",
    supplier_name: request.supplier_name ?? "",
    notes: request.notes ?? "",
    destination: destination
      ? {
          recipient_name: destination.recipient_name ?? "",
          address: destination.address ?? "",
          city: destination.city ?? "",
          province: destination.province ?? "",
          postal_code: destination.postal_code ?? "",
          country_code: destination.country_code ?? "AR",
          phone: destination.phone ?? "",
          email: destination.email ?? "",
        }
      : { ...EMPTY_DESTINATION },
    lines: request.lines.map((line) => ({
      product_id: line.product_id,
      product_label: `${line.product_sku} — ${line.product_name}`,
      unit_of_measure: line.unit_of_measure,
      tracking_type: line.tracking_type,
      lot_id: line.lot_id ?? "",
      quantity: line.quantity,
      notes: line.notes ?? "",
    })),
  }
}

/**
 * Cuerpo para la API: el destino solo viaja en DISPATCH/PICKUP (en PICKUP solo si se cargó) y el
 * proveedor solo en INBOUND; para los demás tipos se envían `null`.
 */
export function toRequestBody(values: RequestFormValues): Omit<RequestCreate, "customer_id"> {
  const type = values.request_type as RequestType
  const destination = values.destination
  const hasDestination = destinationHasData(destination)
  let destinationBody: DestinationInput | null = null
  if (type === "DISPATCH" || (type === "PICKUP" && hasDestination)) {
    destinationBody = {
      recipient_name: destination.recipient_name ?? "",
      address: destination.address,
      city: destination.city,
      province: destination.province,
      postal_code: destination.postal_code,
      country_code: destination.country_code ?? "AR",
      phone: destination.phone,
      email: destination.email,
    }
  }
  return {
    request_type: type,
    warehouse_id: values.warehouse_id,
    priority: values.priority,
    required_date: values.required_date,
    destination: destinationBody,
    supplier_name: type === "INBOUND" ? values.supplier_name : null,
    notes: values.notes,
    lines: values.lines.map((line) => ({
      product_id: line.product_id,
      lot_id: line.lot_id || null,
      quantity: line.quantity,
      notes: line.notes,
    })),
  }
}

export const REQUEST_FIELDS = [
  "customer_id",
  "request_type",
  "warehouse_id",
  "priority",
  "required_date",
  "supplier_name",
  "notes",
  "destination",
  "destination.recipient_name",
  "destination.address",
  "destination.city",
  "destination.province",
  "destination.postal_code",
  "destination.country_code",
  "destination.phone",
  "destination.email",
  "lines",
  "lines.*.product_id",
  "lines.*.lot_id",
  "lines.*.quantity",
  "lines.*.notes",
] as const

export const REQUEST_CODE_FIELDS = {
  warehouse_inactive: "warehouse_id",
  customer_inactive: "customer_id",
  customer_scope_violation: "customer_id",
  duplicate_product: "lines",
} as const
