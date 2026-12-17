import { describe, expect, it } from "vitest"

import { describeApiError, knownApiErrorMessage } from "@/lib/api-errors"
import { ApiError } from "@/services/api-client"

const CODES = [
  "invalid_incident_transition",
  "assignee_required",
  "incident_not_editable",
  "closure_requires_different_user",
  "incident_type_inactive",
  "invalid_related_reference",
  "assignee_not_eligible",
  "future_date_not_allowed",
  "incident_type_code_already_exists",
  "incident_type_in_use",
  "evidence_already_voided",
  "internal_user_required",
]

describe("errores de la Etapa 8", () => {
  it.each(CODES)("%s tiene un mensaje propio en español", (code) => {
    const error = new ApiError(409, code, "texto del backend")
    const message = knownApiErrorMessage(error)
    expect(message).toBeTruthy()
    expect(message).not.toContain("texto del backend")
    expect(describeApiError(error)).toBe(message)
  })
})
