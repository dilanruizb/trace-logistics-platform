import { ArrowLeft, Pencil, Power, PowerOff } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Can } from "@/features/auth/can"
import { ContactsSection } from "@/features/customers/contacts-section"
import { CustomerFormDialog } from "@/features/customers/customer-form-dialog"
import { customerStatusRequest } from "@/features/customers/customer-status"
import { useCustomer, useSetCustomerActive } from "@/features/customers/use-customers"

export function CustomerDetailPage() {
  const { customerId = "" } = useParams()
  const { data: customer, error, isPending, isError, isFetching, refetch } = useCustomer(customerId)
  const setActive = useSetCustomerActive()
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/clientes">
        <ArrowLeft aria-hidden="true" />
        Clientes
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando cliente…
        </span>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    )
  }

  if (isError) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <QueryError
          title="No se pudo cargar el cliente."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{customer.business_name}</h1>
            <ActiveBadge active={customer.is_active} />
          </div>
          <p className="text-sm text-muted-foreground">
            {customer.trade_name ? `${customer.trade_name} · ` : ""}
            <span className="font-mono">{customer.tax_identifier}</span>
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Can permission="customers.update">
            <Button variant="outline" onClick={() => setEditing(true)}>
              <Pencil aria-hidden="true" />
              Editar
            </Button>
          </Can>
          <Can permission="customers.disable">
            <Button
              variant={customer.is_active ? "outline" : "default"}
              onClick={() => setConfirm(customerStatusRequest(customer, setActive.mutateAsync))}
            >
              {customer.is_active ? <PowerOff aria-hidden="true" /> : <Power aria-hidden="true" />}
              {customer.is_active ? "Desactivar" : "Reactivar"}
            </Button>
          </Can>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos del cliente</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Razón social", value: customer.business_name },
                { label: "Nombre comercial", value: customer.trade_name },
                { label: "Identificación fiscal", value: customer.tax_identifier },
                { label: "Email", value: customer.email },
                { label: "Teléfono", value: customer.phone },
                { label: "Dirección", value: customer.address },
                { label: "Localidad", value: customer.city },
                { label: "Provincia", value: customer.province },
                { label: "País", value: customer.country_code },
                { label: "Observaciones", value: customer.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={customer} />
      </div>

      <ContactsSection customerId={customer.id} />

      <CustomerFormDialog open={editing} onOpenChange={setEditing} customer={customer} />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
