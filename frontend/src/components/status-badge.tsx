import type { ReactNode } from "react"

import { Badge } from "@/components/ui/badge"
import { LOT_STATUS_LABELS, SERIAL_STATUS_LABELS } from "@/lib/catalog-labels"
import { cn } from "@/lib/utils"
import type { LotStatus } from "@/types/lots"
import type { SerialStatus } from "@/types/serials"

export type BadgeTone = "success" | "warning" | "danger" | "neutral" | "info"

const TONES: Record<BadgeTone, string> = {
  success:
    "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300",
  warning:
    "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-300",
  danger:
    "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300",
  info: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-300",
  neutral: "border-border bg-muted text-muted-foreground",
}

/** Insignia de estado con un tono semántico. */
export function ToneBadge({
  tone,
  children,
  className,
}: {
  tone: BadgeTone
  children: ReactNode
  className?: string
}) {
  return (
    <Badge variant="outline" className={cn("font-medium", TONES[tone], className)}>
      {children}
    </Badge>
  )
}

const LOT_TONES: Record<LotStatus, BadgeTone> = {
  ACTIVE: "success",
  QUARANTINE: "warning",
  BLOCKED: "danger",
  INACTIVE: "neutral",
}

export function LotStatusBadge({ status }: { status: LotStatus }) {
  return <ToneBadge tone={LOT_TONES[status]}>{LOT_STATUS_LABELS[status]}</ToneBadge>
}

const SERIAL_TONES: Record<SerialStatus, BadgeTone> = {
  ACTIVE: "success",
  BLOCKED: "danger",
  INACTIVE: "neutral",
}

export function SerialStatusBadge({ status }: { status: SerialStatus }) {
  return <ToneBadge tone={SERIAL_TONES[status]}>{SERIAL_STATUS_LABELS[status]}</ToneBadge>
}
