# Web service: the Next.js API together with the app's web build, served from one origin.
# Build from the repository root: docker build -f web-api/Dockerfile .
FROM node:22-slim AS app
WORKDIR /src/mobile
COPY mobile/package.json mobile/package-lock.json ./
# npm ci runs scripts/postinstall.js.
COPY mobile/scripts ./scripts
RUN npm ci --no-audit --no-fund
COPY mobile ./
# Public client configuration: every visitor's browser receives these values.
ARG EXPO_PUBLIC_FIREBASE_API_KEY
ARG EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN
ARG EXPO_PUBLIC_FIREBASE_PROJECT_ID
ARG EXPO_PUBLIC_FIREBASE_TENANT_ID_SPORTREEL
RUN test -n "$EXPO_PUBLIC_FIREBASE_API_KEY" && test -n "$EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN" \
    && test -n "$EXPO_PUBLIC_FIREBASE_PROJECT_ID" && test -n "$EXPO_PUBLIC_FIREBASE_TENANT_ID_SPORTREEL" \
    || (echo "Firebase build arguments are required, or nobody can sign in" >&2; exit 1)
RUN CI=1 EXPO_NO_TELEMETRY=1 npx expo export --platform web

FROM node:22-slim AS web
WORKDIR /src/web-api
ENV NEXT_TELEMETRY_DISABLED=1
COPY web-api/package.json web-api/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web-api ./
COPY --from=app /src/mobile/dist /src/mobile/dist
RUN npm run sync-spa && npm run build && npm prune --omit=dev --no-audit --no-fund && rm -rf .next/cache

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=8080
COPY --from=web --chown=node:node /src/web-api/package.json /src/web-api/next.config.mjs ./
COPY --from=web --chown=node:node /src/web-api/node_modules ./node_modules
COPY --from=web --chown=node:node /src/web-api/public ./public
COPY --from=web --chown=node:node /src/web-api/.next ./.next
USER node
EXPOSE 8080
CMD ["node", "node_modules/next/dist/bin/next", "start", "-H", "0.0.0.0"]
