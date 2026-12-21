#!/usr/bin/env bash
# Escaneo de secretos (equivalente simple a gitleaks, sin dependencias): árbol de trabajo + historia git.
#   infrastructure/scripts/scan-secrets.sh          # sale con 1 si encuentra algo
# Patrones de alta confianza (claves de nube, tokens, llaves privadas, JWT embebidos) en todo el repo y
# asignaciones literales de password/secret/token/api_key FUERA de pruebas y ejemplos.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

HIGH='(AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{30,}|gho_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{32,}|AIza[0-9A-Za-z_-]{35}|eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,})'
ASSIGN='(password|passwd|secret|api[_-]?key|token)[A-Za-z_]*["'"'"']?[[:space:]]*[:=][[:space:]]*["'"'"'][A-Za-z0-9+/_.!@#%^&*-]{12,}["'"'"']'
EXCLUDE_ASSIGN='(^|/)(tests?|e2e|__tests__)/|\.test\.[tj]sx?:|\.spec\.[tj]sx?:|conftest|\.example|package-lock|docs/|compose\.ya?ml|config\.py'
fail=0

echo "== Archivos sensibles versionados"
tracked="$(git ls-files | grep -Ei '(^|/)\.env($|\.)|\.pem$|\.key$|id_rsa|credentials\.json' | grep -Ev '\.example$' || true)"
[ -z "$tracked" ] || { echo "$tracked"; fail=1; }

echo "== Árbol de trabajo (patrones de alta confianza)"
if git ls-files -co --exclude-standard | grep -v 'package-lock.json' | xargs grep -InE "$HIGH" 2>/dev/null; then fail=1; fi

echo "== Árbol de trabajo (asignaciones literales fuera de pruebas)"
if git ls-files -co --exclude-standard | grep -v 'package-lock.json' | xargs grep -InEi "$ASSIGN" 2>/dev/null \
   | grep -Ev "$EXCLUDE_ASSIGN" | grep -Ev 'change-me|ci-only|noqa: S10[56]'; then fail=1; fi

echo "== Historia git (líneas añadidas, patrones de alta confianza)"
if git log -p --all --no-color 2>/dev/null | grep -E '^\+[^+]' | grep -InE "$HIGH" | cut -c1-160; then fail=1; fi

if [ "$fail" -eq 0 ]; then echo "OK: sin hallazgos."; else echo "HALLAZGOS: revisar y rotar cualquier credencial real."; fi
exit "$fail"
