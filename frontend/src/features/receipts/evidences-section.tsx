import { Download, FileText, LoaderCircle, Paperclip, TriangleAlert, Upload } from "lucide-react"
import { useId, useRef, useState } from "react"

import { EmptyState } from "@/components/data-states"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  EVIDENCE_ACCEPT,
  evidenceFileError,
  formatBytes,
  saveBlob,
} from "@/features/receipts/evidence-file"
import { useUploadEvidence } from "@/features/receipts/use-receipts"
import { describeMutationError } from "@/lib/form-errors"
import { formatDateTime } from "@/lib/format"
import { downloadEvidence } from "@/services/receipts"
import type { Receipt } from "@/types/receipts"

function UploadForm({ receiptId }: { receiptId: string }) {
  const fileId = useId()
  const descriptionId = useId()
  const errorId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [description, setDescription] = useState("")
  const [error, setError] = useState<string | null>(null)
  const upload = useUploadEvidence(receiptId)

  const submit = async () => {
    setError(null)
    if (!file) {
      setError("Elegí un archivo.")
      return
    }
    const problem = evidenceFileError(file)
    if (problem) {
      setError(problem)
      return
    }
    if (description.trim().length > 255) {
      setError("La descripción admite hasta 255 caracteres.")
      return
    }
    try {
      await upload.mutateAsync({ file, description: description.trim() || null })
      setFile(null)
      setDescription("")
      if (inputRef.current) inputRef.current.value = ""
    } catch (caught) {
      setError(describeMutationError(caught))
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-md border border-dashed p-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor={fileId}>Archivo</Label>
          <Input
            id={fileId}
            ref={inputRef}
            type="file"
            accept={EVIDENCE_ACCEPT}
            aria-describedby={error ? errorId : undefined}
            aria-invalid={error ? true : undefined}
            onChange={(event) => {
              const next = event.target.files?.[0] ?? null
              setFile(next)
              setError(next ? evidenceFileError(next) : null)
            }}
          />
          <p className="text-xs text-muted-foreground">JPEG, PNG, WEBP o PDF, hasta 10 MB.</p>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={descriptionId}>Descripción</Label>
          <Input
            id={descriptionId}
            value={description}
            maxLength={255}
            placeholder="Opcional (p. ej. remito firmado)"
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
      </div>
      {error && (
        <p id={errorId} role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {error}
        </p>
      )}
      <Button
        type="button"
        className="w-fit"
        onClick={() => void submit()}
        disabled={upload.isPending}
      >
        {upload.isPending ? (
          <LoaderCircle className="animate-spin" aria-hidden="true" />
        ) : (
          <Upload aria-hidden="true" />
        )}
        Subir evidencia
      </Button>
    </div>
  )
}

/** Evidencias de una recepción: listado, descarga autenticada y subida. */
export function EvidencesSection({ receipt, canUpload }: { receipt: Receipt; canUpload: boolean }) {
  const [downloading, setDownloading] = useState<string | null>(null)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  const download = async (evidenceId: string, fileName: string) => {
    setDownloadError(null)
    setDownloading(evidenceId)
    try {
      const file = await downloadEvidence(receipt.id, evidenceId)
      saveBlob(file.blob, file.fileName ?? fileName)
    } catch (caught) {
      setDownloadError(describeMutationError(caught))
    } finally {
      setDownloading(null)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {downloadError && (
        <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          No se pudo descargar la evidencia. {downloadError}
        </p>
      )}
      {receipt.evidences.length === 0 ? (
        <EmptyState icon={Paperclip} title="La recepción no tiene evidencias." />
      ) : (
        <Table aria-label="Evidencias">
          <TableHeader className="bg-muted/40">
            <TableRow className="hover:bg-transparent">
              <TableHead className="px-4">Archivo</TableHead>
              <TableHead className="hidden px-4 md:table-cell">Subido por</TableHead>
              <TableHead className="px-4">
                <span className="sr-only">Acciones</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {receipt.evidences.map((evidence) => (
              <TableRow key={evidence.id}>
                <TableCell className="px-4 py-3">
                  <div className="flex items-start gap-2">
                    <FileText
                      className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                      aria-hidden="true"
                    />
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="max-w-72 truncate font-medium">{evidence.file_name}</span>
                      <span className="text-xs text-muted-foreground">
                        {formatBytes(evidence.size_bytes)}
                        {evidence.description && ` · ${evidence.description}`}
                      </span>
                    </div>
                  </div>
                </TableCell>
                <TableCell className="hidden px-4 py-3 text-sm md:table-cell">
                  {evidence.uploaded_by?.full_name ?? "—"}
                  <div className="text-xs text-muted-foreground">
                    {formatDateTime(evidence.uploaded_at)}
                  </div>
                </TableCell>
                <TableCell className="px-4 py-3 text-right">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={downloading === evidence.id}
                    onClick={() => void download(evidence.id, evidence.file_name)}
                    aria-label={`Descargar ${evidence.file_name}`}
                  >
                    {downloading === evidence.id ? (
                      <LoaderCircle className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Download aria-hidden="true" />
                    )}
                    Descargar
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {canUpload && <UploadForm receiptId={receipt.id} />}
    </div>
  )
}
