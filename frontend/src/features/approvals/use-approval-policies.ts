import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  createApprovalPolicy,
  listApprovalPolicies,
  setApprovalPolicyActive,
  updateApprovalPolicy,
} from "@/services/approval-policies"
import type {
  ApprovalPolicyCreate,
  ApprovalPolicyListParams,
  ApprovalPolicyUpdate,
} from "@/types/requests"

export const policiesKeys = {
  all: ["approval-policies"] as const,
  list: (params: ApprovalPolicyListParams) => ["approval-policies", "list", params] as const,
}

export function useApprovalPolicies(params: ApprovalPolicyListParams) {
  return useQuery({
    queryKey: policiesKeys.list(params),
    queryFn: ({ signal }) => listApprovalPolicies(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useSaveApprovalPolicy() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (
      input:
        { id: string; body: ApprovalPolicyUpdate } | { id?: undefined; body: ApprovalPolicyCreate }
    ) =>
      input.id !== undefined
        ? updateApprovalPolicy(input.id, input.body)
        : createApprovalPolicy(input.body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: policiesKeys.all }),
  })
}

export function useSetApprovalPolicyActive() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      setApprovalPolicyActive(id, active),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: policiesKeys.all }),
  })
}
