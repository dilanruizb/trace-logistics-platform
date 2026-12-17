import { Ban, Download, FileText, LoaderCircle } from "lucide-react"
import { useState } from "react"

import { EmptyState } from "@/components/data-states"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { EvidencePicker, type PendingEvidence } from "@/features/incidents/evidence-picker"
import {
  useUploadIncidentEvidence,
  useVoidIncidentEvidence,
} from "@/features/incidents/use-incidents"
import { formatBytes, saveBlob } from "@/features/receipts/evidence-file"
import { describeMutationError } from "@/lib/form-errors"
import { formatDateTime } from "@/lib/format"
import { INCIDENT_EVIDENCE_TYPE_LABELS } from "@/lib/incident-labels"
import { downloadIncidentEvidence } from "@/services/incidents"
import type { IncidentEvidence } from "@/types/incidents"

function EvidenceRow({
  incidentId,
  evidence,
  canVoid,
  onVoid,
}: {
  incidentId: string
  evidence: IncidentEvidence
  canVoid: boolean
  onVoid: (evidence: IncidentEvidence) => void
}) {
  const [downloading, setDownloading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const download = async () => {
    setDownloading(true)
    setError(null)
    try {
      const file = await downloadIncidentEvidence(incidentId, evidence.id)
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
          {INCIDENT_EVIDENCE_TYPE_LABELS[evidence.evidence_type] ?? evidence.evidence_type}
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
      <p className="text-xs text-muted-foreground">
        {evidence.uploaded_by?.full_name ?? "Sistema"} · {formatDateTime(evidence.uploaded_at)}
      </p>
      <p className="font-mono text-xs break-all text-muted-foreground">SHA-256 {evidence.sha256}</p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </li>
  )
}

/**
 * Evidencias de la incidencia: descarga autenticada, anulación con motivo (internos con
 * `incidents.manage`) y alta de nuevas mientras no esté cerrada.
 */
export function IncidentEvidences({
  incidentId,
  evidences,
  canVoid,
  canUpload,
}: {
  incidentId: string
  evidences: IncidentEvidence[]
  canVoid: boolean
  canUpload: boolean
}) {
  const upload = useUploadIncidentEvidence(incidentId)
  const voidEvidence = useVoidIncidentEvidence(incidentId)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const [pending, setPending] = useState<PendingEvidence[]>([])
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)

  const send = async () => {
    setUploading(true)
    setUploadError(null)
    const failed: PendingEvidence[] = []
    const messages: string[] = []
    for (const item of pending) {
      try {
        await upload.mutateAsync({ file: item.file, evidence_type: item.evidence_type })
      } catch (error) {
        failed.push(item)
        messages.push(`${item.file.name}: ${describeMutationError(error)}`)
      }
    }
    setPending(failed)
    setUploadError(messages.length > 0 ? messages.join(" ") : null)
    setUploading(false)
  }

  return (
    <div className="flex flex-col gap-4">
      {evidences.length === 0 ? (
        <EmptyState title="Sin evidencias adjuntas." />
      ) : (
        <ul className="flex flex-col gap-2" aria-label="Evidencias">
          {evidences.map((evidence) => (
            <EvidenceRow
              key={evidence.id}
              incidentId={incidentId}
              evidence={evidence}
              canVoid={canVoid}
              onVoid={(target) =>
                setReason({
                  title: `¿Anular la evidencia ${target.file_name}?`,
                  description:
                    "La evidencia no se borra: queda marcada como anulada con tu usuario, la fecha y el motivo.",
                  confirmLabel: "Anular evidencia",
                  destructive: true,
                  onConfirm: (text) =>
                    voidEvidence.mutateAsync({ evidenceId: target.id, reason: text ?? "" }),
                })
              }
            />
          ))}
        </ul>
      )}
      {canUpload && (
        <div className="flex flex-col gap-2">
          <EvidencePicker value={pending} onChange={setPending} disabled={uploading} />
          {uploadError && (
            <p role="alert" className="text-sm text-destructive">
              {uploadError}
            </p>
          )}
          {pending.length > 0 && (
            <div className="flex justify-end">
              <Button type="button" onClick={() => void send()} disabled={uploading}>
                {uploading && <LoaderCircle className="animate-spin" aria-hidden="true" />}
                Subir evidencias
              </Button>
            </div>
          )}
        </div>
      )}
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
