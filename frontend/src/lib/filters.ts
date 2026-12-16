/** El valor de un filtro de la URL si pertenece a la lista de valores válidos. */
export function enumFilter<T extends string>(value: string, allowed: readonly T[]): T | undefined {
  return (allowed as readonly string[]).includes(value) ? (value as T) : undefined
}
