import type { Carrier, CarrierCoverage } from "@/types/shipments"

/** Describe una regla de cobertura en una frase corta. */
export function describeCoverage(row: CarrierCoverage, services: Carrier["services"]): string {
  const service = row.service_id
    ? (services.find((s) => s.id === row.service_id)?.name ?? "Servicio")
    : "Todos los servicios"
  const place = row.province ? `${row.province} (${row.country_code})` : `Todo ${row.country_code}`
  const postal =
    row.postal_code_from && row.postal_code_to
      ? ` · CP ${row.postal_code_from} a ${row.postal_code_to}`
      : ""
  return `${place}${postal} · ${service}`
}
