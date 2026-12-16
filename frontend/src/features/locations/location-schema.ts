import { z } from "zod"

import { optionalPositiveDecimal, optionalText } from "@/lib/zod-helpers"
import { LOCATION_TYPES, SPECIAL_PURPOSES, type LocationType } from "@/types/locations"

export const LOCATION_CODE_PATTERN = /^[A-Z0-9][A-Z0-9_-]{0,19}$/

/** Nivel jerárquico: un hijo siempre tiene un nivel mayor que su padre. */
const LEVEL: Record<Exclude<LocationType, "SPECIAL">, number> = {
  ZONE: 1,
  AISLE: 2,
  SHELF: 3,
  RACK: 3,
  LEVEL: 4,
  POSITION: 5,
}

/** POSITION y SPECIAL son siempre almacenables; el resto no admite existencias. */
export function isStorableType(type: LocationType): boolean {
  return type === "POSITION" || type === "SPECIAL"
}

/** Puede tener ubicaciones hijas (POSITION y SPECIAL no). */
export function canHaveChildren(type: LocationType): boolean {
  return type !== "POSITION" && type !== "SPECIAL"
}

/**
 * `true` si una ubicación de tipo `child` puede colgar de una de tipo `parent` (`null` = del
 * depósito). SPECIAL cuelga del depósito o de un ZONE.
 */
export function isValidParent(child: LocationType, parent: LocationType | null): boolean {
  if (parent === null) return true
  if (child === "SPECIAL") return parent === "ZONE"
  if (parent === "SPECIAL") return false
  return LEVEL[parent] < LEVEL[child]
}

/** Mensaje si `parent` no puede contener una ubicación de tipo `child`, o `null`. */
export function hierarchyError(child: LocationType, parent: LocationType | null): string | null {
  if (isValidParent(child, parent)) return null
  return child === "SPECIAL"
    ? "Una ubicación especial cuelga del depósito o de un sector."
    : "La ubicación padre debe ser de un nivel superior."
}

interface LocationSchemaOptions {
  creating: boolean
  /** Tipo de cada posible ubicación padre, para validar la jerarquía (opcional). */
  parentTypes?: Readonly<Record<string, LocationType>>
}

export function locationSchema({ creating, parentTypes = {} }: LocationSchemaOptions) {
  return z
    .object({
      warehouse_id: z.string(),
      parent_id: z.string().transform((value) => (value === "" ? null : value)),
      location_type: z.enum(LOCATION_TYPES, "Elegí el tipo de ubicación."),
      special_purpose: z
        .union([z.enum(SPECIAL_PURPOSES), z.literal("")])
        .transform((value) => (value === "" ? null : value)),
      code: z
        .string()
        .trim()
        .transform((value) => value.toUpperCase()),
      name: optionalText(120),
      customer_id: z.string().transform((value) => (value === "" ? null : value)),
      max_units: optionalPositiveDecimal(3, 12),
      max_weight_kg: optionalPositiveDecimal(3, 12),
      max_volume_m3: optionalPositiveDecimal(6, 12),
    })
    .superRefine((values, ctx) => {
      if (!creating) return
      if (values.warehouse_id === "") {
        ctx.addIssue({ code: "custom", path: ["warehouse_id"], message: "Elegí el depósito." })
      }
      if (values.code === "") {
        ctx.addIssue({ code: "custom", path: ["code"], message: "Ingresá el código." })
      } else if (!LOCATION_CODE_PATTERN.test(values.code)) {
        ctx.addIssue({
          code: "custom",
          path: ["code"],
          message: "Hasta 20 caracteres: letras, números, guion o guion bajo.",
        })
      }
      if (values.location_type === "SPECIAL" && values.special_purpose === null) {
        ctx.addIssue({
          code: "custom",
          path: ["special_purpose"],
          message: "Elegí el propósito de la ubicación especial.",
        })
      }
      if (values.location_type !== "SPECIAL" && values.special_purpose !== null) {
        ctx.addIssue({
          code: "custom",
          path: ["special_purpose"],
          message: "El propósito especial solo aplica a ubicaciones especiales.",
        })
      }
      const parentType = values.parent_id ? (parentTypes[values.parent_id] ?? null) : null
      const problem = parentType ? hierarchyError(values.location_type, parentType) : null
      if (problem) ctx.addIssue({ code: "custom", path: ["parent_id"], message: problem })
    })
}

export type LocationFormInput = z.input<ReturnType<typeof locationSchema>>
export type LocationFormValues = z.output<ReturnType<typeof locationSchema>>

export const LOCATION_FIELDS = [
  "warehouse_id",
  "parent_id",
  "location_type",
  "special_purpose",
  "code",
  "name",
  "customer_id",
  "max_units",
  "max_weight_kg",
  "max_volume_m3",
] as const

export const LOCATION_CODE_FIELDS = {
  location_code_already_exists: "code",
  code_already_exists: "code",
  invalid_location_hierarchy: "parent_id",
  location_parent_mismatch: "parent_id",
  warehouse_inactive: "warehouse_id",
  customer_inactive: "customer_id",
  customer_scope_violation: "customer_id",
} as const
