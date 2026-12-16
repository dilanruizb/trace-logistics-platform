import { z } from "zod"

import {
  REQUEST_TYPES,
  type ApprovalPolicy,
  type ApprovalPolicyCreate,
  type ApprovalPolicyUpdate,
} from "@/types/requests"

export const policySchema = z.object({
  /** `""` = política por defecto (todos los clientes). */
  customer_id: z.string(),
  /** `""` = todos los tipos. */
  request_type: z.union([z.enum(REQUEST_TYPES), z.literal("")]),
  requires_approval: z.boolean(),
  required_approvals: z.enum(["1", "2", "3"], "Elegí entre 1 y 3 aprobaciones."),
  allow_self_approval: z.boolean(),
})

export type PolicyFormInput = z.input<typeof policySchema>
export type PolicyFormValues = z.output<typeof policySchema>

export function policyDefaults(policy?: ApprovalPolicy | null): PolicyFormInput {
  return {
    customer_id: policy?.customer_id ?? "",
    request_type: policy?.request_type ?? "",
    requires_approval: policy?.requires_approval ?? true,
    required_approvals: String(policy?.required_approvals ?? 1) as "1" | "2" | "3",
    allow_self_approval: policy?.allow_self_approval ?? false,
  }
}

export function toPolicyBody(values: PolicyFormValues): ApprovalPolicyCreate {
  return {
    customer_id: values.customer_id || null,
    request_type: values.request_type || null,
    requires_approval: values.requires_approval,
    required_approvals: Number(values.required_approvals),
    allow_self_approval: values.allow_self_approval,
  }
}

/** Cuerpo del PATCH: el alcance (cliente y tipo) no cambia después del alta. */
export function toPolicyUpdateBody(values: PolicyFormValues): ApprovalPolicyUpdate {
  return {
    requires_approval: values.requires_approval,
    required_approvals: Number(values.required_approvals),
    allow_self_approval: values.allow_self_approval,
  }
}

export const POLICY_FIELDS = [
  "customer_id",
  "request_type",
  "requires_approval",
  "required_approvals",
  "allow_self_approval",
] as const

export const POLICY_CODE_FIELDS = {
  approval_policy_already_exists: "request_type",
  customer_inactive: "customer_id",
} as const
