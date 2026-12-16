/** Solo se permite volver a rutas internas de la app (evita redirecciones abiertas). */
export function safeRedirectPath(from: unknown): string {
  if (typeof from !== "string") return "/"
  if (!from.startsWith("/") || from.startsWith("//") || from.startsWith("/\\")) return "/"
  if (from === "/login" || from.startsWith("/login?") || from.startsWith("/403")) return "/"
  return from
}
