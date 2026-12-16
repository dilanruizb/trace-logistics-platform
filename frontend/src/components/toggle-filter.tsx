import { useId } from "react"

import { Checkbox } from "@/components/ui/checkbox"

/** Filtro de listado de tipo sí/no (p. ej. "Mis solicitudes", "Asignadas a mí"). */
export function ToggleFilter({
  label,
  checked,
  onChange,
}: {
  label: string
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  const id = useId()
  return (
    <div className="flex items-center gap-2">
      <Checkbox id={id} checked={checked} onCheckedChange={(next) => onChange(next === true)} />
      <label htmlFor={id} className="text-sm whitespace-nowrap">
        {label}
      </label>
    </div>
  )
}
