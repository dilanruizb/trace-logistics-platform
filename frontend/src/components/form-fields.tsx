import type { ComponentProps, ReactNode } from "react"
import type { Control, FieldPath, FieldValues } from "react-hook-form"
import { TriangleAlert } from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Checkbox } from "@/components/ui/checkbox"
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"

/** Marca visual de campo obligatorio (pseudo-elemento: no altera el nombre accesible). */
const REQUIRED_MARK = "after:-ml-1 after:text-destructive after:content-['*']"

interface BaseFieldProps<T extends FieldValues, TOut> {
  control: Control<T, unknown, TOut>
  name: FieldPath<T>
  label: string
  description?: ReactNode
  required?: boolean
  disabled?: boolean
  className?: string
}

type InputExtras = Pick<
  ComponentProps<"input">,
  "type" | "placeholder" | "autoFocus" | "inputMode" | "autoComplete" | "maxLength" | "readOnly"
> & { inputClassName?: string }

/** Campo de texto conectado a React Hook Form (etiqueta, control, ayuda y error). */
export function TextField<T extends FieldValues, TOut = T>({
  control,
  name,
  label,
  description,
  required,
  disabled,
  className,
  inputClassName,
  ...inputProps
}: BaseFieldProps<T, TOut> & InputExtras) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem className={className}>
          <FormLabel className={cn(required && REQUIRED_MARK)}>{label}</FormLabel>
          <FormControl>
            <Input
              {...field}
              value={(field.value as string | null | undefined) ?? ""}
              disabled={disabled}
              aria-required={required || undefined}
              className={inputClassName}
              {...inputProps}
            />
          </FormControl>
          {description && <FormDescription>{description}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  )
}

/** Área de texto conectada a React Hook Form. */
export function TextareaField<T extends FieldValues, TOut = T>({
  control,
  name,
  label,
  description,
  required,
  disabled,
  className,
  placeholder,
  rows = 3,
}: BaseFieldProps<T, TOut> & { placeholder?: string; rows?: number }) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem className={className}>
          <FormLabel className={cn(required && REQUIRED_MARK)}>{label}</FormLabel>
          <FormControl>
            <Textarea
              {...field}
              value={(field.value as string | null | undefined) ?? ""}
              disabled={disabled}
              placeholder={placeholder}
              rows={rows}
              aria-required={required || undefined}
            />
          </FormControl>
          {description && <FormDescription>{description}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  )
}

export interface SelectOption {
  value: string
  label: string
  disabled?: boolean
}

/** Select nativo conectado a React Hook Form. `placeholder` agrega una opción vacía. */
export function SelectField<T extends FieldValues, TOut = T>({
  control,
  name,
  label,
  description,
  required,
  disabled,
  className,
  options,
  placeholder,
}: BaseFieldProps<T, TOut> & { options: readonly SelectOption[]; placeholder?: string }) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem className={className}>
          <FormLabel className={cn(required && REQUIRED_MARK)}>{label}</FormLabel>
          <FormControl>
            <NativeSelect
              {...field}
              value={(field.value as string | null | undefined) ?? ""}
              disabled={disabled}
              aria-required={required || undefined}
            >
              {placeholder !== undefined && (
                <NativeSelectOption value="">{placeholder}</NativeSelectOption>
              )}
              {options.map((option) => (
                <NativeSelectOption
                  key={option.value}
                  value={option.value}
                  disabled={option.disabled}
                >
                  {option.label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </FormControl>
          {description && <FormDescription>{description}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  )
}

/** Casilla de verificación conectada a React Hook Form. */
export function CheckboxField<T extends FieldValues, TOut = T>({
  control,
  name,
  label,
  description,
  disabled,
  className,
}: Omit<BaseFieldProps<T, TOut>, "required">) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem className={cn("flex flex-row items-start gap-3", className)}>
          <FormControl>
            <Checkbox
              checked={field.value === true}
              onCheckedChange={(checked) => field.onChange(checked === true)}
              onBlur={field.onBlur}
              name={field.name}
              ref={field.ref}
              disabled={disabled}
            />
          </FormControl>
          <div className="grid gap-1 leading-none">
            <FormLabel className="font-normal">{label}</FormLabel>
            {description && <FormDescription>{description}</FormDescription>}
            <FormMessage />
          </div>
        </FormItem>
      )}
    />
  )
}

/**
 * Muestra el error de un campo que no tiene control editable en pantalla (p. ej. el cliente o el
 * producto fijos), para que un error del backend asignado a ese campo no quede invisible.
 */
export function FieldMessage<T extends FieldValues, TOut = T>({
  control,
  name,
}: {
  control: Control<T, unknown, TOut>
  name: FieldPath<T>
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={() => (
        <FormItem>
          <FormMessage />
        </FormItem>
      )}
    />
  )
}

/** Error general de un formulario (lo que no corresponde a un campo puntual). */
export function FormErrorAlert({
  message,
  title = "No se pudo guardar",
}: {
  message: string | null
  title?: string
}) {
  if (!message) return null
  return (
    <Alert variant="destructive">
      <TriangleAlert aria-hidden="true" />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  )
}
