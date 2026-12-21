import { BellOff, CheckCheck, Settings } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { ToggleFilter } from "@/components/toggle-filter"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { NotificationItem } from "@/features/notifications/notification-item"
import {
  useMarkAllNotificationsRead,
  useMarkNotificationRead,
  useNotifications,
  useUnreadCount,
} from "@/features/notifications/use-notifications"
import { describeApiError } from "@/lib/api-errors"

const PAGE_SIZE = 20

/** `/notificaciones`: lista paginada de las notificaciones propias. */
export function NotificationsPage() {
  const [page, setPage] = useState(1)
  const [unreadOnly, setUnreadOnly] = useState(false)
  const list = useNotifications({
    page,
    page_size: PAGE_SIZE,
    unread_only: unreadOnly || undefined,
  })
  const unread = useUnreadCount()
  const markRead = useMarkNotificationRead()
  const markAll = useMarkAllNotificationsRead()
  const count = unread.data?.unread ?? 0

  return (
    <div data-testid="notifications-page" className="flex flex-col gap-6">
      <PageHeader
        title="Notificaciones"
        description="Avisos de los eventos de tus operaciones."
        actions={
          <>
            <Button variant="outline" asChild>
              <Link to="/notificaciones/preferencias">
                <Settings aria-hidden="true" />
                Preferencias
              </Link>
            </Button>
            <Button
              variant="outline"
              disabled={count === 0 || markAll.isPending}
              onClick={() => markAll.mutate()}
            >
              <CheckCheck aria-hidden="true" />
              Marcar todas como leídas
            </Button>
          </>
        }
      />
      {markAll.isError && (
        <p role="alert" className="text-sm text-destructive">
          {describeApiError(markAll.error)}
        </p>
      )}
      {markRead.isError && (
        <p role="alert" className="text-sm text-destructive">
          {describeApiError(markRead.error)}
        </p>
      )}
      <Card className="gap-0 py-0">
        <div className="border-b px-4 py-4">
          <ToggleFilter
            label="Solo no leídas"
            checked={unreadOnly}
            onChange={(checked) => {
              setUnreadOnly(checked)
              setPage(1)
            }}
          />
        </div>
        {list.isError ? (
          <div className="p-4">
            <QueryError
              title="No se pudieron cargar las notificaciones."
              error={list.error}
              onRetry={() => void list.refetch()}
              retrying={list.isFetching}
            />
          </div>
        ) : list.isPending ? (
          <div className="flex flex-col gap-4 p-4">
            {Array.from({ length: 5 }, (_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : list.data.items.length === 0 ? (
          <EmptyState
            icon={BellOff}
            title={unreadOnly ? "No tenés notificaciones sin leer." : "No tenés notificaciones."}
          />
        ) : (
          <ul className="divide-y">
            {list.data.items.map((item) => (
              <NotificationItem
                key={item.id}
                notification={item}
                onMarkRead={(id) => markRead.mutate(id)}
                disabled={markRead.isPending}
              />
            ))}
          </ul>
        )}
      </Card>
      {list.data && list.data.total > 0 && (
        <PaginationBar
          page={list.data.page}
          pages={list.data.pages}
          pageSize={list.data.page_size}
          total={list.data.total}
          onPageChange={setPage}
          disabled={list.isFetching}
        />
      )}
    </div>
  )
}
