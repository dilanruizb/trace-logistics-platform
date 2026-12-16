/** Quita espacios y caracteres de control que agregan algunos lectores (el backend también). */
export function normalizeScan(raw: string): string {
  // eslint-disable-next-line no-control-regex
  return raw.replace(/[\u0000-\u001f\u007f]/g, "").trim()
}
