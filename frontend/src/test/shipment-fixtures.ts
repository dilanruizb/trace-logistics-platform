/**
 * Constructores de registros de la Etapa 6 (transportistas, envíos, despachos y seguimiento)
 * con la forma exacta del contrato, para responder desde `mockApi` en las pruebas. No son datos
 * de demo: la app nunca los usa.
 */
import { audit } from "@/test/catalog-fixtures"
import type {
  Carrier,
  CarrierService,
  Dispatch,
  PackageItem,
  Shipment,
  ShipmentPackage,
  TrackingEvent,
} from "@/types/shipments"

export function makeCarrierService(overrides: Partial<CarrierService> = {}): CarrierService {
  return {
    id: "cs-1",
    code: "STD",
    name: "Estándar",
    service_type: "STANDARD",
    max_weight_kg: "30.000",
    max_packages: 5,
    is_active: true,
    ...overrides,
  }
}

export function makeCarrier(overrides: Partial<Carrier> = {}): Carrier {
  return {
    id: "ca-1",
    code: "ANDREANI",
    name: "Transportes del Sur S.A.",
    trade_name: null,
    tax_id: "30-12345678-9",
    email: "ops@sur.example",
    phone: null,
    address: null,
    city: null,
    province: "Santa Fe",
    country_code: "AR",
    website: null,
    notes: null,
    integration_type: "MANUAL",
    tracking_url_template: "https://sur.example/seguimiento?codigo={tracking}",
    is_active: true,
    services: [makeCarrierService()],
    contacts: [
      {
        id: "cc-1",
        name: "Laura Logística",
        role: "Operaciones",
        email: "laura@sur.example",
        phone: null,
        is_primary: true,
      },
    ],
    coverage: [
      {
        id: "cv-1",
        country_code: "AR",
        province: "Santa Fe",
        postal_code_from: null,
        postal_code_to: null,
        service_id: null,
      },
    ],
    users_count: 2,
    ...audit,
    ...overrides,
  }
}

export function makePackageItem(overrides: Partial<PackageItem> = {}): PackageItem {
  return {
    id: "pi-1",
    order_line_id: "ol-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    lot_id: null,
    lot_code: null,
    serial_id: null,
    serial_number: null,
    quantity: "4.000",
    ...overrides,
  }
}

export function makePackage(overrides: Partial<ShipmentPackage> = {}): ShipmentPackage {
  return {
    id: "pk-1",
    number: "BUL-000001",
    shipment_id: "sh-1",
    package_type: "BOX",
    weight_kg: "5.500",
    length_cm: "40.00",
    width_cm: "30.00",
    height_cm: "20.00",
    volume_m3: "0.024",
    label: null,
    items: [makePackageItem()],
    ...overrides,
  }
}

export function makeShipment(overrides: Partial<Shipment> = {}): Shipment {
  return {
    id: "sh-1",
    number: "ENV-000001",
    tracking_code: "TRC7K3M9PQ2X",
    external_reference: null,
    order_id: "o-1",
    order_number: "PED-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    carrier_id: "ca-1",
    carrier_name: "Transportes del Sur S.A.",
    carrier_service_id: "cs-1",
    carrier_service_name: "Estándar",
    status: "PENDING",
    destination: {
      recipient_name: "Kiosco Centro",
      address: "San Martín 100",
      city: "Rosario",
      province: "Santa Fe",
      postal_code: "2000",
      country_code: "AR",
      phone: null,
      email: null,
    },
    dispatch_id: null,
    dispatch_number: null,
    dispatched_at: null,
    total_weight_kg: "5.500",
    packages_count: 1,
    notes: null,
    cancelled_reason: null,
    packages: [makePackage()],
    items_summary: [
      {
        order_line_id: "ol-1",
        product_id: "p-1",
        product_sku: "SKU-001",
        product_name: "Agua mineral 500 ml",
        quantity: "4.000",
      },
    ],
    tracking_url: null,
    ...audit,
    ...overrides,
  }
}

export function makeTrackingEvent(overrides: Partial<TrackingEvent> = {}): TrackingEvent {
  return {
    id: "te-1",
    shipment_id: "sh-1",
    status: "PENDING",
    event_type: "STATUS_CHANGE",
    occurred_at: "2026-12-10T09:00:00Z",
    location_text: null,
    notes: null,
    source: "SYSTEM",
    recorded_by: null,
    external_event_id: null,
    created_at: "2026-12-10T09:00:00Z",
    ...overrides,
  }
}

export function makeDispatch(overrides: Partial<Dispatch> = {}): Dispatch {
  return {
    id: "d-1",
    number: "DSP-000001",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    carrier_id: "ca-1",
    carrier_name: "Transportes del Sur S.A.",
    scheduled_at: null,
    status: "OPEN",
    dispatched_at: null,
    responsible: null,
    vehicle_plate: "AB123CD",
    driver_name: "Pedro Pérez",
    notes: null,
    shipments: [
      {
        id: "sh-1",
        number: "ENV-000001",
        tracking_code: "TRC7K3M9PQ2X",
        order_number: "PED-000001",
        customer_name: "Distribuidora Norte S.A.",
        status: "READY",
        packages_count: 1,
        total_weight_kg: "5.500",
      },
    ],
    total_packages: 1,
    total_weight_kg: "5.500",
    documents: [],
    ...audit,
    ...overrides,
  }
}
