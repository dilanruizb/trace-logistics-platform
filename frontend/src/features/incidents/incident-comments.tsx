import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"

import { EmptyState, QueryError } from "@/components/data-states"
import { CheckboxField, FormErrorAlert, TextareaField } from "@/components/form-fields"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Form } from "@/components/ui/form"
import { Skeleton } from "@/components/ui/skeleton"
import {
  commentSchema,
  type CommentFormInput,
  type CommentFormValues,
} from "@/features/incidents/incident-schema"
import { useAddIncidentComment, useIncidentComments } from "@/features/incidents/use-incidents"
import { applyApiErrors } from "@/lib/form-errors"
import { formatDateTime } from "@/lib/format"

function CommentForm({ incidentId, canInternal }: { incidentId: string; canInternal: boolean }) {
  const add = useAddIncidentComment(incidentId)
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<CommentFormInput, unknown, CommentFormValues>({
    resolver: zodResolver(commentSchema),
    defaultValues: { body: "", is_internal: false },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      // Los usuarios de cliente no envían `is_internal` (el backend lo fuerza a público).
      await add.mutateAsync(canInternal ? values : { body: values.body })
      form.reset({ body: "", is_internal: values.is_internal })
    } catch (error) {
      setFormError(applyApiErrors(error, form.setError, { fields: ["body", "is_internal"] }))
    }
  })
  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-3" aria-label="Comentar">
        <FormErrorAlert message={formError} title="No se pudo comentar" />
        <TextareaField control={form.control} name="body" label="Nuevo comentario" required />
        {canInternal && (
          <CheckboxField
            control={form.control}
            name="is_internal"
            label="Comentario interno"
            description="Solo lo ve el personal interno; el cliente no."
          />
        )}
        <div className="flex justify-end">
          <Button type="submit" disabled={add.isPending}>
            {add.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Comentar
          </Button>
        </div>
      </form>
    </Form>
  )
}

/** Comentarios públicos e internos. Los usuarios de cliente solo ven y escriben públicos. */
export function IncidentComments({
  incidentId,
  isExternal,
  canComment,
}: {
  incidentId: string
  isExternal: boolean
  canComment: boolean
}) {
  const query = useIncidentComments(incidentId)
  const comments = (query.data ?? []).filter((comment) => !isExternal || !comment.is_internal)
  return (
    <div className="flex flex-col gap-4">
      {query.isPending ? (
        <Skeleton className="h-16 w-full" aria-label="Cargando comentarios" />
      ) : query.isError ? (
        <QueryError
          title="No se pudieron cargar los comentarios."
          error={query.error}
          onRetry={() => void query.refetch()}
          retrying={query.isFetching}
        />
      ) : comments.length === 0 ? (
        <EmptyState title="Todavía no hay comentarios." />
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Comentarios">
          {comments.map((comment) => (
            <li key={comment.id} className="flex flex-col gap-1 rounded-md border p-3">
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span className="font-medium text-foreground">
                  {comment.author?.full_name ?? "Sistema"}
                </span>
                <span>{formatDateTime(comment.created_at)}</span>
                <ToneBadge tone={comment.is_internal ? "warning" : "neutral"}>
                  {comment.is_internal ? "Interno" : "Público"}
                </ToneBadge>
              </div>
              <p className="text-sm whitespace-pre-wrap">{comment.body}</p>
            </li>
          ))}
        </ul>
      )}
      {canComment && <CommentForm incidentId={incidentId} canInternal={!isExternal} />}
    </div>
  )
}
