import { zodResolver } from "@hookform/resolvers/zod"
import { ArrowLeft, LoaderCircle, Plus, Trash2 } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useFieldArray, useForm, useWatch } from "react-hook-form"
import { Link, useNavigate } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import {
  FieldMessage,
  FormErrorAlert,
  SelectField,
  TextField,
  TextareaField,
} from "@/components/form-fields"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Form } from "@/components/ui/form"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { balanceRequiresInteger } from "@/features/inventory/operation-schema"
import { useBalances } from "@/features/inventory/use-inventory"
import { useLocationOptions } from "@/features/locations/use-locations"
import {
  toTransferBody,
  TRANSFER_CODE_FIELDS,
  TRANSFER_FIELDS,
  transferSchema,
  type TransferFormInput,
  type TransferFormValues,
} from "@/features/transfers/transfer-schema"
import { useCreateTransfer } from "@/features/transfers/use-transfers"
import { useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { applyApiErrors } from "@/lib/form-errors"
import { formatQuantity } from "@/lib/quantity"
import type { InventoryBalance } from "@/types/inventory"

const BALANCES_PAGE_SIZE = 10

/** Alta de una transferencia entre depósitos: despacha saldos disponibles del origen. */
export function TransferFormPage() {
  const navigate = useNavigate()
  const scope = useCustomerScope()
  const [formError, setFormError] = useState<string | null>(null)
  const [q, setQ] = useState("")
  // Página de saldos, asociada al cliente y origen elegidos (al cambiarlos vuelve a la 1).
  const [pageState, setPageState] = useState({ key: "", page: 1 })
  const schema = useMemo(() => transferSchema(!scope.isExternal), [scope.isExternal])
  const form = useForm<TransferFormInput, unknown, TransferFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      customer_id: "",
      from_warehouse_id: "",
      to_warehouse_id: "",
      to_location_id: "",
      notes: "",
      lines: [],
    },
  })
  const lines = useFieldArray({ control: form.control, name: "lines" })
  const [customerId, fromWarehouse, toWarehouse] = useWatch({
    control: form.control,
    name: ["customer_id", "from_warehouse_id", "to_warehouse_id"],
  })
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer, onlyActive: true })
  const warehouses = useWarehouseOptions({ onlyActive: true })
  const destinations = useLocationOptions({
    warehouseId: toWarehouse || undefined,
    storableOnly: true,
    onlyOperable: true,
  })
  const ready = customerId !== "" && fromWarehouse !== ""
  const pageKey = `${customerId}|${fromWarehouse}|${q}`
  const balancePage = pageState.key === pageKey ? pageState.page : 1
  const setBalancePage = (page: number) => setPageState({ key: pageKey, page })
  const balances = useBalances(
    {
      page: balancePage,
      page_size: BALANCES_PAGE_SIZE,
      customer_id: customerId || undefined,
      warehouse_id: fromWarehouse || undefined,
      stock_status: "AVAILABLE",
      q: q || undefined,
    },
    { enabled: ready }
  )
  const create = useCreateTransfer()

  // Cambiar el cliente o el origen invalida los saldos elegidos.
  useEffect(() => {
    form.setValue("lines", [])
  }, [form, customerId, fromWarehouse])
  useEffect(() => {
    form.setValue("to_location_id", "")
  }, [form, toWarehouse])

  const chosen = new Set(lines.fields.map((line) => line.balance_id))
  const addBalance = (balance: InventoryBalance) => {
    lines.append({
      balance_id: balance.id,
      product_id: balance.product_id,
      lot_id: balance.lot_id,
      serial_id: balance.serial_id,
      from_location_id: balance.location_id,
      label: `${balance.product_sku} — ${balance.product_name} · ${balance.location_code}${
        balance.lot_code ? ` · Lote ${balance.lot_code}` : ""
      }${balance.serial_number ? ` · Serie ${balance.serial_number}` : ""}`,
      max: balance.available_quantity,
      integer: balanceRequiresInteger(balance),
      quantity: balance.serial_id ? "1" : "",
    })
  }

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const transfer = await create.mutateAsync(toTransferBody(values, !scope.isExternal))
      void navigate(`/transferencias/${transfer.id}`)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: TRANSFER_FIELDS,
          codeFields: TRANSFER_CODE_FIELDS,
        })
      )
    }
  })

  const items = balances.data?.items ?? []
  const destinationWarehouses = warehouses.options.filter(
    (option) => option.value !== fromWarehouse
  )

  return (
    <div className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link to="/transferencias">
          <ArrowLeft aria-hidden="true" />
          Transferencias
        </Link>
      </Button>
      <PageHeader
        title="Nueva transferencia"
        description="Despacha existencia disponible a otro depósito: queda en tránsito hasta que se recibe."
      />
      <Form {...form}>
        <form
          noValidate
          onSubmit={onSubmit}
          className="flex flex-col gap-6"
          aria-label="Transferencia"
        >
          <FormErrorAlert message={formError} title="No se pudo despachar la transferencia" />
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Origen y destino</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <SelectField
                control={form.control}
                name="customer_id"
                label="Cliente"
                required
                className="sm:col-span-2"
                placeholder={customers.isLoading ? "Cargando clientes…" : "Elegí un cliente"}
                options={customers.options}
              />
              <SelectField
                control={form.control}
                name="from_warehouse_id"
                label="Depósito de origen"
                required
                placeholder={warehouses.isLoading ? "Cargando depósitos…" : "Elegí el origen"}
                options={warehouses.options}
              />
              <SelectField
                control={form.control}
                name="to_warehouse_id"
                label="Depósito de destino"
                required
                placeholder="Elegí el destino"
                options={destinationWarehouses}
              />
              <SelectField
                control={form.control}
                name="to_location_id"
                label="Ubicación de destino"
                required
                disabled={!toWarehouse}
                placeholder={
                  destinations.isLoading ? "Cargando ubicaciones…" : "Elegí la ubicación"
                }
                options={destinations.options}
              />
              <TextareaField
                control={form.control}
                name="notes"
                label="Observaciones"
                rows={2}
                className="sm:col-span-2"
              />
            </CardContent>
          </Card>

          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Saldos disponibles en el origen</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3 px-0">
              {!ready ? (
                <p className="px-6 text-sm text-muted-foreground">
                  Elegí el cliente y el depósito de origen para ver sus saldos disponibles.
                </p>
              ) : (
                <>
                  <div className="px-4">
                    <SearchInput
                      label="Buscar saldos"
                      placeholder="SKU o nombre del producto…"
                      value={q}
                      onSearch={setQ}
                    />
                  </div>
                  {balances.isError ? (
                    <div className="px-4">
                      <QueryError
                        title="No se pudieron cargar los saldos."
                        error={balances.error}
                        onRetry={() => void balances.refetch()}
                        retrying={balances.isFetching}
                      />
                    </div>
                  ) : !balances.isPending && items.length === 0 ? (
                    <EmptyState title="No hay saldos disponibles para transferir." />
                  ) : (
                    <Table aria-label="Saldos disponibles">
                      <TableHeader className="bg-muted/40">
                        <TableRow className="hover:bg-transparent">
                          <TableHead className="px-4">Producto</TableHead>
                          <TableHead className="px-4">Ubicación</TableHead>
                          <TableHead className="px-4 text-right">Disponible</TableHead>
                          <TableHead className="px-4">
                            <span className="sr-only">Acciones</span>
                          </TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {balances.isPending ? (
                          <TableSkeletonRows columns={4} rows={3} />
                        ) : (
                          items.map((balance) => (
                            <TableRow key={balance.id}>
                              <TableCell className="px-4 py-2">
                                <div className="flex flex-col gap-0.5">
                                  <span className="max-w-64 truncate">{balance.product_name}</span>
                                  <span className="font-mono text-xs text-muted-foreground">
                                    {balance.product_sku}
                                    {balance.lot_code && ` · Lote ${balance.lot_code}`}
                                    {balance.serial_number && ` · Serie ${balance.serial_number}`}
                                  </span>
                                </div>
                              </TableCell>
                              <TableCell className="px-4 py-2 font-mono text-sm">
                                {balance.location_code}
                              </TableCell>
                              <TableCell className="px-4 py-2 text-right tabular-nums">
                                {formatQuantity(balance.available_quantity)}
                              </TableCell>
                              <TableCell className="px-4 py-2 text-right">
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={
                                    chosen.has(balance.id) ||
                                    Number(balance.available_quantity) <= 0
                                  }
                                  onClick={() => addBalance(balance)}
                                  aria-label={`Agregar ${balance.product_sku} de ${balance.location_code}`}
                                >
                                  <Plus aria-hidden="true" />
                                  Agregar
                                </Button>
                              </TableCell>
                            </TableRow>
                          ))
                        )}
                      </TableBody>
                    </Table>
                  )}
                  {balances.data && balances.data.total > BALANCES_PAGE_SIZE && (
                    <div className="px-4">
                      <PaginationBar
                        page={balances.data.page}
                        pages={balances.data.pages}
                        pageSize={balances.data.page_size}
                        total={balances.data.total}
                        onPageChange={setBalancePage}
                        disabled={balances.isFetching}
                      />
                    </div>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">A transferir</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <FieldMessage control={form.control} name="lines" />
              {lines.fields.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  Agregá saldos desde la tabla de disponibles.
                </p>
              ) : (
                lines.fields.map((line, index) => (
                  <div
                    key={line.id}
                    className="grid items-start gap-3 rounded-md border p-3 sm:grid-cols-[minmax(0,1fr)_12rem_auto]"
                  >
                    <div className="flex flex-col gap-0.5 pt-1 text-sm">
                      <span>{line.label}</span>
                      <span className="text-xs text-muted-foreground">
                        Disponible: {formatQuantity(line.max)}
                      </span>
                    </div>
                    <TextField
                      control={form.control}
                      name={`lines.${index}.quantity`}
                      label="Cantidad"
                      required
                      inputMode="decimal"
                      readOnly={line.serial_id !== null}
                    />
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      className="sm:mt-6"
                      aria-label={`Quitar ${line.label}`}
                      onClick={() => lines.remove(index)}
                    >
                      <Trash2 aria-hidden="true" />
                    </Button>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" asChild>
              <Link to="/transferencias">Cancelar</Link>
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
              Despachar transferencia
            </Button>
          </div>
        </form>
      </Form>
    </div>
  )
}
