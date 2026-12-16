import { Contact, MoreHorizontal, Pencil, Plus, Power, PowerOff, Star } from "lucide-react"
import { useState } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useAuth } from "@/features/auth/auth-context"
import { ContactFormDialog } from "@/features/customers/contact-form-dialog"
import { useCustomerContacts, useSaveContact } from "@/features/customers/use-customers"
import type { CustomerContact } from "@/types/customers"

/** Contactos del cliente: alta, edición, principal y activar/desactivar. */
export function ContactsSection({ customerId }: { customerId: string }) {
  const { hasPermission } = useAuth()
  const canManage = hasPermission("customers.update")
  const { data, error, isPending, isError, isFetching, refetch } = useCustomerContacts(customerId)
  const save = useSaveContact(customerId)
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<CustomerContact | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  const contacts = data ?? []

  const askToggle = (contact: CustomerContact) => {
    const activate = !contact.is_active
    setConfirm({
      title: activate
        ? `¿Reactivar a ${contact.full_name}?`
        : `¿Desactivar a ${contact.full_name}?`,
      description: activate
        ? "El contacto volverá a figurar como activo."
        : "El contacto quedará inactivo. Se conserva su historial.",
      confirmLabel: activate ? "Reactivar" : "Desactivar",
      destructive: !activate,
      onConfirm: () => save.mutateAsync({ contactId: contact.id, body: { is_active: activate } }),
    })
  }

  const askPrimary = (contact: CustomerContact) =>
    setConfirm({
      title: `¿Marcar a ${contact.full_name} como contacto principal?`,
      description: "El contacto principal actual dejará de serlo.",
      confirmLabel: "Marcar como principal",
      onConfirm: () => save.mutateAsync({ contactId: contact.id, body: { is_primary: true } }),
    })

  return (
    <Card className="gap-0 py-0">
      <CardHeader className="border-b px-4 py-4 [.border-b]:pb-4">
        <CardTitle className="text-base">Contactos</CardTitle>
        <CardDescription>Personas de contacto del cliente.</CardDescription>
        {canManage && (
          <CardAction>
            <Button size="sm" onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo contacto
            </Button>
          </CardAction>
        )}
      </CardHeader>
      <CardContent className="px-0">
        {isError ? (
          <div className="p-4">
            <QueryError
              title="No se pudieron cargar los contactos."
              error={error}
              onRetry={() => void refetch()}
              retrying={isFetching}
            />
          </div>
        ) : !isPending && contacts.length === 0 ? (
          <EmptyState icon={Contact} title="El cliente no tiene contactos registrados." />
        ) : (
          <Table aria-label="Contactos" aria-busy={isPending}>
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Nombre</TableHead>
                <TableHead className="hidden px-4 md:table-cell">Email / teléfono</TableHead>
                <TableHead className="px-4">Estado</TableHead>
                <TableHead className="px-4">
                  <span className="sr-only">Acciones</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {isPending ? (
                <TableSkeletonRows columns={4} rows={2} />
              ) : (
                contacts.map((contact) => (
                  <TableRow key={contact.id}>
                    <TableCell className="px-4 py-3">
                      <div className="flex flex-col gap-0.5">
                        <span className="flex items-center gap-2 font-medium">
                          {contact.full_name}
                          {contact.is_primary && <ToneBadge tone="info">Principal</ToneBadge>}
                        </span>
                        {contact.position && (
                          <span className="text-xs text-muted-foreground">{contact.position}</span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 md:table-cell">
                      <div className="flex flex-col gap-0.5">
                        <span>{contact.email ?? "—"}</span>
                        {contact.phone && (
                          <span className="text-xs text-muted-foreground">{contact.phone}</span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      <ActiveBadge active={contact.is_active} />
                    </TableCell>
                    <TableCell className="px-4 py-3 text-right">
                      {canManage && (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              aria-label={`Acciones para ${contact.full_name}`}
                            >
                              <MoreHorizontal aria-hidden="true" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem onSelect={() => setEditing(contact)}>
                              <Pencil aria-hidden="true" />
                              Editar
                            </DropdownMenuItem>
                            {!contact.is_primary && contact.is_active && (
                              <DropdownMenuItem onSelect={() => askPrimary(contact)}>
                                <Star aria-hidden="true" />
                                Marcar como principal
                              </DropdownMenuItem>
                            )}
                            <DropdownMenuItem
                              variant={contact.is_active ? "destructive" : "default"}
                              onSelect={() => askToggle(contact)}
                            >
                              {contact.is_active ? (
                                <PowerOff aria-hidden="true" />
                              ) : (
                                <Power aria-hidden="true" />
                              )}
                              {contact.is_active ? "Desactivar" : "Reactivar"}
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      )}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        )}
      </CardContent>

      <ContactFormDialog customerId={customerId} open={creating} onOpenChange={setCreating} />
      <ContactFormDialog
        customerId={customerId}
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        contact={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </Card>
  )
}
