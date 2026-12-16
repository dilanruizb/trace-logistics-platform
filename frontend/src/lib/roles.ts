/** Nombres legibles de los roles de sistema. Los roles personalizados se muestran tal cual. */
const ROLE_LABELS: Record<string, string> = {
  SUPER_ADMIN: "Superadministrador",
  LOGISTICS_ADMIN: "Administrador logístico",
  SUPERVISOR: "Supervisor",
  RECEIVING_OPERATOR: "Operador de recepción",
  WAREHOUSE_OPERATOR: "Operador de depósito",
  PICKER: "Preparador",
  DISPATCH_OPERATOR: "Operador de despacho",
  CARRIER: "Transportista",
  AUDITOR: "Auditor",
  CUSTOMER_USER: "Usuario de cliente",
}

export function roleLabel(name: string): string {
  return ROLE_LABELS[name] ?? name
}
