import { Link } from "react-router"

import { cn } from "@/lib/utils"
import { formatDateTime } from "@/lib/format"
import { entityPath, eventLabel } from "@/lib/notification-labels"
import { Button } from "@/components/ui/button"
import type { AppNotification } from "@/types/notifications"

interface NotificationItemProps {
  notification: AppNotification
  onMarkRead: (id: string) => void
  /** Se llama al abrir la entidad (p. ej. para cerrar el popover). */
  onNavigate?: () => void
  disabled?: boolean
}

/** Fila de una notificación: título, texto, fecha, acceso a la entidad y marcar leída. */
export function NotificationItem({
  notification,
  onMarkRead,
  onNavigate,
  disabled,
}: NotificationItemProps) {
  const unread = notification.read_at === null
  const path = entityPath(notification.entity_type, notification.entity_id)
  const open = () => {
    if (unread) onMarkRead(notification.id)
    onNavigate?.()
  }
  return (
    <li
      data-testid={`notification-item-${notification.id}`}
      data-unread={unread}
      className={cn("flex flex-col gap-1 px-4 py-3 text-sm", unread && "bg-muted/40")}
    >
      <div className="flex items-start justify-between gap-2">
        <span className={cn("min-w-0", unread ? "font-semibold" : "font-medium")}>
          {unread && (
            <span
              className="mr-2 inline-block size-2 rounded-full bg-primary align-middle"
              aria-label="No leída"
            />
          )}
          {notification.title}
        </span>
        <span className="shrink-0 text-xs text-muted-foreground">
          {formatDateTime(notification.created_at)}
        </span>
      </div>
      <span className="text-xs text-muted-foreground">{eventLabel(notification.event_type)}</span>
      {notification.body && <p className="text-muted-foreground">{notification.body}</p>}
      <div className="flex gap-2 pt-1">
        {path && (
          <Button size="xs" variant="outline" asChild>
            <Link to={path} onClick={open}>
              Ver detalle
            </Link>
          </Button>
        )}
        {unread && (
          <Button
            size="xs"
            variant="ghost"
            disabled={disabled}
            onClick={() => onMarkRead(notification.id)}
          >
            Marcar como leída
          </Button>
        )}
      </div>
    </li>
  )
}
