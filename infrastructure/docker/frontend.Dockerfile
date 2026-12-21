# syntax=docker/dockerfile:1
# Frontend de TRACE (React + Vite). Contexto de build: ./frontend
#   dev  -> servidor de desarrollo de Vite (usado por compose.yaml)
#   prod -> nginx sirviendo el build estático con fallback SPA y proxy /api/ al backend.
#           Requiere el contexto con nombre "nginx-config" (infrastructure/docker), p. ej.:
#           docker build -f infrastructure/docker/frontend.Dockerfile --target prod \
#             --build-context nginx-config=infrastructure/docker frontend
#           (en Compose: build.additional_contexts: { nginx-config: ./infrastructure/docker })

FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
# El secreto opcional "ca_cert" permite confiar en la CA de un proxy corporativo sin
# incorporarla a la imagen:  docker build --secret id=ca_cert,src=/ruta/ca.crt ...
RUN --mount=type=cache,target=/root/.npm \
    --mount=type=secret,id=ca_cert,required=false \
    if [ -f /run/secrets/ca_cert ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca_cert; fi \
    && npm ci --no-audit --no-fund

FROM deps AS dev
ENV NODE_ENV=development
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

FROM deps AS build
ARG VITE_API_URL=/api/v1
ENV VITE_API_URL=${VITE_API_URL}
COPY . .
COPY --from=nginx-config csp-hashes.mjs /tmp/csp-hashes.mjs
RUN npm run build \
    && node /tmp/csp-hashes.mjs dist/index.html > /app/csp-hashes.conf

# nginx-unprivileged: corre como usuario no root (uid 101) y escucha en 8080.
FROM nginxinc/nginx-unprivileged:1.27-alpine AS prod
COPY --from=build /app/dist /usr/share/nginx/html
COPY --from=build /app/csp-hashes.conf /etc/nginx/snippets/trace-csp-hashes.conf
COPY --from=nginx-config security-headers.conf /etc/nginx/snippets/trace-security-headers.conf
COPY --from=nginx-config nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
