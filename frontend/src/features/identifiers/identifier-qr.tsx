import QRCode from "react-qr-code"

import { cn } from "@/lib/utils"

/**
 * Imagen SVG del QR de un identificador. Codifica **solo** el valor opaco generado por TRACE
 * (`TRC-…`), sin datos del cliente ni del producto.
 */
export function IdentifierQr({
  value,
  size = 64,
  className,
}: {
  value: string
  size?: number
  className?: string
}) {
  return (
    <div className={cn("inline-flex rounded-md border bg-white p-1.5", className)}>
      <QRCode value={value} size={size} level="M" role="img" aria-label={`Código QR ${value}`} />
    </div>
  )
}
