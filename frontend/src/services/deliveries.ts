import { apiClient, apiDownload, type DownloadedFile } from "@/services/api-client"
import type {
  AttemptData,
  AttemptEvidenceFile,
  Delivery,
  DeliveryAttempt,
  RescheduleBody,
} from "@/types/deliveries"

interface ReadOptions {
  signal?: AbortSignal
}

const shipmentBase = (id: string) => `/shipments/${encodeURIComponent(id)}`
const attemptBase = (id: string) => `/delivery-attempts/${encodeURIComponent(id)}`

/** `GET /shipments/{id}/delivery` [deliveries.read]. */
export function getDelivery(shipmentId: string, options: ReadOptions = {}): Promise<Delivery> {
  return apiClient.get<Delivery>(`${shipmentBase(shipmentId)}/delivery`, {
    signal: options.signal,
  })
}

/**
 * Arma el multipart de un intento: `data` (JSON) + `file0`, `file1`, … en el orden de
 * `evidences`; cada meta apunta a su archivo con `field`.
 */
export function buildAttemptForm(
  data: Omit<AttemptData, "evidences">,
  evidences: readonly AttemptEvidenceFile[]
): FormData {
  const form = new FormData()
  const payload: AttemptData = {
    ...data,
    evidences: evidences.map((evidence, index) => ({ ...evidence.meta, field: `file${index}` })),
  }
  form.append("data", JSON.stringify(payload))
  evidences.forEach((evidence, index) => {
    form.append(`file${index}`, evidence.file, evidence.file.name)
  })
  return form
}

/**
 * `POST /shipments/{id}/delivery-attempts` [deliveries.record], multipart. Exige `Idempotency-Key`
 * (8–64 caracteres): repetir la clave devuelve el intento original (200) sin duplicarlo.
 */
export function recordDeliveryAttempt(
  shipmentId: string,
  data: Omit<AttemptData, "evidences">,
  evidences: readonly AttemptEvidenceFile[],
  idempotencyKey: string
): Promise<DeliveryAttempt> {
  return apiClient.post<DeliveryAttempt>(
    `${shipmentBase(shipmentId)}/delivery-attempts`,
    buildAttemptForm(data, evidences),
    { headers: { "Idempotency-Key": idempotencyKey } }
  )
}

/** `POST /shipments/{id}/reschedule` [deliveries.record] → `FAILED_DELIVERY` a `OUT_FOR_DELIVERY`. */
export function rescheduleDelivery(shipmentId: string, body: RescheduleBody): Promise<Delivery> {
  return apiClient.post<Delivery>(`${shipmentBase(shipmentId)}/reschedule`, body)
}

/** `GET /delivery-attempts/{id}/evidences/{evidence_id}/download`: archivo con el token de la sesión. */
export function downloadDeliveryEvidence(
  attemptId: string,
  evidenceId: string
): Promise<DownloadedFile> {
  return apiDownload(
    `${attemptBase(attemptId)}/evidences/${encodeURIComponent(evidenceId)}/download`
  )
}

/** `POST /delivery-attempts/{id}/evidences/{evidence_id}/void` [deliveries.manage, interno]. */
export function voidDeliveryEvidence(
  attemptId: string,
  evidenceId: string,
  reason: string
): Promise<unknown> {
  return apiClient.post(
    `${attemptBase(attemptId)}/evidences/${encodeURIComponent(evidenceId)}/void`,
    {
      reason,
    }
  )
}
