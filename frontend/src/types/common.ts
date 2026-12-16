/** Referencia mínima a un usuario (auditoría). */
export interface UserRef {
  id: string
  full_name: string
}

/** Campos de auditoría comunes a los datos maestros del catálogo (contrato de la Etapa 3). */
export interface AuditFields {
  created_at: string
  updated_at: string
  created_by: UserRef | null
  updated_by: UserRef | null
}
