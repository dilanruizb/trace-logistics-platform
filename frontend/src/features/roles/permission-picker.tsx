import { useMemo } from "react"

import { Checkbox } from "@/components/ui/checkbox"
import { groupPermissions } from "@/features/roles/permission-groups"
import type { PermissionItem } from "@/types/roles"

/** Permisos agrupados por módulo; en `readOnly` solo se muestran, sin poder cambiarlos. */
export function PermissionPicker({
  catalog,
  value,
  onChange,
  readOnly = false,
}: {
  catalog: readonly PermissionItem[]
  value: readonly string[]
  onChange?: (codes: string[]) => void
  readOnly?: boolean
}) {
  const groups = useMemo(() => groupPermissions(catalog), [catalog])
  const selected = new Set(value)
  const toggle = (codes: string[], on: boolean) => {
    const next = new Set(selected)
    for (const code of codes) {
      if (on) next.add(code)
      else next.delete(code)
    }
    onChange?.([...next].sort())
  }

  return (
    <div className="flex flex-col gap-4">
      {groups.map(([module, items]) => {
        const codes = items.map((item) => item.code)
        const count = codes.filter((code) => selected.has(code)).length
        return (
          <fieldset key={module} className="rounded-md border p-3">
            <legend className="px-1 text-sm font-semibold">
              <label className="flex items-center gap-2">
                {!readOnly && (
                  <Checkbox
                    checked={count === codes.length ? true : count > 0 ? "indeterminate" : false}
                    onCheckedChange={(checked) => toggle(codes, checked === true)}
                    aria-label={`Todos los permisos de ${module}`}
                  />
                )}
                <span className="capitalize">{module.replaceAll("_", " ")}</span>
                <span className="text-xs font-normal text-muted-foreground">
                  {count}/{codes.length}
                </span>
              </label>
            </legend>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {items.map((item) => (
                <label key={item.code} className="flex items-start gap-2 text-sm">
                  <Checkbox
                    className="mt-0.5"
                    checked={selected.has(item.code)}
                    disabled={readOnly}
                    onCheckedChange={(checked) => toggle([item.code], checked === true)}
                  />
                  <span className="flex flex-col">
                    <span className="font-mono text-xs">{item.code}</span>
                    <span className="text-xs text-muted-foreground">{item.description}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
        )
      })}
    </div>
  )
}
