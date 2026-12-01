FROM node:20-slim AS build
WORKDIR /app
# npm ci installs exactly what package-lock.json pins, so the same commit always builds the same frontend. npm install
# ignored the lockfile and took whatever was newest, which broke the 349f163 deploy two minutes after a rollup release.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Optional basemap baked into the bundle: a MapLibre style URL (empty = OpenFreeMap "liberty"),
# or raster tiles instead when VITE_BASEMAP_TILES is set.
ARG VITE_BASEMAP_STYLE=""
ARG VITE_BASEMAP_TILES=""
ENV VITE_BASEMAP_STYLE=$VITE_BASEMAP_STYLE \
    VITE_BASEMAP_TILES=$VITE_BASEMAP_TILES
# Optional request timeouts in ms baked into the bundle (empty = 12000 route, 5000 heatmap).
ARG VITE_ROUTE_TIMEOUT_MS=""
ARG VITE_SURFACE_TIMEOUT_MS=""
ENV VITE_ROUTE_TIMEOUT_MS=$VITE_ROUTE_TIMEOUT_MS \
    VITE_SURFACE_TIMEOUT_MS=$VITE_SURFACE_TIMEOUT_MS
# Optional testing tools (empty = off in this production build): the "Uji navigasi" panel
# (true/false) and the GPS spoofer ?lokasi / ?simulasi (on/off). Only for test or demo builds.
ARG VITE_NAV_TEST_PANEL=""
ARG VITE_GPS_SPOOF=""
ENV VITE_NAV_TEST_PANEL=$VITE_NAV_TEST_PANEL \
    VITE_GPS_SPOOF=$VITE_GPS_SPOOF
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
# nginx:alpine renders /etc/nginx/templates/*.template with envsubst at start
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY docker-entrypoint.d/05-proxy-token.envsh /docker-entrypoint.d/05-proxy-token.envsh
RUN chmod +x /docker-entrypoint.d/05-proxy-token.envsh
# Defaults for local compose; on Railway set
# GATEWAY_UPSTREAM=http://${{gateway.RAILWAY_PRIVATE_DOMAIN}}:${{gateway.PORT}}.
# Railway injects PORT for the public domain.
# GATEWAY_PROXY_TOKEN: the gateway's token (Secret Manager gateway-proxy-token on GCP), so the gateway trusts the
# browser address passed in X-Sippolusi-Client-IP. Empty: not sent, and the gateway keys on its X-Forwarded-For.
# FRONTEND_CLIENT_ADDRESS_HEADER: X-Forwarded-For on Cloud Run, X-Real-IP on Railway (default.conf.template).
ENV PORT=80 \
    GATEWAY_UPSTREAM=http://gateway:8080 \
    GATEWAY_PROXY_TOKEN="" \
    FRONTEND_CLIENT_ADDRESS_HEADER=X-Forwarded-For \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
EXPOSE 80
