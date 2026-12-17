import { Ban, Download, FileText, LoaderCircle } from "lucide-react"
import { useState } from "react"

import { EmptyState } from "@/components/data-states"
import { DeliveryResultBadge } from "@/components/delivery-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { useVoidEvidence } from "@/features/deliveries/use-deliveries"
import { formatBytes, saveBlob } from "@/features/receipts/evidence-file"
import { destinationAddress } from "@/features/requests/request-format"
import { EVIDENCE_TYPE_LABELS, FAILURE_REASON_LABELS } from "@/lib/delivery-labels"
import { describeMutationError } from "@/lib/form-errors"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import { downloadDeliveryEvidence } from "@/services/deliveries"
import type { DeclaredLocation, DeliveryAttempt, DeliveryEvidence } from "@/types/deliveries"

/** La ubicación siempre se rotula «declarada»: TRACE no la verifica. */
export function DeclaredLocationText({ location }: { location: DeclaredLocation | null }) {
  if (!location) return null
  const coordinates =
    location.latitude !== null && location.longitude !== null
      ? `${location.latitude}, ${location.longitude}`
      : null
  const parts = [location.text, coordinates].filter(Boolean)
  if (parts.length === 0) return null
  return (
    <p className="text-sm">
      Ubicación declarada: {parts.join(" · ")}{" "}
      <span className="text-xs text-muted-foreground">
        (declarada por quien registró, sin verificar)
      </span>
    </p>
  )
}

function EvidenceRow({
  attemptId,
  evidence,
  canVoid,
  onVoid,
}: {
  attemptId: string
  evidence: DeliveryEvidence
  canVoid: boolean
  onVoid: (evidence: DeliveryEvidence) => void
}) {
  const [downloading, setDownloading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const download = async () => {
    setDownloading(true)
    setError(null)
    try {
      const file = await downloadDeliveryEvidence(attemptId, evidence.id)
      saveBlob(file.blob, file.fileName ?? evidence.file_name)
    } catch (caught) {
      setError(describeMutationError(caught))
    } finally {
      setDownloading(false)
    }
  }

  return (
    <li
      className="flex flex-col gap-1 rounded-md border p-2"
      aria-label={`Evidencia ${evidence.file_name}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{evidence.file_name}</span>
        <ToneBadge tone="neutral">
          {EVIDENCE_TYPE_LABELS[evidence.evidence_type] ?? evidence.evidence_type}
        </ToneBadge>
        {evidence.voided && <ToneBadge tone="danger">Anulada</ToneBadge>}
        <span className="text-xs text-muted-foreground">{formatBytes(evidence.size_bytes)}</span>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => void download()}
          disabled={downloading}
          aria-label={`Descargar ${evidence.file_name}`}
        >
          {downloading ? (
            <LoaderCircle className="animate-spin" aria-hidden="true" />
          ) : (
            <Download aria-hidden="true" />
          )}
          Descargar
        </Button>
        {canVoid && !evidence.voided && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => onVoid(evidence)}
            aria-label={`Anular ${evidence.file_name}`}
          >
            <Ban aria-hidden="true" />
            Anular
          </Button>
        )}
      </div>
      {evidence.description && <p className="text-sm">{evidence.description}</p>}
      {evidence.voided && (
        <p className="text-sm text-destructive">
          Anulada{evidence.voided_at ? ` el ${formatDateTime(evidence.voided_at)}` : ""}
          {evidence.void_reason ? `: ${evidence.void_reason}` : "."}
        </p>
      )}
      <DeclaredLocationText location={evidence.declared_location} />
      <p className="font-mono text-xs break-all text-muted-foreground">SHA-256 {evidence.sha256}</p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </li>
  )
}

function AttemptCard({
  attempt,
  canVoid,
  onVoid,
}: {
  attempt: DeliveryAttempt
  canVoid: boolean
  onVoid: (attempt: DeliveryAttempt, evidence: DeliveryEvidence) => void
}) {
  return (
    <li
      className="flex flex-col gap-3 rounded-lg border p-4"
      aria-label={`Intento ${attempt.attempt_number}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Intento {attempt.attempt_number}</span>
        <DeliveryResultBadge result={attempt.result} />
        <span className="font-mono text-xs text-muted-foreground">{attempt.number}</span>
        <span className="text-sm text-muted-foreground">
          {formatDateTime(attempt.attempted_at)}
        </span>
      </div>
      <div className="flex flex-col gap-1 text-sm">
        {attempt.receiver_name && (
          <p>
            Recibió: <span className="font-medium">{attempt.receiver_name}</span>
            {attempt.receiver_relationship && ` (${attempt.receiver_relationship})`}
            {attempt.receiver_document && ` · Documento ${attempt.receiver_document}`}
          </p>
        )}
        {attempt.failure_reason && (
          <p>Motivo: {FAILURE_REASON_LABELS[attempt.failure_reason] ?? attempt.failure_reason}</p>
        )}
        {attempt.items.length > 0 && (
          <ul className="list-disc pl-5">
            {attempt.items.map((item) => (
              <li key={item.shipment_item_id}>
                {item.product_sku} · {item.product_name}: {formatQuantity(item.delivered_quantity)}{" "}
                entregadas
              </li>
            ))}
          </ul>
        )}
        {attempt.delivery_address && (
          <p className="text-muted-foreground">
            Destino: {destinationAddress(attempt.delivery_address)}
          </p>
        )}
        <DeclaredLocationText location={attempt.declared_location} />
        {attempt.notes && <p>{attempt.notes}</p>}
        <p className="text-xs text-muted-foreground">
          {attempt.recorded_by_carrier_user
            ? "Registrado por el transportista"
            : "Registrado en TRACE"}
          {attempt.recorded_by && ` · ${attempt.recorded_by.full_name}`}
        </p>
      </div>
      {attempt.evidences.length > 0 ? (
        <ul
          className="flex flex-col gap-2"
          aria-label={`Evidencias del intento ${attempt.attempt_number}`}
        >
          {attempt.evidences.map((evidence) => (
            <EvidenceRow
              key={evidence.id}
              attemptId={attempt.id}
              evidence={evidence}
              canVoid={canVoid}
              onVoid={(target) => onVoid(attempt, target)}
            />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">Sin evidencias adjuntas.</p>
      )}
    </li>
  )
}

/** Historial de intentos de entrega, con evidencias descargables. Anular: solo internos con `deliveries.manage`. */
export function AttemptsList({
  attempts,
  canVoid,
}: {
  attempts: DeliveryAttempt[]
  canVoid: boolean
}) {
  const voidEvidence = useVoidEvidence()
  const [reason, setReason] = useState<ReasonRequest | null>(null)

  if (attempts.length === 0) {
    return <EmptyState title="Todavía no hay intentos de entrega registrados." />
  }
  // Más reciente primero.
  const ordered = [...attempts].sort((a, b) => b.attempt_number - a.attempt_number)
  return (
    <>
      <ol className="flex flex-col gap-3" aria-label="Intentos de entrega">
        {ordered.map((attempt) => (
          <AttemptCard
            key={attempt.id}
            attempt={attempt}
            canVoid={canVoid}
            onVoid={(target, evidence) =>
              setReason({
                title: `¿Anular la evidencia ${evidence.file_name}?`,
                description:
                  "La evidencia no se borra: queda marcada como anulada con tu usuario, la fecha y el motivo. No se puede anular la última evidencia válida de una entrega completa o parcial.",
                confirmLabel: "Anular evidencia",
                destructive: true,
                maxLength: 500,
                onConfirm: (text) =>
                  voidEvidence.mutateAsync({
                    attemptId: target.id,
                    evidenceId: evidence.id,
                    reason: text ?? "",
                  }),
              })
            }
          />
        ))}
      </ol>
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </>
  )
}
