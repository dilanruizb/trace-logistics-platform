import { Download, FileText, LoaderCircle, TriangleAlert, Upload } from "lucide-react"
import { useId, useRef, useState } from "react"

import { EmptyState } from "@/components/data-states"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import {
  EVIDENCE_ACCEPT,
  evidenceFileError,
  formatBytes,
  saveBlob,
} from "@/features/receipts/evidence-file"
import { useUploadDispatchDocument } from "@/features/dispatches/use-dispatches"
import { describeMutationError } from "@/lib/form-errors"
import { formatDateTime } from "@/lib/format"
import { DOCUMENT_TYPE_LABELS } from "@/lib/shipment-labels"
import { downloadDispatchDocument } from "@/services/shipments"
import {
  DISPATCH_DOCUMENT_TYPES,
  type Dispatch,
  type DispatchDocumentType,
} from "@/types/shipments"

function UploadForm({ dispatchId }: { dispatchId: string }) {
  const ids = { file: useId(), type: useId(), description: useId() }
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [type, setType] = useState<DispatchDocumentType>("REMITO")
  const [description, setDescription] = useState("")
  const [error, setError] = useState<string | null>(null)
  const upload = useUploadDispatchDocument(dispatchId)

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
    try {
      await upload.mutateAsync({
        file,
        documentType: type,
        description: description.trim() || null,
      })
      setFile(null)
      setDescription("")
      if (inputRef.current) inputRef.current.value = ""
    } catch (caught) {
      setError(describeMutationError(caught))
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-md border border-dashed p-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.file}>Archivo</Label>
          <Input
            id={ids.file}
            ref={inputRef}
            type="file"
            accept={EVIDENCE_ACCEPT}
            onChange={(event) => {
              const next = event.target.files?.[0] ?? null
              setFile(next)
              setError(next ? evidenceFileError(next) : null)
            }}
          />
          <p className="text-xs text-muted-foreground">PDF, JPEG, PNG o WEBP, hasta 10 MB.</p>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.type}>Tipo de documento</Label>
          <NativeSelect
            id={ids.type}
            value={type}
            onChange={(event) => setType(event.target.value as DispatchDocumentType)}
          >
            {DISPATCH_DOCUMENT_TYPES.map((value) => (
              <NativeSelectOption key={value} value={value}>
                {DOCUMENT_TYPE_LABELS[value]}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.description}>Descripción</Label>
          <Input
            id={ids.description}
            value={description}
            maxLength={255}
            placeholder="Opcional"
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
      </div>
      {error && (
        <p role="alert" className="flex items-start gap-2 text-sm text-destructive">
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
        Subir documento
      </Button>
    </div>
  )
}

/** Documentos del despacho (remito, guía, manifiesto firmado...): listado, descarga y subida. */
export function DispatchDocuments({
  dispatch,
  canUpload,
}: {
  dispatch: Dispatch
  canUpload: boolean
}) {
  const [downloading, setDownloading] = useState<string | null>(null)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  const download = async (documentId: string, fileName: string) => {
    setDownloadError(null)
    setDownloading(documentId)
    try {
      const file = await downloadDispatchDocument(dispatch.id, documentId)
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
          No se pudo descargar el documento. {downloadError}
        </p>
      )}
      {dispatch.documents.length === 0 ? (
        <EmptyState icon={FileText} title="El despacho no tiene documentos." />
      ) : (
        <ul className="flex flex-col divide-y rounded-md border" aria-label="Documentos">
          {dispatch.documents.map((doc) => (
            <li
              key={doc.id}
              className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
            >
              <div className="flex min-w-0 flex-col gap-0.5">
                <span className="max-w-72 truncate font-medium">{doc.file_name}</span>
                <span className="text-xs text-muted-foreground">
                  {DOCUMENT_TYPE_LABELS[doc.document_type] ?? doc.document_type} ·{" "}
                  {formatBytes(doc.size_bytes)}
                  {doc.description && ` · ${doc.description}`}
                  {doc.uploaded_by && ` · ${doc.uploaded_by.full_name}`} ·{" "}
                  {formatDateTime(doc.uploaded_at)}
                </span>
              </div>
              <Button
                variant="outline"
                size="sm"
                disabled={downloading === doc.id}
                onClick={() => void download(doc.id, doc.file_name)}
                aria-label={`Descargar ${doc.file_name}`}
              >
                {downloading === doc.id ? (
                  <LoaderCircle className="animate-spin" aria-hidden="true" />
                ) : (
                  <Download aria-hidden="true" />
                )}
                Descargar
              </Button>
            </li>
          ))}
        </ul>
      )}
      {canUpload && <UploadForm dispatchId={dispatch.id} />}
    </div>
  )
}
