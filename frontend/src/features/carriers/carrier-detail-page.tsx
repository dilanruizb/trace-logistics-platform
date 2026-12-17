import { ArrowLeft, Pencil, Plus, Power, PowerOff, Star, Trash2 } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { CarrierFormDialog } from "@/features/carriers/carrier-form-dialog"
import { ContactFormDialog, ServiceFormDialog } from "@/features/carriers/carrier-sub-dialogs"
import { CoverageChecker } from "@/features/carriers/coverage-checker"
import { CoverageEditor } from "@/features/carriers/coverage-editor"
import {
  useCarrier,
  useCarrierAccess,
  useRemoveCarrierContact,
  useSaveCarrierService,
  useSetCarrierActive,
} from "@/features/carriers/use-carriers"
import { INTEGRATION_LABELS, SERVICE_TYPE_LABELS, formatWeight } from "@/lib/shipment-labels"
import type { Carrier, CarrierContact, CarrierService } from "@/types/shipments"

function ServicesTab({
  carrier,
  canManage,
  onCreate,
  onEdit,
  onToggle,
}: {
  carrier: Carrier
  canManage: boolean
  onCreate: () => void
  onEdit: (service: CarrierService) => void
  onToggle: (service: CarrierService) => void
}) {
  return (
    <div className="flex flex-col gap-4">
      {canManage && (
        <Button className="w-fit" onClick={onCreate}>
          <Plus aria-hidden="true" />
          Nuevo servicio
        </Button>
      )}
      {carrier.services.length === 0 ? (
        <EmptyState title="El transportista todavía no tiene servicios." />
      ) : (
        <Table aria-label="Servicios">
          <TableHeader className="bg-muted/40">
            <TableRow className="hover:bg-transparent">
              <TableHead className="px-4">Servicio</TableHead>
              <TableHead className="hidden px-4 sm:table-cell">Tipo</TableHead>
              <TableHead className="hidden px-4 text-right md:table-cell">Peso máx.</TableHead>
              <TableHead className="hidden px-4 text-right md:table-cell">Paquetes máx.</TableHead>
              <TableHead className="px-4">Estado</TableHead>
              {canManage && (
                <TableHead className="px-4">
                  <span className="sr-only">Acciones</span>
                </TableHead>
              )}
            </TableRow>
          </TableHeader>
          <TableBody>
            {carrier.services.map((service) => (
              <TableRow key={service.id}>
                <TableCell className="px-4 py-3">
                  <div className="flex flex-col gap-0.5">
                    <span className="font-medium">{service.name}</span>
                    <span className="font-mono text-xs text-muted-foreground">{service.code}</span>
                  </div>
                </TableCell>
                <TableCell className="hidden px-4 py-3 sm:table-cell">
                  {SERVICE_TYPE_LABELS[service.service_type]}
                </TableCell>
                <TableCell className="hidden px-4 py-3 text-right tabular-nums md:table-cell">
                  {service.max_weight_kg ? formatWeight(service.max_weight_kg) : "Sin límite"}
                </TableCell>
                <TableCell className="hidden px-4 py-3 text-right tabular-nums md:table-cell">
                  {service.max_packages ?? "Sin límite"}
                </TableCell>
                <TableCell className="px-4 py-3">
                  <ActiveBadge active={service.is_active} />
                </TableCell>
                {canManage && (
                  <TableCell className="px-4 py-3">
                    <div className="flex justify-end gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onEdit(service)}
                        aria-label={`Editar servicio ${service.name}`}
                      >
                        <Pencil aria-hidden="true" />
                        Editar
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onToggle(service)}
                        aria-label={`${service.is_active ? "Desactivar" : "Activar"} servicio ${service.name}`}
                      >
                        {service.is_active ? (
                          <PowerOff aria-hidden="true" />
                        ) : (
                          <Power aria-hidden="true" />
                        )}
                        {service.is_active ? "Desactivar" : "Activar"}
                      </Button>
                    </div>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}

function ContactsTab({
  carrier,
  canManage,
  onCreate,
  onEdit,
  onRemove,
}: {
  carrier: Carrier
  canManage: boolean
  onCreate: () => void
  onEdit: (contact: CarrierContact) => void
  onRemove: (contact: CarrierContact) => void
}) {
  return (
    <div className="flex flex-col gap-4">
      {canManage && (
        <Button className="w-fit" onClick={onCreate}>
          <Plus aria-hidden="true" />
          Nuevo contacto
        </Button>
      )}
      {carrier.contacts.length === 0 ? (
        <EmptyState title="El transportista todavía no tiene contactos." />
      ) : (
        <ul className="flex flex-col divide-y rounded-md border" aria-label="Contactos">
          {carrier.contacts.map((contact) => (
            <li
              key={contact.id}
              className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
            >
              <div className="flex min-w-0 flex-col gap-0.5">
                <span className="flex items-center gap-2 font-medium">
                  {contact.name}
                  {contact.is_primary && (
                    <Badge variant="secondary" className="gap-1 font-normal">
                      <Star className="size-3" aria-hidden="true" />
                      Principal
                    </Badge>
                  )}
                </span>
                <span className="text-xs text-muted-foreground">
                  {[contact.role, contact.email, contact.phone].filter(Boolean).join(" · ") || "—"}
                </span>
              </div>
              {canManage && (
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => onEdit(contact)}
                    aria-label={`Editar contacto ${contact.name}`}
                  >
                    <Pencil aria-hidden="true" />
                    Editar
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => onRemove(contact)}
                    aria-label={`Quitar contacto ${contact.name}`}
                  >
                    <Trash2 aria-hidden="true" />
                    Quitar
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function CarrierDetailPage() {
  const { carrierId = "" } = useParams()
  const access = useCarrierAccess()
  const { data: carrier, error, isPending, isError, isFetching, refetch } = useCarrier(carrierId)
  const setActive = useSetCarrierActive()
  const saveService = useSaveCarrierService(carrierId)
  const removeContact = useRemoveCarrierContact(carrierId)
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [serviceDialog, setServiceDialog] = useState<{ service?: CarrierService } | null>(null)
  const [contactDialog, setContactDialog] = useState<{ contact?: CarrierContact } | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/transportistas">
        <ArrowLeft aria-hidden="true" />
        Transportistas
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando transportista…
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
          title="No se pudo cargar el transportista."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const activate = !carrier.is_active
  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{carrier.name}</h1>
            <ActiveBadge active={carrier.is_active} />
          </div>
          <p className="font-mono text-sm text-muted-foreground">{carrier.code}</p>
        </div>
        {access.canManage && (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <Button variant="outline" onClick={() => setEditing(true)}>
              <Pencil aria-hidden="true" />
              Editar
            </Button>
            <Button
              variant="outline"
              onClick={() =>
                setConfirm({
                  title: activate ? `¿Activar ${carrier.code}?` : `¿Desactivar ${carrier.code}?`,
                  description: activate
                    ? "El transportista vuelve a admitir envíos nuevos."
                    : "No admitirá envíos nuevos. No se puede desactivar si tiene envíos despachados, en tránsito o en reparto.",
                  confirmLabel: activate ? "Activar" : "Desactivar",
                  destructive: !activate,
                  onConfirm: () => setActive.mutateAsync({ id: carrier.id, active: activate }),
                })
              }
            >
              {activate ? <Power aria-hidden="true" /> : <PowerOff aria-hidden="true" />}
              {activate ? "Activar" : "Desactivar"}
            </Button>
          </div>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos comerciales</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Razón social", value: carrier.name },
                { label: "Nombre comercial", value: carrier.trade_name },
                { label: "CUIT / identificación fiscal", value: carrier.tax_id },
                { label: "Email", value: carrier.email },
                { label: "Teléfono", value: carrier.phone },
                { label: "Sitio web", value: carrier.website },
                {
                  label: "Dirección",
                  value:
                    [carrier.address, carrier.city, carrier.province, carrier.country_code]
                      .filter(Boolean)
                      .join(", ") || null,
                },
                { label: "Integración", value: INTEGRATION_LABELS[carrier.integration_type] },
                {
                  label: "URL de seguimiento",
                  value: carrier.tracking_url_template ? (
                    <span className="font-mono text-xs">{carrier.tracking_url_template}</span>
                  ) : null,
                  wide: true,
                },
                { label: "Observaciones", value: carrier.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={carrier} />
      </div>

      <Tabs defaultValue="services">
        <TabsList aria-label="Secciones del transportista">
          <TabsTrigger value="services">Servicios ({carrier.services.length})</TabsTrigger>
          <TabsTrigger value="contacts">Contactos ({carrier.contacts.length})</TabsTrigger>
          <TabsTrigger value="coverage">Cobertura ({carrier.coverage.length})</TabsTrigger>
          <TabsTrigger value="users">Usuarios ({carrier.users_count})</TabsTrigger>
        </TabsList>
        <TabsContent value="services" className="pt-4">
          <ServicesTab
            carrier={carrier}
            canManage={access.canManage}
            onCreate={() => setServiceDialog({})}
            onEdit={(service) => setServiceDialog({ service })}
            onToggle={(service) =>
              setConfirm({
                title: service.is_active
                  ? `¿Desactivar el servicio ${service.name}?`
                  : `¿Activar el servicio ${service.name}?`,
                description: service.is_active
                  ? "No se podrá elegir en envíos nuevos."
                  : "Vuelve a poder elegirse en envíos nuevos.",
                confirmLabel: service.is_active ? "Desactivar" : "Activar",
                destructive: service.is_active,
                onConfirm: () =>
                  saveService.mutateAsync({
                    serviceId: service.id,
                    body: { is_active: !service.is_active },
                  }),
              })
            }
          />
        </TabsContent>
        <TabsContent value="contacts" className="pt-4">
          <ContactsTab
            carrier={carrier}
            canManage={access.canManage}
            onCreate={() => setContactDialog({})}
            onEdit={(contact) => setContactDialog({ contact })}
            onRemove={(contact) =>
              setConfirm({
                title: `¿Quitar a ${contact.name}?`,
                description: "El contacto deja de figurar en el transportista.",
                confirmLabel: "Quitar contacto",
                destructive: true,
                onConfirm: () => removeContact.mutateAsync(contact.id),
              })
            }
          />
        </TabsContent>
        <TabsContent value="coverage" className="flex flex-col gap-6 pt-4">
          <CoverageEditor
            key={JSON.stringify(carrier.coverage)}
            carrier={carrier}
            canManage={access.canManage}
          />
          <CoverageChecker carrier={carrier} />
        </TabsContent>
        <TabsContent value="users" className="pt-4">
          <p className="text-sm">
            {carrier.users_count === 0
              ? "El transportista no tiene usuarios."
              : carrier.users_count === 1
                ? "El transportista tiene 1 usuario."
                : `El transportista tiene ${carrier.users_count} usuarios.`}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            Los usuarios de transportista tienen el rol Transportista: ven los envíos asignados y
            registran su seguimiento.
          </p>
        </TabsContent>
      </Tabs>

      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <CarrierFormDialog open={editing} onOpenChange={setEditing} carrier={carrier} />
      <ServiceFormDialog
        carrier={carrier}
        service={serviceDialog?.service}
        open={serviceDialog !== null}
        onOpenChange={(open) => !open && setServiceDialog(null)}
      />
      <ContactFormDialog
        carrier={carrier}
        contact={contactDialog?.contact}
        open={contactDialog !== null}
        onOpenChange={(open) => !open && setContactDialog(null)}
      />
    </div>
  )
}
