import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { evidenceFileError, MAX_EVIDENCE_BYTES } from "@/features/receipts/evidence-file"
import { mockApi } from "@/test/fetch-mock"
import { makeReceipt } from "@/test/inventory-fixtures"
import { jsonResponse, renderRoute } from "@/test/render"
import type { Evidence } from "@/types/receipts"

const EVIDENCE: Evidence = {
  id: "e-1",
  receipt_id: "r-1",
  file_name: "remito.pdf",
  content_type: "application/pdf",
  size_bytes: 2048,
  sha256: "abc",
  description: "Remito firmado",
  uploaded_at: "2026-12-10T10:00:00Z",
  uploaded_by: { id: "u-1", full_name: "Ana Admin" },
}

describe("Evidencias de recepción", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("valida tipo (MIME y extensión) y tamaño en el cliente", () => {
    expect(evidenceFileError({ name: "foto.jpg", type: "image/jpeg", size: 10 })).toBeNull()
    expect(evidenceFileError({ name: "doc.PDF", type: "application/pdf", size: 10 })).toBeNull()
    expect(evidenceFileError({ name: "x.exe", type: "application/pdf", size: 10 })).toMatch(
      /no admitido/
    )
    expect(evidenceFileError({ name: "x.gif", type: "image/gif", size: 10 })).toMatch(/no admitido/)
    expect(
      evidenceFileError({ name: "x.png", type: "image/png", size: MAX_EVIDENCE_BYTES + 1 })
    ).toBe("El archivo supera el máximo de 10 MB.")
  })

  it("sube la evidencia como multipart y la descarga con el token de la sesión", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const api = mockApi({
      "GET /receipts/r-1": makeReceipt({ evidences: [EVIDENCE] }),
      "POST /receipts/r-1/evidences": () => jsonResponse(EVIDENCE, 201),
      "GET /receipts/r-1/evidences/e-1/download": () =>
        new Response("%PDF-1.4", {
          status: 200,
          headers: {
            "Content-Type": "application/pdf",
            "Content-Disposition": 'attachment; filename="remito-final.pdf"',
          },
        }),
    })
    const createObjectURL = vi.fn(() => "blob:evidencia")
    const revokeObjectURL = vi.fn()
    Object.assign(URL, { createObjectURL, revokeObjectURL })
    const downloads: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement
    ) {
      downloads.push(this.download)
    })

    renderRoute("/recepciones/r-1")
    await user.click(await screen.findByRole("button", { name: "Descargar remito.pdf" }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    const [download] = api.calls("GET /receipts/r-1/evidences/e-1/download")
    expect(download.headers.get("Authorization")).toBe("Bearer test-access-token")
    expect(createObjectURL).toHaveBeenCalledTimes(1)
    // Se usa el nombre de Content-Disposition.
    expect(downloads).toEqual(["remito-final.pdf"])

    // Un tipo no admitido no llega al backend.
    const input = screen.getByLabelText("Archivo")
    await user.upload(input, new File(["x"], "virus.exe", { type: "application/x-msdownload" }))
    await user.click(screen.getByRole("button", { name: "Subir evidencia" }))
    expect(await screen.findByText(/Tipo de archivo no admitido/)).toBeInTheDocument()
    expect(api.calls("POST /receipts/r-1/evidences")).toHaveLength(0)

    const photo = new File(["img"], "pallet.png", { type: "image/png" })
    await user.upload(input, photo)
    await user.type(screen.getByLabelText("Descripción"), "Pallet dañado")
    await user.click(screen.getByRole("button", { name: "Subir evidencia" }))
    await waitFor(() => expect(api.calls("POST /receipts/r-1/evidences")).toHaveLength(1))

    const request = api.spy.mock.calls.find(
      ([url, init]) => String(url).endsWith("/receipts/r-1/evidences") && init?.method === "POST"
    )
    const body = request?.[1]?.body
    expect(body).toBeInstanceOf(FormData)
    expect((body as FormData).get("file")).toBeInstanceOf(File)
    expect(((body as FormData).get("file") as File).name).toBe("pallet.png")
    expect((body as FormData).get("description")).toBe("Pallet dañado")
    // El navegador define el Content-Type multipart con su boundary.
    expect(new Headers(request?.[1]?.headers).get("Content-Type")).toBeNull()
    expect(
      within(screen.getByRole("table", { name: "Evidencias" })).getByText("remito.pdf")
    ).toBeInTheDocument()
  })
})
