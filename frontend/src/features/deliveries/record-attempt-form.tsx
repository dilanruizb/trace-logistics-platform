import { zodResolver } from "@hookform/resolvers/zod"
import { Camera, LoaderCircle, LocateFixed, Paperclip, X } from "lucide-react"
import { useId, useMemo, useRef, useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import { FormErrorAlert, SelectField, TextField, TextareaField } from "@/components/form-fields"
import { Button } from "@/components/ui/button"
import { Form } from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  buildAttemptData,
  attemptSchema,
  evidenceFilesError,
  evidenceRequirementError,
  type AttemptInput,
  type AttemptValues,
} from "@/features/deliveries/delivery-schema"
import { requestPosition } from "@/features/deliveries/geolocation"
import { SignaturePad } from "@/features/deliveries/signature-pad"
import { useRecordAttempt } from "@/features/deliveries/use-deliveries"
import { EVIDENCE_ACCEPT, formatBytes } from "@/features/receipts/evidence-file"
import { useIdempotencyKey } from "@/features/receipts/use-idempotency-key"
import { DELIVERY_RESULT_LABELS, FAILURE_REASON_LABELS } from "@/lib/delivery-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { formatQuantity } from "@/lib/quantity"
import type {
  AttemptEvidenceFile,
  Delivery,
  DeliveryAttempt,
  DeliveryResult,
} from "@/types/deliveries"
import { FAILURE_REASONS } from "@/types/deliveries"

const RESULT_OPTIONS = (Object.keys(DELIVERY_RESULT_LABELS) as DeliveryResult[]).map((value) => ({
  value,
  label: DELIVERY_RESULT_LABELS[value],
}))
const FAILURE_OPTIONS = FAILURE_REASONS.map((value) => ({
  value,
  label: FAILURE_REASON_LABELS[value],
}))

interface AttachedFile {
  id: string
  file: File
  evidence_type: "PHOTO" | "DOCUMENT"
  captured_at: string
}

/**
 * Formulario de registro de un intento de entrega: resultado, receptor, motivo, cantidades por
 * ítem (parcial) y evidencias (fotos/archivos y firma). Mobile-first. El backend valida todo de
 * nuevo (permisos, estado, pendiente, evidencia obligatoria).
 */
export function RecordAttemptForm({
  shipmentId,
  delivery,
  onRecorded,
}: {
  shipmentId: string
  delivery: Delivery
  onRecorded: (attempt: DeliveryAttempt) => void
}) {
  const photoId = useId()
  const fileId = useId()
  const photoRef = useRef<HTMLInputElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const idempotency = useIdempotencyKey()
  const record = useRecordAttempt(shipmentId)
  const [formError, setFormError] = useState<string | null>(null)
  const [evidenceError, setEvidenceError] = useState<string | null>(null)
  const [attached, setAttached] = useState<AttachedFile[]>([])
  const [signature, setSignature] = useState<File | null>(null)
  const [locating, setLocating] = useState(false)
  const [locationError, setLocationError] = useState<string | null>(null)

  const pendingItems = useMemo(
    () => delivery.items.filter((item) => Number(item.pending_quantity) > 0),
    [delivery.items]
  )
  const form = useForm<AttemptInput, unknown, AttemptValues>({
    resolver: zodResolver(attemptSchema),
    defaultValues: {
      result: "DELIVERED",
      receiver_name: "",
      receiver_document: "",
      receiver_relationship: "",
      failure_reason: "",
      notes: "",
      location_text: "",
      latitude: "",
      longitude: "",
      items: pendingItems.map((item) => ({
        shipment_item_id: item.id,
        pending: item.pending_quantity,
        quantity: "",
      })),
    },
  })
  const result = useWatch({ control: form.control, name: "result" })

  const addFiles = (list: FileList | null) => {
    if (!list) return
    const added: AttachedFile[] = Array.from(list).map((file) => ({
      id: `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(36).slice(2, 8)}`,
      file,
      evidence_type: file.type === "application/pdf" ? "DOCUMENT" : "PHOTO",
      captured_at: new Date().toISOString(),
    }))
    setAttached((current) => [...current, ...added])
    setEvidenceError(null)
    if (photoRef.current) photoRef.current.value = ""
    if (fileRef.current) fileRef.current.value = ""
  }

  const locate = async () => {
    setLocating(true)
    setLocationError(null)
    try {
      const position = await requestPosition()
      form.setValue("latitude", position.latitude, { shouldValidate: true })
      form.setValue("longitude", position.longitude, { shouldValidate: true })
    } catch (error) {
      setLocationError(error instanceof Error ? error.message : "No se pudo obtener la ubicación.")
    } finally {
      setLocating(false)
    }
  }

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const evidences: AttemptEvidenceFile[] = []
    if (signature) {
      evidences.push({
        file: signature,
        meta: {
          evidence_type: "SIGNATURE",
          description: "Firma del receptor",
          captured_at: new Date().toISOString(),
        },
      })
    }
    for (const item of attached) {
      evidences.push({
        file: item.file,
        meta: { evidence_type: item.evidence_type, captured_at: item.captured_at },
      })
    }
    const missing = evidenceRequirementError(values.result, evidences)
    const invalid = evidenceFilesError(evidences.map((evidence) => evidence.file))
    if (missing || invalid) {
      setEvidenceError(missing ?? invalid)
      return
    }
    setEvidenceError(null)
    const data = buildAttemptData(values)
    const key = idempotency.keyFor({
      shipmentId,
      data,
      files: evidences.map((evidence) => [evidence.file.name, evidence.file.size]),
    })
    try {
      const attempt = await record.mutateAsync({ data, evidences, idempotencyKey: key })
      onRecorded(attempt)
    } catch (error) {
      idempotency.failed(error)
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: [
            "result",
            "receiver_name",
            "receiver_document",
            "receiver_relationship",
            "failure_reason",
            "notes",
            "location_text",
            "latitude",
            "longitude",
            "items",
            "items.*.quantity",
          ],
          fieldAliases: {
            declared_location_text: "location_text",
            declared_latitude: "latitude",
            declared_longitude: "longitude",
          },
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-5"
        aria-label="Registrar resultado de entrega"
      >
        <FormErrorAlert message={formError} title="No se pudo registrar la entrega" />
        <SelectField
          control={form.control}
          name="result"
          label="Resultado"
          required
          options={RESULT_OPTIONS}
        />

        {result !== "FAILED" && (
          <fieldset className="grid gap-4 sm:grid-cols-2">
            <legend className="mb-2 text-sm font-medium">Quién recibió</legend>
            <TextField
              control={form.control}
              name="receiver_name"
              label="Nombre del receptor"
              required
              maxLength={150}
              autoComplete="off"
              className="sm:col-span-2"
            />
            <TextField
              control={form.control}
              name="receiver_document"
              label="Documento"
              maxLength={50}
              autoComplete="off"
            />
            <TextField
              control={form.control}
              name="receiver_relationship"
              label="Vínculo con el destinatario"
              maxLength={100}
              autoComplete="off"
            />
          </fieldset>
        )}

        {result !== "DELIVERED" && (
          <SelectField
            control={form.control}
            name="failure_reason"
            label={result === "PARTIAL" ? "Motivo de lo no entregado" : "Motivo"}
            required
            placeholder="Elegí el motivo"
            options={FAILURE_OPTIONS}
          />
        )}

        {result === "PARTIAL" && (
          <fieldset className="flex flex-col gap-3">
            <legend className="mb-1 text-sm font-medium">Cantidades entregadas</legend>
            {pendingItems.map((item, index) => (
              <TextField
                key={item.id}
                control={form.control}
                name={`items.${index}.quantity`}
                label={`Entregado de ${item.product_sku} (${item.package_number})`}
                description={`${item.product_name} · pendiente ${formatQuantity(item.pending_quantity)}`}
                inputMode="decimal"
                placeholder="0"
                inputClassName="min-h-11"
              />
            ))}
            {typeof form.formState.errors.items?.message === "string" && (
              <p role="alert" className="text-sm text-destructive">
                {form.formState.errors.items.message}
              </p>
            )}
            {typeof form.formState.errors.items?.root?.message === "string" && (
              <p role="alert" className="text-sm text-destructive">
                {form.formState.errors.items.root.message}
              </p>
            )}
          </fieldset>
        )}

        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-sm font-medium">
            Evidencias{result === "FAILED" ? " (opcionales)" : " (foto o firma obligatoria)"}
          </legend>
          <div className="flex flex-col gap-2">
            <Label htmlFor={photoId} className="sr-only">
              Tomar o elegir una foto
            </Label>
            <Input
              id={photoId}
              ref={photoRef}
              type="file"
              accept="image/*"
              capture="environment"
              multiple
              className="min-h-11"
              onChange={(event) => addFiles(event.target.files)}
            />
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <Camera className="size-3.5" aria-hidden="true" />
              En el celular se abre la cámara.
            </p>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor={fileId} className="sr-only">
              Adjuntar archivo
            </Label>
            <Input
              id={fileId}
              ref={fileRef}
              type="file"
              accept={EVIDENCE_ACCEPT}
              multiple
              className="min-h-11"
              onChange={(event) => addFiles(event.target.files)}
            />
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <Paperclip className="size-3.5" aria-hidden="true" />
              JPEG, PNG, WEBP o PDF. Hasta 10 MB cada uno.
            </p>
          </div>
          {attached.length > 0 && (
            <ul className="flex flex-col gap-1" aria-label="Archivos adjuntos">
              {attached.map((item) => (
                <li
                  key={item.id}
                  className="flex items-center gap-2 rounded-md border px-2 py-1 text-sm"
                >
                  <span className="min-w-0 flex-1 truncate">{item.file.name}</span>
                  <span className="text-xs text-muted-foreground">
                    {formatBytes(item.file.size)}
                  </span>
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    aria-label={`Quitar ${item.file.name}`}
                    onClick={() =>
                      setAttached((current) => current.filter((c) => c.id !== item.id))
                    }
                  >
                    <X aria-hidden="true" />
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-col gap-1">
            <p className="text-sm font-medium">Firma del receptor</p>
            <SignaturePad onChange={setSignature} disabled={record.isPending} />
          </div>
          {evidenceError && (
            <p role="alert" className="text-sm text-destructive">
              {evidenceError}
            </p>
          )}
        </fieldset>

        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-sm font-medium">Ubicación declarada (opcional)</legend>
          <p className="text-xs text-muted-foreground">
            Es la ubicación que informás vos: TRACE la guarda como «declarada» y no la verifica.
          </p>
          <TextField
            control={form.control}
            name="location_text"
            label="Lugar de la entrega"
            maxLength={255}
            autoComplete="off"
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField
              control={form.control}
              name="latitude"
              label="Latitud declarada"
              inputMode="decimal"
              autoComplete="off"
            />
            <TextField
              control={form.control}
              name="longitude"
              label="Longitud declarada"
              inputMode="decimal"
              autoComplete="off"
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => void locate()}
              disabled={locating}
            >
              {locating ? (
                <LoaderCircle className="animate-spin" aria-hidden="true" />
              ) : (
                <LocateFixed aria-hidden="true" />
              )}
              Usar mi ubicación
            </Button>
            {locationError && (
              <p role="alert" className="text-sm text-destructive">
                {locationError}
              </p>
            )}
          </div>
        </fieldset>

        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />

        <Button type="submit" size="lg" className="min-h-11" disabled={record.isPending}>
          {record.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
          Registrar resultado
        </Button>
      </form>
    </Form>
  )
}
