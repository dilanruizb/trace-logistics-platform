import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  getNotificationPreferences,
  getUnreadCount,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  saveNotificationPreferences,
} from "@/services/notifications"
import type { NotificationListParams, NotificationPreferences } from "@/types/notifications"

export const notificationsKeys = {
  all: ["notifications"] as const,
  list: (params: NotificationListParams) => ["notifications", "list", params] as const,
  unread: ["notifications", "unread-count"] as const,
  preferences: ["notification-preferences"] as const,
}

/** Intervalo de sondeo del contador de no leídas. */
export const UNREAD_POLL_MS = 60_000

export function useUnreadCount(enabled = true) {
  return useQuery({
    queryKey: notificationsKeys.unread,
    queryFn: ({ signal }) => getUnreadCount({ signal }),
    refetchInterval: UNREAD_POLL_MS,
    enabled,
  })
}

export function useNotifications(
  params: NotificationListParams,
  options: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: notificationsKeys.list(params),
    queryFn: ({ signal }) => listNotifications(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useMarkNotificationRead() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => markNotificationRead(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: notificationsKeys.all }),
  })
}

export function useMarkAllNotificationsRead() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => markAllNotificationsRead(),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: notificationsKeys.all }),
  })
}

export function useNotificationPreferences() {
  return useQuery({
    queryKey: notificationsKeys.preferences,
    queryFn: ({ signal }) => getNotificationPreferences({ signal }),
  })
}

export function useSaveNotificationPreferences() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: NotificationPreferences) => saveNotificationPreferences(body),
    onSuccess: (data) => queryClient.setQueryData(notificationsKeys.preferences, data),
  })
}
