import { LoaderCircle, ScanBarcode, SearchX } from "lucide-react"
import { useRef, useState, type FormEvent } from "react"
import { Link } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { EmptyState, QueryError } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { LotStatusBadge, SerialStatusBadge } from "@/components/status-badge"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { normalizeScan } from "@/features/identifiers/normalize-scan"
import { useLookup } from "@/features/identifiers/use-identifiers"
import {
  BARCODE_FORMAT_LABELS,
  formatPlainDate,
  IDENTIFIER_TYPE_LABELS,
  MATCH_TYPE_LABELS,
} from "@/lib/catalog-labels"
import type { LookupResponse, ScanMatch } from "@/types/identifiers"

function MatchDetail({ match }: { match: ScanMatch }) {
  if (match.identifier) {
    const format = match.identifier.barcode_format
    return (
      <div className="flex flex-col gap-0.5">
        <span className="font-mono text-xs">{match.identifier.value}</span>
        <span className="text-xs text-muted-foreground">
          {IDENTIFIER_TYPE_LABELS[match.identifier.identifier_type]}
          {format ? ` · ${BARCODE_FORMAT_LABELS[format]}` : ""}
          {match.identifier.is_active ? "" : " · inactivo"}
        </span>
      </div>
    )
  }
  if (match.lot) {
    return (
      <div className="flex flex-col items-start gap-1">
        <span className="font-mono text-xs">{match.lot.lot_code}</span>
        <div className="flex items-center gap-2">
          <LotStatusBadge status={match.lot.status} />
          {match.lot.expires_on && (
            <span className="text-xs text-muted-foreground">
              Vence {formatPlainDate(match.lot.expires_on)}
            </span>
          )}
        </div>
      </div>
    )
  }
  if (match.serial) {
    return (
      <div className="flex flex-col items-start gap-1">
        <span className="font-mono text-xs">{match.serial.serial_number}</span>
        <SerialStatusBadge status={match.serial.status} />
      </div>
    )
  }
  return <span className="text-muted-foreground">—</span>
}

function Results({ result }: { result: LookupResponse }) {
  if (result.matches.length === 0) {
    return (
      <EmptyState
        icon={SearchX}
        title={`Sin coincidencias para "${result.code}".`}
        description="El código no corresponde a ningún identificador, SKU, código interno, lote o serie a tu alcance."
      />
    )
  }
  return (
    <Table aria-label="Coincidencias">
      <TableHeader className="bg-muted/40">
        <TableRow className="hover:bg-transparent">
          <TableHead className="px-4">Coincidencia</TableHead>
          <TableHead className="px-4">Producto</TableHead>
          <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
          <TableHead className="px-4">Detalle</TableHead>
          <TableHead className="hidden px-4 sm:table-cell">Estado</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {result.matches.map((match, index) => (
          <TableRow key={`${match.match_type}-${match.product.id}-${index}`}>
            <TableCell className="px-4 py-3">
              <Badge variant="secondary">{MATCH_TYPE_LABELS[match.match_type]}</Badge>
            </TableCell>
            <TableCell className="px-4 py-3">
              <div className="flex flex-col gap-0.5">
                <Link to={`/productos/${match.product.id}`} className="font-medium hover:underline">
                  {match.product.name}
                </Link>
                <span className="font-mono text-xs text-muted-foreground">{match.product.sku}</span>
              </div>
            </TableCell>
            <TableCell className="hidden px-4 py-3 md:table-cell">
              {match.product.customer_name}
            </TableCell>
            <TableCell className="px-4 py-3">
              <MatchDetail match={match} />
            </TableCell>
            <TableCell className="hidden px-4 py-3 sm:table-cell">
              <ActiveBadge active={match.product.is_active} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/**
 * Búsqueda por código pensada para lectores de código de barras: el lector "tipea" el código y
 * envía Enter. Tras cada escaneo el campo se limpia y vuelve a tomar el foco.
 */
export function LookupPage() {
  const scope = useCustomerScope()
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const [customerId, setCustomerId] = useState("")
  const [text, setText] = useState("")
  const [history, setHistory] = useState<string[]>([])
  const inputRef = useRef<HTMLInputElement>(null)
  const lookup = useLookup()

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const code = normalizeScan(text)
    setText("")
    inputRef.current?.focus()
    if (!code) return
    setHistory((previous) => [code, ...previous.filter((item) => item !== code)].slice(0, 8))
    lookup.mutate({ code, customerId: customerId || undefined })
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Buscar por código"
        description="Escaneá o escribí un código de barras, QR, SKU, código interno, lote o número de serie."
      />

      <Card>
        <CardContent>
          <form
            onSubmit={submit}
            className="flex flex-col gap-3 sm:flex-row sm:items-center"
            role="search"
          >
            <div className="relative w-full">
              <ScanBarcode
                className="pointer-events-none absolute top-1/2 left-3 size-5 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <label htmlFor="scan-input" className="sr-only">
                Código a buscar
              </label>
              <Input
                id="scan-input"
                ref={inputRef}
                value={text}
                onChange={(event) => setText(event.target.value)}
                autoFocus
                autoComplete="off"
                autoCorrect="off"
                autoCapitalize="off"
                spellCheck={false}
                placeholder="Escaneá un código y presioná Enter…"
                className="h-12 pl-11 font-mono text-base md:text-base"
              />
            </div>
            {scope.canChooseCustomer && (
              <FilterSelect
                label="Limitar a un cliente"
                allLabel="Todos los clientes"
                value={customerId}
                options={customers.options}
                onChange={(value) => {
                  setCustomerId(value)
                  inputRef.current?.focus()
                }}
                className="sm:w-56"
              />
            )}
          </form>
          {history.length > 0 && (
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span>Últimos escaneos:</span>
              {history.map((code) => (
                <button
                  key={code}
                  type="button"
                  className="rounded-sm border px-1.5 py-0.5 font-mono hover:bg-muted"
                  onClick={() => {
                    lookup.mutate({ code, customerId: customerId || undefined })
                    inputRef.current?.focus()
                  }}
                >
                  {code}
                </button>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card className="gap-0 py-0">
        <CardHeader className="border-b px-4 py-4 [.border-b]:pb-4">
          <CardTitle className="text-base">Resultado</CardTitle>
          <CardDescription aria-live="polite">
            {lookup.isPending
              ? "Buscando…"
              : lookup.data
                ? `Código: ${lookup.data.code} · ${lookup.data.matches.length} coincidencia(s)`
                : "Esperando un escaneo."}
          </CardDescription>
        </CardHeader>
        <CardContent className="px-0">
          {lookup.isPending ? (
            <div
              role="status"
              className="flex items-center gap-2 p-6 text-sm text-muted-foreground"
            >
              <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
              Buscando coincidencias…
            </div>
          ) : lookup.isError ? (
            <div className="p-4">
              <QueryError title="No se pudo buscar el código." error={lookup.error} />
            </div>
          ) : lookup.data ? (
            <Results result={lookup.data} />
          ) : (
            <EmptyState
              icon={ScanBarcode}
              title="Escaneá un código para ver a qué producto corresponde."
              description="El campo queda listo para el siguiente escaneo después de cada búsqueda."
            />
          )}
        </CardContent>
      </Card>
    </div>
  )
}
