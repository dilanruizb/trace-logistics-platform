import { Search, X } from "lucide-react"
import { useEffect, useId, useRef, useState } from "react"

import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"

export const SEARCH_DEBOUNCE_MS = 300

interface SearchInputProps {
  /** Búsqueda aplicada (p. ej. la de la URL). */
  value: string
  /** Se invoca con el texto (recortado) tras una pausa al escribir, o al limpiar. */
  onSearch: (value: string) => void
  /** Etiqueta accesible del campo. */
  label: string
  placeholder?: string
  className?: string
}

/** Campo de búsqueda con espera (debounce) y botón para limpiar. */
export function SearchInput({ value, onSearch, label, placeholder, className }: SearchInputProps) {
  const id = useId()
  const [text, setText] = useState(value)
  const [committed, setCommitted] = useState(value)
  const timer = useRef<number | undefined>(undefined)

  // La búsqueda cambió desde afuera (atrás/adelante, limpiar filtros): sincroniza el campo.
  if (value !== committed) {
    setCommitted(value)
    setText(value)
  }

  useEffect(() => () => window.clearTimeout(timer.current), [])

  const commit = (next: string) => {
    window.clearTimeout(timer.current)
    const trimmed = next.trim()
    setCommitted(trimmed)
    if (trimmed !== value) onSearch(trimmed)
  }

  return (
    <div className={cn("relative w-full sm:max-w-xs", className)}>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <Search
        className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
        aria-hidden="true"
      />
      <Input
        id={id}
        type="search"
        value={text}
        placeholder={placeholder}
        autoComplete="off"
        className="pr-8 pl-8 [&::-webkit-search-cancel-button]:hidden"
        onChange={(event) => {
          const next = event.target.value
          setText(next)
          window.clearTimeout(timer.current)
          timer.current = window.setTimeout(() => commit(next), SEARCH_DEBOUNCE_MS)
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit(text)
          if (event.key === "Escape" && text) {
            setText("")
            commit("")
          }
        }}
      />
      {text && (
        <button
          type="button"
          onClick={() => {
            setText("")
            commit("")
          }}
          className="absolute top-1/2 right-1.5 flex size-6 -translate-y-1/2 items-center justify-center rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50"
          aria-label="Limpiar búsqueda"
        >
          <X className="size-3.5" aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
