import { Eraser, PenLine } from "lucide-react"
import { useEffect, useRef, useState, type PointerEvent } from "react"

import { Button } from "@/components/ui/button"

/** Convierte el canvas a un archivo PNG (`null` si el navegador no puede exportarlo). */
function canvasToPngFile(canvas: HTMLCanvasElement, name = "firma.png"): Promise<File | null> {
  return new Promise((resolve) => {
    canvas.toBlob(
      (blob) => resolve(blob ? new File([blob], name, { type: "image/png" }) : null),
      "image/png"
    )
  })
}

interface SignaturePadProps {
  /** Se invoca con el PNG al «Usar firma», y con `null` al borrarla. */
  onChange: (file: File | null) => void
  disabled?: boolean
}

/**
 * Firma dibujada con el dedo o el mouse en un canvas, exportada a PNG. No reemplaza la validación
 * del backend: el archivo se valida igual (tipo, firma del archivo y tamaño).
 */
export function SignaturePad({ onChange, disabled = false }: SignaturePadProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)
  const [hasInk, setHasInk] = useState(false)
  const [accepted, setAccepted] = useState(false)

  useEffect(() => {
    const canvas = canvasRef.current
    const context = canvas?.getContext?.("2d")
    if (!canvas || !context) return
    context.lineWidth = 2.5
    context.lineCap = "round"
    context.lineJoin = "round"
    context.strokeStyle = "#111827"
  }, [])

  const point = (event: PointerEvent<HTMLCanvasElement>) => {
    const canvas = event.currentTarget
    const rect = canvas.getBoundingClientRect()
    const scaleX = rect.width ? canvas.width / rect.width : 1
    const scaleY = rect.height ? canvas.height / rect.height : 1
    return { x: (event.clientX - rect.left) * scaleX, y: (event.clientY - rect.top) * scaleY }
  }

  const start = (event: PointerEvent<HTMLCanvasElement>) => {
    if (disabled) return
    const context = event.currentTarget.getContext?.("2d")
    if (!context) return
    event.currentTarget.setPointerCapture?.(event.pointerId)
    drawing.current = true
    const { x, y } = point(event)
    context.beginPath()
    context.moveTo(x, y)
    context.lineTo(x + 0.01, y)
    context.stroke()
    setHasInk(true)
    if (accepted) {
      setAccepted(false)
      onChange(null)
    }
  }

  const move = (event: PointerEvent<HTMLCanvasElement>) => {
    if (!drawing.current) return
    const context = event.currentTarget.getContext?.("2d")
    if (!context) return
    const { x, y } = point(event)
    context.lineTo(x, y)
    context.stroke()
  }

  const stop = () => {
    drawing.current = false
  }

  const clear = () => {
    const canvas = canvasRef.current
    const context = canvas?.getContext?.("2d")
    if (canvas && context) context.clearRect(0, 0, canvas.width, canvas.height)
    setHasInk(false)
    setAccepted(false)
    onChange(null)
  }

  const accept = async () => {
    if (!canvasRef.current) return
    const file = await canvasToPngFile(canvasRef.current)
    if (!file) return
    setAccepted(true)
    onChange(file)
  }

  return (
    <div className="flex flex-col gap-2">
      <canvas
        ref={canvasRef}
        width={600}
        height={220}
        role="img"
        aria-label="Área de firma: dibujá la firma con el dedo o el mouse"
        className="h-44 w-full touch-none rounded-md border bg-white"
        onPointerDown={start}
        onPointerMove={move}
        onPointerUp={stop}
        onPointerCancel={stop}
        onPointerLeave={stop}
      />
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => void accept()}
          disabled={disabled || !hasInk || accepted}
        >
          <PenLine aria-hidden="true" />
          Usar firma
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={clear}
          disabled={disabled || !hasInk}
        >
          <Eraser aria-hidden="true" />
          Borrar firma
        </Button>
        {accepted && (
          <span role="status" className="text-sm text-emerald-700 dark:text-emerald-300">
            Firma adjuntada.
          </span>
        )}
      </div>
    </div>
  )
}
