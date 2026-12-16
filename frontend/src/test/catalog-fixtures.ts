/**
 * Constructores de registros del catálogo con la forma exacta del contrato de la Etapa 3, para
 * responder desde `mockApi` en las pruebas. No son datos de demo: la app nunca los usa.
 */
import type { Category } from "@/types/categories"
import type { AuditFields } from "@/types/common"
import type { Customer } from "@/types/customers"
import type { ProductIdentifier } from "@/types/identifiers"
import type { Lot } from "@/types/lots"
import type { Product } from "@/types/products"
import type { Serial } from "@/types/serials"

export const audit: AuditFields = {
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-02T11:30:00Z",
  created_by: { id: "u-1", full_name: "Ana Admin" },
  updated_by: { id: "u-2", full_name: "Sergio Supervisor" },
}

export function makeCustomer(overrides: Partial<Customer> = {}): Customer {
  return {
    id: "c-1",
    business_name: "Distribuidora Norte S.A.",
    trade_name: "Norte",
    tax_identifier: "30-11111111-1",
    email: "contacto@norte.test",
    phone: null,
    address: null,
    city: "Rosario",
    province: "Santa Fe",
    country_code: "AR",
    notes: null,
    is_active: true,
    ...audit,
    ...overrides,
  }
}

export function makeCategory(overrides: Partial<Category> = {}): Category {
  return {
    id: "cat-1",
    customer_id: null,
    customer_name: null,
    parent_id: null,
    parent_name: null,
    name: "Bebidas",
    description: null,
    path: "Bebidas",
    depth: 0,
    is_active: true,
    children_count: 0,
    ...audit,
    ...overrides,
  }
}

export function makeProduct(overrides: Partial<Product> = {}): Product {
  return {
    id: "p-1",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    sku: "SKU-001",
    name: "Agua mineral 500 ml",
    description: null,
    brand: null,
    model: null,
    category_id: null,
    category_name: null,
    category_path: null,
    internal_code: null,
    unit_of_measure: "UNIT",
    weight_kg: null,
    length_cm: null,
    width_cm: null,
    height_cm: null,
    volume_m3: null,
    tracking_type: "NONE",
    requires_expiration: false,
    is_active: true,
    identifiers_count: 0,
    lots_count: 0,
    serials_count: 0,
    ...audit,
    ...overrides,
  }
}

export function makeIdentifier(overrides: Partial<ProductIdentifier> = {}): ProductIdentifier {
  return {
    id: "i-1",
    product_id: "p-1",
    customer_id: "c-1",
    identifier_type: "BARCODE",
    barcode_format: "EAN_13",
    value: "7790001000019",
    is_primary: true,
    is_active: true,
    notes: null,
    ...audit,
    ...overrides,
  }
}

export function makeLot(overrides: Partial<Lot> = {}): Lot {
  return {
    id: "l-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    lot_code: "L-2026-01",
    manufactured_on: "2026-11-01",
    expires_on: "2027-11-01",
    is_expired: false,
    status: "ACTIVE",
    notes: null,
    ...audit,
    ...overrides,
  }
}

export function makeSerial(overrides: Partial<Serial> = {}): Serial {
  return {
    id: "s-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    serial_number: "NS-0001",
    status: "ACTIVE",
    registered_at: "2026-12-01T10:00:00Z",
    notes: null,
    ...audit,
    ...overrides,
  }
}
