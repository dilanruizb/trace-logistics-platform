import type { Me } from "@/types/auth"

/** "Distribuidora Andina S.A." para externos, "Operador interno" para internos. */
export function userContextLabel(user: Pick<Me, "user_type" | "customer">): string {
  if (user.user_type === "external" && user.customer) return user.customer.business_name
  return "Operador interno"
}
