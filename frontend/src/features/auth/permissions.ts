import type { Me, PermissionCode } from "@/types/auth"

/** Uno o varios permisos requeridos. */
export type PermissionRequirement = PermissionCode | readonly PermissionCode[]

/** `all`: deben estar todos los permisos; `any`: alcanza con uno. */
export type PermissionMode = "all" | "any"

export function toPermissionList(requirement: PermissionRequirement): readonly PermissionCode[] {
  return typeof requirement === "string" ? [requirement] : requirement
}

/**
 * Evalúa permisos del usuario autenticado. Solo decide qué mostrar en la UI: la autorización real
 * la aplica el backend en cada endpoint.
 */
export function checkPermissions(
  granted: ReadonlySet<string>,
  requirement: PermissionRequirement,
  mode: PermissionMode = "all"
): boolean {
  const required = toPermissionList(requirement)
  if (required.length === 0) return true
  return mode === "any"
    ? required.some((code) => granted.has(code))
    : required.every((code) => granted.has(code))
}

export function userHasPermission(
  user: Pick<Me, "permissions"> | null,
  requirement: PermissionRequirement,
  mode: PermissionMode = "all"
): boolean {
  if (!user) return false
  return checkPermissions(new Set(user.permissions), requirement, mode)
}
