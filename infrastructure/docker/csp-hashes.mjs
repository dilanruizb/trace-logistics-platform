// Genera un fragmento de nginx con los hashes SHA-256 de los <script> inline de index.html,
// para permitirlos en la Content-Security-Policy sin usar 'unsafe-inline'.
// Uso (etapa "build" de frontend.Dockerfile):  node csp-hashes.mjs dist/index.html > csp-hashes.conf
import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"

const file = process.argv[2]
if (!file) {
  console.error("uso: node csp-hashes.mjs <index.html>")
  process.exit(2)
}
const html = readFileSync(file, "utf8")
const hashes = []
for (const match of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
  const [, attrs, body] = match
  if (/\bsrc\s*=/i.test(attrs) || body.length === 0) continue
  hashes.push(`'sha256-${createHash("sha256").update(body, "utf8").digest("base64")}'`)
}
process.stdout.write(`# Generado en el build: hashes CSP de los scripts inline de index.html.\n`)
process.stdout.write(`set $trace_csp_script_hashes "${hashes.join(" ")}";\n`)
