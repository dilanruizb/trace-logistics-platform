/** Tamaño máximo de una evidencia (el backend responde 413 `file_too_large` si se supera). */
export const MAX_EVIDENCE_BYTES = 10 * 1024 * 1024

/** Tipos admitidos: MIME ⇒ extensiones válidas. El backend además verifica la firma. */
const ALLOWED: Record<string, readonly string[]> = {
  "image/jpeg": ["jpg", "jpeg"],
  "image/png": ["png"],
  "image/webp": ["webp"],
  "application/pdf": ["pdf"],
}

export const EVIDENCE_ACCEPT =
  ".jpg,.jpeg,.png,.webp,.pdf,image/jpeg,image/png,image/webp,application/pdf"

/** Valida tipo (MIME y extensión) y tamaño de una evidencia. Devuelve el error o `null`. */
export function evidenceFileError(file: Pick<File, "name" | "type" | "size">): string | null {
  const extension = file.name.includes(".") ? file.name.split(".").pop()!.toLowerCase() : ""
  const extensions = ALLOWED[file.type]
  if (!extensions || !extensions.includes(extension)) {
    return "Tipo de archivo no admitido: solo JPEG, PNG, WEBP o PDF."
  }
  if (file.size === 0) return "El archivo está vacío."
  if (file.size > MAX_EVIDENCE_BYTES) return "El archivo supera el máximo de 10 MB."
  return null
}

/** "1,5 MB", "320 KB". */
export function formatBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toLocaleString("es-AR", { maximumFractionDigits: 1 })} MB`
  }
  return `${Math.max(1, Math.round(bytes / 1024)).toLocaleString("es-AR")} KB`
}

/** Dispara la descarga de un `Blob` en el navegador. */
export function saveBlob(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = fileName
  anchor.rel = "noopener"
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  // Se libera después de que el navegador tome la descarga.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
