import { useId } from "react"

import { Input } from "@/components/ui/input"

/** Filtro de texto que aplica el valor al salir del campo o con Enter. */
export function TextFilter({
  label,
  placeholder,
  value,
  onChange,
}: {
  label: string
  placeholder?: string
  value: string
  onChange: (value: string) => void
}) {
  const id = useId()
  return (
    <div className="w-full sm:w-48">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <Input
        key={value}
        id={id}
        defaultValue={value}
        placeholder={placeholder}
        onBlur={(event) => {
          if (event.target.value.trim() !== value) onChange(event.target.value.trim())
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur()
        }}
      />
    </div>
  )
}
