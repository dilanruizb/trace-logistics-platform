import { ArrowLeft, LoaderCircle } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { QueryError } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Skeleton } from "@/components/ui/skeleton"
import {
  useNotificationPreferences,
  useSaveNotificationPreferences,
} from "@/features/notifications/use-notifications"
import { describeApiError } from "@/lib/api-errors"
import { CHANNEL_LABELS, eventLabel } from "@/lib/notification-labels"
import {
  NOTIFICATION_CHANNELS,
  NOTIFICATION_EVENT_TYPES,
  type NotificationChannel,
  type NotificationPreference,
} from "@/types/notifications"

const keyOf = (eventType: string, channel: NotificationChannel) => `${eventType}|${channel}`

function EmailNotice({ available }: { available: boolean | undefined }) {
  if (available !== false) return null
  return (
    <Alert variant="destructive" data-testid="email-not-configured">
      <AlertTitle>El correo electrónico no está configurado</AlertTitle>
      <AlertDescription>
        El servidor no tiene SMTP configurado: aunque actives el canal de correo, no se enviará
        ningún email. Las notificaciones en la aplicación funcionan siempre.
      </AlertDescription>
    </Alert>
  )
}

function PreferencesForm({ initial }: { initial: NotificationPreference[] }) {
  const save = useSaveNotificationPreferences()
  // Sin registro guardado rige el valor por defecto: in_app activo, email inactivo.
  const [values, setValues] = useState<Record<string, boolean>>(() => {
    const map: Record<string, boolean> = {}
    for (const event of NOTIFICATION_EVENT_TYPES) {
      for (const channel of NOTIFICATION_CHANNELS) {
        map[keyOf(event, channel)] = channel === "in_app"
      }
    }
    for (const pref of initial) map[keyOf(pref.event_type, pref.channel)] = pref.enabled
    return map
  })
  const [saved, setSaved] = useState(false)

  const submit = () => {
    setSaved(false)
    const items: NotificationPreference[] = NOTIFICATION_EVENT_TYPES.flatMap((event) =>
      NOTIFICATION_CHANNELS.map((channel) => ({
        event_type: event,
        channel,
        enabled: values[keyOf(event, channel)] ?? false,
      }))
    )
    save.mutate({ items }, { onSuccess: () => setSaved(true) })
  }

  return (
    <Card className="gap-0 py-0">
      <CardContent className="overflow-x-auto px-0">
        <table className="w-full text-sm" aria-label="Preferencias de notificación">
          <thead className="bg-muted/40 text-left">
            <tr>
              <th className="px-4 py-3 font-medium">Evento</th>
              {NOTIFICATION_CHANNELS.map((channel) => (
                <th key={channel} className="px-4 py-3 text-center font-medium">
                  {CHANNEL_LABELS[channel]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y">
            {NOTIFICATION_EVENT_TYPES.map((event) => (
              <tr key={event}>
                <td className="px-4 py-3">{eventLabel(event)}</td>
                {NOTIFICATION_CHANNELS.map((channel) => (
                  <td key={channel} className="px-4 py-3 text-center">
                    <Checkbox
                      data-testid={`preference-${event}-${channel}`}
                      checked={values[keyOf(event, channel)] === true}
                      onCheckedChange={(checked) => {
                        setSaved(false)
                        setValues((current) => ({
                          ...current,
                          [keyOf(event, channel)]: checked === true,
                        }))
                      }}
                      aria-label={`${eventLabel(event)}: ${CHANNEL_LABELS[channel]}`}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <div className="flex flex-col gap-3 border-t px-4 py-4">
          {save.isError && (
            <p role="alert" className="text-sm text-destructive">
              {describeApiError(save.error)}
            </p>
          )}
          {saved && (
            <p role="status" className="text-sm text-emerald-700 dark:text-emerald-300">
              Preferencias guardadas.
            </p>
          )}
          <div>
            <Button onClick={submit} disabled={save.isPending}>
              {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
              Guardar preferencias
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

/** `/notificaciones/preferencias`: matriz evento × canal. */
export function NotificationPreferencesPage() {
  const prefs = useNotificationPreferences()
  return (
    <div data-testid="notification-preferences" className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link to="/notificaciones">
          <ArrowLeft aria-hidden="true" />
          Notificaciones
        </Link>
      </Button>
      <PageHeader
        title="Preferencias de notificación"
        description="Elegí por qué canal querés recibir cada evento."
      />
      <EmailNotice available={prefs.data?.email_available} />
      {prefs.isError ? (
        <QueryError
          title="No se pudieron cargar las preferencias."
          error={prefs.error}
          onRetry={() => void prefs.refetch()}
          retrying={prefs.isFetching}
        />
      ) : prefs.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <PreferencesForm initial={prefs.data.items} />
      )}
    </div>
  )
}
