import { useAuth } from "@/features/auth/auth-context"
import { useCustomerScope } from "@/features/customers/use-customers"
import { useProducts } from "@/features/products/use-products"

/** Opciones de productos para filtros (hasta 100, del cliente elegido si lo hay). */
export function useProductFilterOptions(customerId: string | undefined) {
  const { hasPermission } = useAuth()
  const enabled = hasPermission("products.read")
  const query = useProducts(
    { page: 1, page_size: 100, customer_id: customerId || undefined },
    { enabled }
  )
  const scope = useCustomerScope()
  return {
    enabled,
    options: (query.data?.items ?? []).map((product) => ({
      value: product.id,
      label:
        scope.isExternal || customerId
          ? `${product.sku} — ${product.name}`
          : `${product.sku} — ${product.name} (${product.customer_name})`,
    })),
  }
}
