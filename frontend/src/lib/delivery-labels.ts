import type { DeliveryResult, EvidenceType, FailureReason } from "@/types/deliveries"

export const DELIVERY_RESULT_LABELS: Record<DeliveryResult, string> = {
  DELIVERED: "Entregado",
  PARTIAL: "Entrega parcial",
  FAILED: "No se pudo entregar",
}

export const FAILURE_REASON_LABELS: Record<FailureReason, string> = {
  ABSENT: "Destinatario ausente",
  WRONG_ADDRESS: "Dirección incorrecta",
  REFUSED: "El destinatario rechazó la entrega",
  ADDRESS_INACCESSIBLE: "Dirección inaccesible",
  CLOSED: "Local cerrado",
  OTHER: "Otro motivo",
}

export const EVIDENCE_TYPE_LABELS: Record<EvidenceType, string> = {
  SIGNATURE: "Firma",
  PHOTO: "Foto",
  DOCUMENT: "Documento",
}
