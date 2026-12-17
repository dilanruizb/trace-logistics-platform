import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle, Plus, Trash2 } from "lucide-react"
import { useState } from "react"
import { useFieldArray, useForm } from "react-hook-form"

import { FormErrorAlert, SelectField, TextField } from "@/components/form-fields"
import { Button } from "@/components/ui/button"
import { Form } from "@/components/ui/form"
import {
  coverageSchema,
  type CoverageFormInput,
  type CoverageFormValues,
} from "@/features/carriers/carrier-schema"
import { describeCoverage } from "@/features/carriers/coverage-format"
import { useReplaceCoverage } from "@/features/carriers/use-carriers"
import { applyApiErrors } from "@/lib/form-errors"
import type { Carrier, CarrierCoverage } from "@/types/shipments"

function emptyRow(): CoverageFormInput["rows"][number] {
  return {
    country_code: "AR",
    province: "",
    postal_code_from: "",
    postal_code_to: "",
    service_id: "",
  }
}

function toForm(coverage: CarrierCoverage[]): CoverageFormInput {
  return {
    rows: coverage.map((row) => ({
      country_code: row.country_code,
      province: row.province ?? "",
      postal_code_from: row.postal_code_from ?? "",
      postal_code_to: row.postal_code_to ?? "",
      service_id: row.service_id ?? "",
    })),
  }
}

/**
 * Editor de la cobertura completa del transportista: `PUT /carriers/{id}/coverage` reemplaza la
 * lista entera. Sin permiso de gestión se muestra solo lectura.
 */
export function CoverageEditor({ carrier, canManage }: { carrier: Carrier; canManage: boolean }) {
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const replace = useReplaceCoverage(carrier.id)
  const form = useForm<CoverageFormInput, unknown, CoverageFormValues>({
    resolver: zodResolver(coverageSchema),
    defaultValues: toForm(carrier.coverage),
  })
  const rows = useFieldArray({ control: form.control, name: "rows" })

  if (!canManage) {
    return carrier.coverage.length === 0 ? (
      <p className="text-sm text-muted-foreground">
        El transportista no tiene cobertura cargada: no admite envíos hasta definirla.
      </p>
    ) : (
      <ul className="flex flex-col divide-y rounded-md border text-sm" aria-label="Cobertura">
        {carrier.coverage.map((row, index) => (
          <li key={row.id ?? index} className="px-4 py-2">
            {describeCoverage(row, carrier.services)}
          </li>
        ))}
      </ul>
    )
  }

  const serviceOptions = carrier.services.map((service) => ({
    value: service.id,
    label: service.name,
  }))

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    setSaved(false)
    try {
      await replace.mutateAsync(
        values.rows.map((row) => ({
          country_code: row.country_code,
          province: row.province,
          postal_code_from: row.postal_code_from,
          postal_code_to: row.postal_code_to,
          service_id: row.service_id,
        }))
      )
      setSaved(true)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: [
            "rows",
            "rows.*.country_code",
            "rows.*.province",
            "rows.*.postal_code_from",
            "rows.*.postal_code_to",
            "rows.*.service_id",
          ],
          fieldAliases: { coverage: "rows" },
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Cobertura">
        <FormErrorAlert message={formError} title="No se pudo guardar la cobertura" />
        {rows.fields.length === 0 && (
          <p className="text-sm text-muted-foreground">
            Sin reglas: el transportista no admite envíos hasta que cargues su cobertura.
          </p>
        )}
        <ul className="flex flex-col gap-3" aria-label="Reglas de cobertura">
          {rows.fields.map((field, index) => (
            <li
              key={field.id}
              aria-label={`Regla ${index + 1}`}
              className="grid gap-3 rounded-lg border p-3 sm:grid-cols-6"
            >
              <TextField
                control={form.control}
                name={`rows.${index}.country_code`}
                label="País"
                maxLength={2}
                inputClassName="font-mono uppercase"
              />
              <TextField
                control={form.control}
                name={`rows.${index}.province`}
                label="Provincia"
                description="Vacío = todo el país."
                className="sm:col-span-2"
              />
              <TextField
                control={form.control}
                name={`rows.${index}.postal_code_from`}
                label="CP desde"
              />
              <TextField
                control={form.control}
                name={`rows.${index}.postal_code_to`}
                label="CP hasta"
              />
              <SelectField
                control={form.control}
                name={`rows.${index}.service_id`}
                label="Servicio"
                placeholder="Todos los servicios"
                options={serviceOptions}
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="w-fit sm:col-span-6"
                onClick={() => rows.remove(index)}
                aria-label={`Quitar regla ${index + 1}`}
              >
                <Trash2 aria-hidden="true" />
                Quitar regla
              </Button>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="outline" onClick={() => rows.append(emptyRow())}>
            <Plus aria-hidden="true" />
            Agregar regla
          </Button>
          <Button type="submit" disabled={replace.isPending}>
            {replace.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Guardar cobertura
          </Button>
          {saved && (
            <span role="status" className="text-sm text-muted-foreground">
              Cobertura guardada.
            </span>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          Al guardar se reemplaza la lista completa de reglas.
        </p>
      </form>
    </Form>
  )
}
