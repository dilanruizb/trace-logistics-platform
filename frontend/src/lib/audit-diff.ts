import type { AuditOperation } from "@/types/audit"

export interface DiffRow {
  column: string
  before: unknown
  after: unknown
  hasBefore: boolean
}

function isChange(value: unknown): value is { old?: unknown; new?: unknown } {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    ("old" in value || "new" in value)
  )
}

/** Filas antes/después. UPDATE: `{col: {old, new}}`; INSERT: `{col: valor}` (solo «después»). */
export function diffRows(
  changes: Record<string, unknown> | null | undefined,
  operation: AuditOperation
): DiffRow[] {
  return Object.entries(changes ?? {})
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([column, value]) => {
      if (operation === "UPDATE" && isChange(value)) {
        return { column, before: value.old, after: value.new, hasBefore: true }
      }
      return { column, before: undefined, after: value, hasBefore: false }
    })
}

export function formatAuditValue(value: unknown): string {
  if (value === null || value === undefined) return "—"
  if (typeof value === "string") return value === "" ? "(vacío)" : value
  if (typeof value === "object") return JSON.stringify(value, null, 1)
  return String(value)
}
