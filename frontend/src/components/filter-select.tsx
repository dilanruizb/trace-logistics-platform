import { useId } from "react"

import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { cn } from "@/lib/utils"

export interface FilterOption {
  value: string
  label: string
}

interface FilterSelectProps {
  /** Etiqueta accesible del filtro. */
  label: string
  value: string
  onChange: (value: string) => void
  options: readonly FilterOption[]
  /** Texto de la opción "sin filtro" (valor vacío). */
  allLabel: string
  disabled?: boolean
  className?: string
}

/** Filtro de listado con un select nativo y una opción "todos". */
export function FilterSelect({
  label,
  value,
  onChange,
  options,
  allLabel,
  disabled,
  className,
}: FilterSelectProps) {
  const id = useId()
  return (
    <div className={cn("w-full sm:w-48", className)}>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <NativeSelect
        id={id}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        <NativeSelectOption value="">{allLabel}</NativeSelectOption>
        {options.map((option) => (
          <NativeSelectOption key={option.value} value={option.value}>
            {option.label}
          </NativeSelectOption>
        ))}
      </NativeSelect>
    </div>
  )
}
