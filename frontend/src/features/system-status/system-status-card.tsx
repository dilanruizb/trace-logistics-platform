import { Database, Leaf, RefreshCw, Server, TriangleAlert, type LucideIcon } from "lucide-react"
import type { ReactNode } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useHealth } from "@/hooks/use-health"
import { cn } from "@/lib/utils"
import { isApiError } from "@/services/api-client"
import type { HealthResponse, ServiceStatus } from "@/types/api"

type Tone = "success" | "warning" | "danger"

const toneClasses: Record<Tone, string> = {
  success:
    "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300",
  warning:
    "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-300",
  danger:
    "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300",
}

const dotClasses: Record<Tone, string> = {
  success: "bg-emerald-500",
  warning: "bg-amber-500",
  danger: "bg-red-500",
}

function StatusBadge({ tone, label }: { tone: Tone; label: string }) {
  return (
    <Badge variant="outline" className={cn("gap-1.5", toneClasses[tone])}>
      <span className={cn("size-1.5 rounded-full", dotClasses[tone])} aria-hidden="true" />
      {label}
    </Badge>
  )
}

function serviceTone(status: ServiceStatus): Tone {
  return status === "up" ? "success" : "danger"
}

function serviceLabel(status: ServiceStatus): string {
  return status === "up" ? "Operativo" : "Sin conexión"
}

interface StatusRowProps {
  icon: LucideIcon
  name: string
  description: string
  children: ReactNode
}

function StatusRow({ icon: Icon, name, description, children }: StatusRowProps) {
  return (
    <li className="flex items-center gap-3 py-3 first:pt-0 last:pb-0">
      <div className="flex size-9 shrink-0 items-center justify-center rounded-md border bg-muted/50 text-muted-foreground">
        <Icon className="size-4" aria-hidden="true" />
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{name}</p>
        <p className="truncate text-xs text-muted-foreground">{description}</p>
      </div>
      {children}
    </li>
  )
}

function HealthDetails({ health }: { health: HealthResponse }) {
  const degraded = health.status !== "ok"

  return (
    <div className="flex flex-col gap-4">
      {degraded && (
        <div
          role="status"
          className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200"
        >
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <p>
            Servicio degradado: uno o más componentes no responden. Algunas funciones pueden no
            estar disponibles.
          </p>
        </div>
      )}
      <ul className="divide-y" aria-label="Componentes del sistema">
        <StatusRow icon={Server} name="API" description="Servicio backend de TRACE">
          <StatusBadge
            tone={degraded ? "warning" : "success"}
            label={degraded ? "Degradada" : "Operativa"}
          />
        </StatusRow>
        <StatusRow icon={Database} name="PostgreSQL" description="Base de datos transaccional">
          <StatusBadge
            tone={serviceTone(health.services.postgres)}
            label={serviceLabel(health.services.postgres)}
          />
        </StatusRow>
        <StatusRow icon={Leaf} name="MongoDB" description="Eventos y bitácoras de integración">
          <StatusBadge
            tone={serviceTone(health.services.mongodb)}
            label={serviceLabel(health.services.mongodb)}
          />
        </StatusRow>
      </ul>
    </div>
  )
}

function HealthSkeleton() {
  return (
    <ul className="divide-y" aria-busy="true" aria-label="Cargando estado del sistema">
      {[0, 1, 2].map((index) => (
        <li key={index} className="flex items-center gap-3 py-3 first:pt-0 last:pb-0">
          <Skeleton className="size-9 rounded-md" />
          <div className="flex flex-1 flex-col gap-1.5">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-3 w-44" />
          </div>
          <Skeleton className="h-5 w-20 rounded-full" />
        </li>
      ))}
    </ul>
  )
}

function errorDescription(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "network_error") {
      return "No se pudo establecer conexión con el servidor de TRACE. Verificá que el backend esté en ejecución."
    }
    if (error.code === "http_error" || error.code === "invalid_response") return error.message
    return `${error.message} (código: ${error.code})`
  }
  return "Ocurrió un error inesperado al consultar el servidor."
}

const timeFormatter = new Intl.DateTimeFormat("es-AR", { timeStyle: "medium" })

export function SystemStatusCard() {
  const { data, error, isPending, isError, isFetching, refetch, dataUpdatedAt } = useHealth()

  return (
    <Card>
      <CardHeader>
        <CardTitle>Estado del sistema</CardTitle>
        <CardDescription>Disponibilidad de la API y sus bases de datos.</CardDescription>
        <CardAction>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void refetch()}
            disabled={isFetching}
            aria-label="Actualizar estado del sistema"
          >
            <RefreshCw className={cn(isFetching && "animate-spin")} aria-hidden="true" />
            <span className="hidden sm:inline">Actualizar</span>
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        {isPending ? (
          <HealthSkeleton />
        ) : isError ? (
          <div
            role="alert"
            className="flex flex-col items-start gap-3 rounded-md border border-destructive/30 bg-destructive/5 p-4"
          >
            <div className="flex items-start gap-2 text-destructive">
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <div className="flex flex-col gap-1">
                <p className="text-sm font-medium">No se pudo obtener el estado del sistema.</p>
                <p className="text-sm text-destructive/80">{errorDescription(error)}</p>
              </div>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void refetch()}
              disabled={isFetching}
            >
              <RefreshCw className={cn(isFetching && "animate-spin")} aria-hidden="true" />
              Reintentar
            </Button>
          </div>
        ) : (
          <HealthDetails health={data} />
        )}
      </CardContent>
      {data && !isError && (
        <CardFooter className="flex-wrap justify-between gap-2 border-t text-xs text-muted-foreground">
          <span>
            Versión <span className="font-mono text-foreground">{data.version}</span>
          </span>
          <span>Última verificación: {timeFormatter.format(dataUpdatedAt)}</span>
        </CardFooter>
      )}
    </Card>
  )
}
