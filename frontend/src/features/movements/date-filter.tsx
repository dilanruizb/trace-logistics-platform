import { useId } from "react"

import { Input } from "@/components/ui/input"

/** Filtro de fecha (`YYYY-MM-DD`) con etiqueta visible compacta. */
export function DateFilter({
  label,
  value,
  onChange,
}: {
  label: string
  value: string
  onChange: (value: string) => void
}) {
  const id = useId()
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="text-sm whitespace-nowrap text-muted-foreground">
        {label}
      </label>
      <Input
        id={id}
        type="date"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-40"
      />
    </div>
  )
}
