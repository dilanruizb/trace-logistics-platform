import type { PermissionItem } from "@/types/roles"

/** Módulo de un permiso: el prefijo antes del punto (`users.read` → `users`). */
export function permissionModule(code: string): string {
  const dot = code.indexOf(".")
  return dot > 0 ? code.slice(0, dot) : code
}

export function groupPermissions(items: readonly PermissionItem[]) {
  const groups = new Map<string, PermissionItem[]>()
  for (const item of items) {
    const key = permissionModule(item.code)
    groups.set(key, [...(groups.get(key) ?? []), item])
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b))
}
