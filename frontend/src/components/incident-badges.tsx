import { ToneBadge, type BadgeTone } from "@/components/status-badge"
import { INCIDENT_PRIORITY_LABELS, INCIDENT_STATUS_LABELS } from "@/lib/incident-labels"
import type { IncidentPriority, IncidentStatus } from "@/types/incidents"

const INCIDENT_STATUS_TONES: Record<IncidentStatus, BadgeTone> = {
  OPEN: "warning",
  IN_ANALYSIS: "info",
  ASSIGNED: "info",
  IN_RESOLUTION: "info",
  RESOLVED: "success",
  CLOSED: "neutral",
  REOPENED: "danger",
}

export function IncidentStatusBadge({ status }: { status: IncidentStatus }) {
  return (
    <ToneBadge tone={INCIDENT_STATUS_TONES[status] ?? "neutral"}>
      {INCIDENT_STATUS_LABELS[status] ?? status}
    </ToneBadge>
  )
}

const PRIORITY_TONES: Record<IncidentPriority, BadgeTone> = {
  LOW: "neutral",
  NORMAL: "info",
  HIGH: "warning",
  CRITICAL: "danger",
}

export function IncidentPriorityBadge({ priority }: { priority: IncidentPriority }) {
  return (
    <ToneBadge tone={PRIORITY_TONES[priority] ?? "neutral"}>
      {INCIDENT_PRIORITY_LABELS[priority] ?? priority}
    </ToneBadge>
  )
}
