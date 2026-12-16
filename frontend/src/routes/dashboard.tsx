import { useAuth } from "@/features/auth/auth-context"
import { SystemStatusCard } from "@/features/system-status/system-status-card"

export function DashboardPage() {
  const { user } = useAuth()

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">Panel</h1>
        <p className="text-sm text-muted-foreground">
          {user ? `Hola, ${user.first_name}. ` : ""}Vista general de la plataforma. Los módulos
          operativos se habilitarán a medida que estén disponibles.
        </p>
      </div>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2 [&>*]:min-w-0">
        <SystemStatusCard />
      </div>
    </div>
  )
}
