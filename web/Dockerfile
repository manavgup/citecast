FROM node:22-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
# Where this app passes the browser's calls on to. It is fixed when the app is built.
ARG API_ADDRESS=http://api:8000
ENV API_ADDRESS=$API_ADDRESS
# A company's own certificate, if one was put there (docs/try-your-own-document.md). npm works
# without it, and says that the file is missing.
COPY --from=certificates . /certificates
ENV NODE_EXTRA_CA_CERTS=/certificates/company.crt
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
USER node
CMD ["node", "server.js"]
