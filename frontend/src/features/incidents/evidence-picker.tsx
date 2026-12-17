import { Paperclip, X } from "lucide-react"
import { useId, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { guessEvidenceType, incidentEvidenceError } from "@/features/incidents/incident-schema"
import { EVIDENCE_ACCEPT, formatBytes } from "@/features/receipts/evidence-file"
import type { IncidentEvidenceType } from "@/types/incidents"

export interface PendingEvidence {
  id: string
  file: File
  evidence_type: IncidentEvidenceType
}

/**
 * Selector de archivos de evidencia (JPEG/PNG/WEBP/PDF, hasta 10 MB). Valida cada archivo al
 * elegirlo: el backend vuelve a validar tipo, firma y tamaño.
 */
export function EvidencePicker({
  value,
  onChange,
  disabled,
  label = "Adjuntar evidencias",
}: {
  value: PendingEvidence[]
  onChange: (next: PendingEvidence[]) => void
  disabled?: boolean
  label?: string
}) {
  const inputId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)

  const add = (list: FileList | null) => {
    if (!list) return
    const accepted: PendingEvidence[] = []
    const problems: string[] = []
    for (const file of Array.from(list)) {
      const problem = incidentEvidenceError(file)
      if (problem) problems.push(`${file.name}: ${problem}`)
      else {
        accepted.push({
          id: `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(36).slice(2, 8)}`,
          file,
          evidence_type: guessEvidenceType(file),
        })
      }
    }
    setError(problems.length > 0 ? problems.join(" ") : null)
    if (accepted.length > 0) onChange([...value, ...accepted])
    if (inputRef.current) inputRef.current.value = ""
  }

  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={inputId}>{label}</Label>
      <Input
        id={inputId}
        ref={inputRef}
        type="file"
        accept={EVIDENCE_ACCEPT}
        multiple
        disabled={disabled}
        onChange={(event) => add(event.target.files)}
      />
      <p className="flex items-center gap-1 text-xs text-muted-foreground">
        <Paperclip className="size-3.5" aria-hidden="true" />
        JPEG, PNG, WEBP o PDF. Hasta 10 MB cada uno.
      </p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {value.length > 0 && (
        <ul className="flex flex-col gap-1" aria-label="Archivos a adjuntar">
          {value.map((item) => (
            <li
              key={item.id}
              className="flex items-center gap-2 rounded-md border px-2 py-1 text-sm"
            >
              <span className="min-w-0 flex-1 truncate">{item.file.name}</span>
              <span className="text-xs text-muted-foreground">{formatBytes(item.file.size)}</span>
              <Button
                type="button"
                size="icon"
                variant="ghost"
                disabled={disabled}
                aria-label={`Quitar ${item.file.name}`}
                onClick={() => onChange(value.filter((other) => other.id !== item.id))}
              >
                <X aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
