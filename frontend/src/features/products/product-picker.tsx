import { Search } from "lucide-react"
import { useDeferredValue, useState, type ComponentProps } from "react"

import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { useProducts } from "@/features/products/use-products"
import type { Product, TrackingType } from "@/types/products"

interface ProductPickerProps extends Pick<
  ComponentProps<"select">,
  "id" | "aria-describedby" | "aria-invalid" | "disabled"
> {
  value: Product | null
  onChange: (product: Product | null) => void
  /** Solo productos con este tipo de seguimiento. */
  trackingType?: TrackingType
  customerId?: string
  /** Etiqueta accesible del campo de búsqueda. */
  searchLabel?: string
}

/** Selector de producto activo con búsqueda (SKU, nombre, marca...), hasta 50 resultados. */
export function ProductPicker({
  value,
  onChange,
  trackingType,
  customerId,
  searchLabel = "Buscar producto",
  disabled,
  ...selectProps
}: ProductPickerProps) {
  const [q, setQ] = useState("")
  const deferredQ = useDeferredValue(q.trim())
  const { data, isPending, isError } = useProducts({
    page: 1,
    page_size: 50,
    q: deferredQ || undefined,
    tracking_type: trackingType,
    customer_id: customerId,
    is_active: true,
  })
  const results = data?.items ?? []
  const options = value && !results.some((p) => p.id === value.id) ? [value, ...results] : results

  return (
    <div className="flex flex-col gap-2">
      <div className="relative">
        <Search
          className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
          aria-hidden="true"
        />
        <Input
          type="search"
          aria-label={searchLabel}
          placeholder="Filtrar por SKU o nombre…"
          value={q}
          disabled={disabled}
          onChange={(event) => setQ(event.target.value)}
          className="pl-8"
        />
      </div>
      <NativeSelect
        {...selectProps}
        disabled={disabled}
        value={value?.id ?? ""}
        onChange={(event) => onChange(options.find((p) => p.id === event.target.value) ?? null)}
      >
        <NativeSelectOption value="">
          {isPending
            ? "Cargando productos…"
            : isError
              ? "No se pudieron cargar los productos"
              : options.length === 0
                ? "Sin productos que coincidan"
                : "Elegí un producto"}
        </NativeSelectOption>
        {options.map((product) => (
          <NativeSelectOption key={product.id} value={product.id}>
            {product.sku} — {product.name} ({product.customer_name})
          </NativeSelectOption>
        ))}
      </NativeSelect>
    </div>
  )
}
