import { describe, expect, it } from "vitest"

import { describeApiError, knownApiErrorMessage } from "@/lib/api-errors"
import { ApiError } from "@/services/api-client"

const CODES = [
  "invalid_shipment_transition",
  "order_not_ready_for_dispatch",
  "carrier_inactive",
  "carrier_service_inactive",
  "carrier_has_active_shipments",
  "carrier_code_already_exists",
  "carrier_service_code_already_exists",
  "destination_not_covered",
  "shipment_not_editable",
  "quantity_exceeds_packable",
  "stock_not_at_dispatch",
  "service_weight_exceeded",
  "service_packages_exceeded",
  "shipment_not_dispatchable",
  "order_has_shipments",
  "order_has_open_shipments",
  "role_not_allowed_for_carrier_user",
  "location_outbound_blocked",
]

describe("errores de la Etapa 6", () => {
  it.each(CODES)("%s tiene un mensaje propio en español", (code) => {
    const error = new ApiError(409, code, "texto del backend")
    const message = knownApiErrorMessage(error)
    expect(message).toBeTruthy()
    expect(message).not.toContain("texto del backend")
    expect(describeApiError(error)).toBe(message)
  })
})
