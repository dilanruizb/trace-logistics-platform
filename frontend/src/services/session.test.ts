import { afterEach, describe, expect, it } from "vitest"

import {
  clearSession,
  csrfHeaders,
  getAccessToken,
  getSessionSnapshot,
  readCsrfToken,
  resetSession,
  setSession,
  subscribeSession,
} from "@/services/session"
import { clearCsrfCookie, setCsrfCookie } from "@/test/fetch-mock"
import { authResponse } from "@/test/render"

describe("session", () => {
  afterEach(() => {
    clearCsrfCookie()
    resetSession()
  })

  it("arranca restaurando, guarda el token en memoria y notifica a los suscriptores", () => {
    resetSession()
    expect(getSessionSnapshot()).toEqual({ status: "restoring", user: null, endReason: null })
    let notified = 0
    const unsubscribe = subscribeSession(() => notified++)

    setSession(authResponse({}, "tok"))

    expect(getAccessToken()).toBe("tok")
    expect(getSessionSnapshot().status).toBe("authenticated")
    expect(notified).toBe(1)
    expect(localStorage.length).toBe(0)
    expect(sessionStorage.length).toBe(0)
    unsubscribe()
  })

  it("clearSession descarta el token y registra el motivo", () => {
    setSession(authResponse())
    clearSession("expired")
    expect(getAccessToken()).toBeNull()
    expect(getSessionSnapshot()).toEqual({ status: "anonymous", user: null, endReason: "expired" })
  })

  it("lee la cookie CSRF (URL-encoded) y arma la cabecera", () => {
    expect(readCsrfToken()).toBeNull()
    expect(csrfHeaders()).toEqual({})

    setCsrfCookie("a%2Bb")

    expect(readCsrfToken()).toBe("a+b")
    expect(csrfHeaders()).toEqual({ "X-CSRF-TOKEN": "a+b" })
  })
})
