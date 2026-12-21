import { ToneBadge } from "@/components/status-badge"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { diffRows, formatAuditValue } from "@/lib/audit-diff"
import type { AuditOperation } from "@/types/audit"

function Value({ value, tone }: { value: unknown; tone: "old" | "new" }) {
  return (
    <span
      className={
        tone === "old"
          ? "font-mono text-xs break-all whitespace-pre-wrap text-red-700 dark:text-red-300"
          : "font-mono text-xs break-all whitespace-pre-wrap text-emerald-700 dark:text-emerald-300"
      }
    >
      {formatAuditValue(value)}
    </span>
  )
}

/** Tabla de diferencias antes/después de un evento de auditoría. */
export function ChangesDiff({
  changes,
  operation,
  redacted,
}: {
  changes: Record<string, unknown> | null | undefined
  operation: AuditOperation
  redacted?: string[] | null
}) {
  const rows = diffRows(changes, operation)
  return (
    <div className="flex flex-col gap-3">
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">Este evento no registra cambios de datos.</p>
      ) : (
        <Table aria-label="Cambios del evento">
          <TableHeader className="bg-muted/40">
            <TableRow className="hover:bg-transparent">
              <TableHead className="px-3">Campo</TableHead>
              <TableHead className="px-3">Antes</TableHead>
              <TableHead className="px-3">Después</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.column}>
                <TableCell className="px-3 py-2 align-top font-mono text-xs">
                  {row.column}
                </TableCell>
                <TableCell className="px-3 py-2 align-top">
                  {row.hasBefore ? (
                    <Value value={row.before} tone="old" />
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </TableCell>
                <TableCell className="px-3 py-2 align-top">
                  <Value value={row.after} tone="new" />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {redacted && redacted.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>Columnas sensibles no registradas:</span>
          {redacted.map((column) => (
            <ToneBadge key={column} tone="neutral" className="font-mono">
              {column}
            </ToneBadge>
          ))}
        </div>
      )}
    </div>
  )
}
