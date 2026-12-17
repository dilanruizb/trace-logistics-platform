/** Redondea una coordenada a 6 decimales (≈10 cm) como texto. */
export function formatCoordinate(value: number): string {
  return value.toFixed(6)
}

export interface DeclaredPosition {
  latitude: string
  longitude: string
}

/**
 * Pide la posición al navegador. El resultado es solo una ubicación DECLARADA por quien registra
 * la entrega: TRACE no la verifica ni la llama «GPS verificado».
 */
export function requestPosition(): Promise<DeclaredPosition> {
  return new Promise((resolve, reject) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      reject(new Error("Este dispositivo no permite obtener la ubicación."))
      return
    }
    navigator.geolocation.getCurrentPosition(
      (position) =>
        resolve({
          latitude: formatCoordinate(position.coords.latitude),
          longitude: formatCoordinate(position.coords.longitude),
        }),
      (error) =>
        reject(
          new Error(
            error.code === 1
              ? "No diste permiso para usar la ubicación. Podés escribirla a mano."
              : "No se pudo obtener la ubicación. Podés escribirla a mano."
          )
        ),
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    )
  })
}
