const dateFormatter = new Intl.DateTimeFormat("es-AR", { dateStyle: "medium" })
const dateTimeFormatter = new Intl.DateTimeFormat("es-AR", {
  dateStyle: "short",
  timeStyle: "short",
})

function parseDate(value: string | null | undefined): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** Fecha corta legible (p. ej. "16 dic 2026"). Devuelve `fallback` si no hay fecha válida. */
export function formatDate(value: string | null | undefined, fallback = "—"): string {
  const date = parseDate(value)
  return date ? dateFormatter.format(date) : fallback
}

/** Fecha y hora (p. ej. "16/12/26, 09:30"). Devuelve `fallback` si no hay fecha válida. */
export function formatDateTime(value: string | null | undefined, fallback = "—"): string {
  const date = parseDate(value)
  return date ? dateTimeFormatter.format(date) : fallback
}

/** Iniciales para el avatar (máx. 2 letras). */
export function initials(firstName: string, lastName: string, fallback = "?"): string {
  const letters = `${firstName.trim().charAt(0)}${lastName.trim().charAt(0)}`.toUpperCase()
  return letters || fallback
}

/** "1 usuario" / "3 usuarios". */
export function pluralize(count: number, singular: string, plural: string): string {
  return `${count.toLocaleString("es-AR")} ${count === 1 ? singular : plural}`
}
