import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation } from "@tanstack/react-query"
import {
  Building2,
  Eye,
  EyeOff,
  Info,
  LoaderCircle,
  LogIn,
  ScrollText,
  ShieldCheck,
  TriangleAlert,
  Waypoints,
} from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { Navigate, useLocation } from "react-router"

import { Brand } from "@/components/brand"
import { ThemeToggle } from "@/components/theme-toggle"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { useAuth } from "@/features/auth/auth-context"
import { describeLoginError, loginFieldErrors } from "@/features/auth/login-errors"
import {
  loginSchema,
  type LoginFormInput,
  type LoginFormValues,
} from "@/features/auth/login-schema"
import type { LoginLocationState } from "@/features/auth/protected-route"
import { safeRedirectPath } from "@/features/auth/redirect"
import { SessionLoader } from "@/features/auth/session-loader"

const highlights = [
  {
    icon: Waypoints,
    title: "Trazabilidad de punta a punta",
    text: "Desde la recepción hasta la entrega, cada movimiento queda registrado.",
  },
  {
    icon: Building2,
    title: "Multicliente",
    text: "Cada cliente accede únicamente a su mercadería y sus operaciones.",
  },
  {
    icon: ScrollText,
    title: "Auditoría",
    text: "Las acciones críticas quedan registradas para su control.",
  },
]

function LoginForm() {
  const { login, endReason } = useAuth()
  const [showPassword, setShowPassword] = useState(false)

  const form = useForm<LoginFormInput, unknown, LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
    mode: "onSubmit",
    reValidateMode: "onChange",
  })
  const { errors } = form.formState

  const mutation = useMutation({
    mutationFn: login,
    onError: (error) => {
      const fieldErrors = loginFieldErrors(error)
      if (fieldErrors.email) form.setError("email", { message: fieldErrors.email })
      if (fieldErrors.password) form.setError("password", { message: fieldErrors.password })
      if (!fieldErrors.email && !fieldErrors.password) {
        form.resetField("password")
        form.setFocus("password")
      }
    },
  })

  const onSubmit = form.handleSubmit((values) => {
    mutation.reset()
    mutation.mutate({ email: values.email, password: values.password })
  })

  const submitting = mutation.isPending
  const serverError = mutation.isError ? describeLoginError(mutation.error) : null

  return (
    <form
      noValidate
      onSubmit={onSubmit}
      aria-label="Iniciar sesión"
      className="flex flex-col gap-5"
    >
      {serverError ? (
        <Alert variant="destructive">
          <TriangleAlert aria-hidden="true" />
          <AlertTitle>{serverError.title}</AlertTitle>
          <AlertDescription>{serverError.description}</AlertDescription>
        </Alert>
      ) : endReason === "expired" ? (
        <Alert role="status">
          <Info aria-hidden="true" />
          <AlertTitle>Tu sesión finalizó</AlertTitle>
          <AlertDescription>Por seguridad, ingresá nuevamente para continuar.</AlertDescription>
        </Alert>
      ) : null}

      <div className="flex flex-col gap-2">
        <Label htmlFor="login-email">Email</Label>
        <Input
          id="login-email"
          type="email"
          inputMode="email"
          autoComplete="username"
          autoFocus
          placeholder="nombre@empresa.com"
          disabled={submitting}
          aria-invalid={errors.email ? true : undefined}
          aria-describedby={errors.email ? "login-email-error" : undefined}
          {...form.register("email")}
        />
        {errors.email && (
          <p id="login-email-error" className="text-sm text-destructive">
            {errors.email.message}
          </p>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="login-password">Contraseña</Label>
        <div className="relative">
          <Input
            id="login-password"
            type={showPassword ? "text" : "password"}
            autoComplete="current-password"
            disabled={submitting}
            className="pr-10"
            aria-invalid={errors.password ? true : undefined}
            aria-describedby={errors.password ? "login-password-error" : undefined}
            {...form.register("password")}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="absolute top-1/2 right-0.5 -translate-y-1/2 text-muted-foreground hover:bg-transparent"
            onClick={() => setShowPassword((current) => !current)}
            aria-label={showPassword ? "Ocultar contraseña" : "Mostrar contraseña"}
            aria-pressed={showPassword}
            disabled={submitting}
          >
            {showPassword ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
          </Button>
        </div>
        {errors.password && (
          <p id="login-password-error" className="text-sm text-destructive">
            {errors.password.message}
          </p>
        )}
      </div>

      <Button type="submit" size="lg" className="w-full" disabled={submitting}>
        {submitting ? (
          <LoaderCircle className="animate-spin" aria-hidden="true" />
        ) : (
          <LogIn aria-hidden="true" />
        )}
        {submitting ? "Ingresando…" : "Ingresar"}
      </Button>
    </form>
  )
}

export function LoginPage() {
  const { status } = useAuth()
  const location = useLocation()
  const from = safeRedirectPath((location.state as LoginLocationState | null)?.from)

  if (status === "restoring") return <SessionLoader />
  if (status === "authenticated") return <Navigate to={from} replace />

  return (
    <div className="grid min-h-svh bg-background lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <div className="flex flex-col gap-6 p-6 md:p-10">
        <div className="flex items-center justify-between">
          <Brand />
          <ThemeToggle />
        </div>
        <main className="flex flex-1 items-center justify-center">
          <div className="flex w-full max-w-sm flex-col gap-6">
            <div className="flex flex-col gap-1.5">
              <h1 className="text-2xl font-semibold tracking-tight">Iniciar sesión</h1>
              <p className="text-sm text-muted-foreground">
                Ingresá con tu cuenta de TRACE para continuar.
              </p>
            </div>
            <LoginForm />
            <p className="flex items-start gap-2 text-xs text-muted-foreground">
              <ShieldCheck className="mt-px size-3.5 shrink-0" aria-hidden="true" />
              Si no tenés cuenta o olvidaste tu contraseña, contactá al administrador de tu
              organización.
            </p>
          </div>
        </main>
        <p className="text-center text-xs text-muted-foreground lg:text-left">
          TRACE · Plataforma de gestión y trazabilidad logística
        </p>
      </div>

      <aside
        aria-label="Acerca de TRACE"
        className="relative hidden overflow-hidden bg-sidebar text-sidebar-foreground lg:flex lg:flex-col lg:justify-center lg:border-l lg:border-sidebar-border lg:p-12 xl:p-16"
      >
        <div
          className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_top_right,var(--color-sidebar-accent),transparent_60%)]"
          aria-hidden="true"
        />
        <div className="relative flex max-w-md flex-col gap-8">
          <div className="flex flex-col gap-3">
            <p className="text-xs font-semibold tracking-wider text-sidebar-foreground/60 uppercase">
              Gestión logística multicliente
            </p>
            <p className="text-3xl leading-tight font-semibold tracking-tight">
              Toda tu operación logística, trazable en un solo lugar.
            </p>
          </div>
          <ul className="flex flex-col gap-5">
            {highlights.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-3">
                <div className="flex size-9 shrink-0 items-center justify-center rounded-md border border-sidebar-border bg-background/60">
                  <Icon className="size-4" aria-hidden="true" />
                </div>
                <div className="flex flex-col gap-0.5">
                  <p className="text-sm font-medium">{title}</p>
                  <p className="text-sm text-sidebar-foreground/70">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </aside>
    </div>
  )
}
