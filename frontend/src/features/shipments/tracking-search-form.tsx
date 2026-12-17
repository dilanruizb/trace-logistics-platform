import { Search } from "lucide-react"
import { useId, useState } from "react"
import { useNavigate } from "react-router"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

/** Campo para buscar un envío por su código de seguimiento (`/seguimiento/:codigo`). */
export function TrackingSearchForm({ initial = "" }: { initial?: string }) {
  const id = useId()
  const navigate = useNavigate()
  const [code, setCode] = useState(initial)
  return (
    <form
      role="search"
      aria-label="Buscar por código de seguimiento"
      className="flex items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        const trimmed = code.trim().toUpperCase()
        if (trimmed) void navigate(`/seguimiento/${encodeURIComponent(trimmed)}`)
      }}
    >
      <label htmlFor={id} className="sr-only">
        Código de seguimiento
      </label>
      <Input
        id={id}
        value={code}
        onChange={(event) => setCode(event.target.value)}
        placeholder="Código de seguimiento"
        className="w-52 font-mono"
        maxLength={30}
        autoComplete="off"
      />
      <Button type="submit" variant="outline">
        <Search aria-hidden="true" />
        Buscar
      </Button>
    </form>
  )
}
