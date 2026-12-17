import { CircleCheck, CircleX, Search } from "lucide-react"
import { useId, useState } from "react"

import { QueryError } from "@/components/data-states"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { describeCoverage } from "@/features/carriers/coverage-format"
import { useCoverageCheck } from "@/features/carriers/use-carriers"
import type { Carrier, CoverageCheckParams } from "@/types/shipments"

/** Verificador de cobertura: `GET /carriers/{id}/covers`. */
export function CoverageChecker({ carrier }: { carrier: Carrier }) {
  const ids = { country: useId(), province: useId(), postal: useId(), service: useId() }
  const [draft, setDraft] = useState({
    country_code: "AR",
    province: "",
    postal_code: "",
    service_id: "",
  })
  const [params, setParams] = useState<CoverageCheckParams | null>(null)
  const result = useCoverageCheck(carrier.id, params)

  return (
    <section
      aria-label="Verificador de cobertura"
      className="flex flex-col gap-3 rounded-lg border p-4"
    >
      <h3 className="text-sm font-semibold">Verificar cobertura de un destino</h3>
      <form
        className="grid gap-3 sm:grid-cols-5"
        onSubmit={(event) => {
          event.preventDefault()
          setParams({
            country_code: draft.country_code.trim().toUpperCase() || undefined,
            province: draft.province.trim() || undefined,
            postal_code: draft.postal_code.trim() || undefined,
            service_id: draft.service_id || undefined,
          })
        }}
      >
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.country}>País del destino</Label>
          <Input
            id={ids.country}
            value={draft.country_code}
            maxLength={2}
            className="font-mono uppercase"
            onChange={(e) => setDraft({ ...draft, country_code: e.target.value })}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.province}>Provincia del destino</Label>
          <Input
            id={ids.province}
            value={draft.province}
            onChange={(e) => setDraft({ ...draft, province: e.target.value })}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.postal}>Código postal del destino</Label>
          <Input
            id={ids.postal}
            value={draft.postal_code}
            onChange={(e) => setDraft({ ...draft, postal_code: e.target.value })}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.service}>Servicio a verificar</Label>
          <NativeSelect
            id={ids.service}
            value={draft.service_id}
            onChange={(e) => setDraft({ ...draft, service_id: e.target.value })}
          >
            <NativeSelectOption value="">Cualquier servicio</NativeSelectOption>
            {carrier.services.map((service) => (
              <NativeSelectOption key={service.id} value={service.id}>
                {service.name}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex items-end">
          <Button type="submit" variant="outline" disabled={result.isFetching}>
            <Search aria-hidden="true" />
            Verificar
          </Button>
        </div>
      </form>
      {params !== null && result.isError && (
        <QueryError
          title="No se pudo verificar la cobertura."
          error={result.error}
          onRetry={() => void result.refetch()}
          retrying={result.isFetching}
        />
      )}
      {params !== null && result.data && (
        <div role="status" className="flex flex-col gap-2 text-sm">
          {result.data.covered ? (
            <p className="flex items-center gap-2 font-medium text-emerald-700 dark:text-emerald-300">
              <CircleCheck className="size-4" aria-hidden="true" />
              El destino está cubierto.
            </p>
          ) : (
            <p className="flex items-center gap-2 font-medium text-destructive">
              <CircleX className="size-4" aria-hidden="true" />
              El destino no está cubierto.
            </p>
          )}
          {result.data.matches.length > 0 && (
            <ul className="list-disc pl-5 text-muted-foreground" aria-label="Reglas que aplican">
              {result.data.matches.map((match, index) => (
                <li key={match.id ?? index}>{describeCoverage(match, carrier.services)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
