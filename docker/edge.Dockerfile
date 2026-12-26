# The public-facing web server (Caddy) for a deployment. The official image is the base; its
# program is replaced by the same source built with patched parts (docker/edge/go.mod). go.sum
# holds the hash of every part, so a build uses these exact ones or stops.
# When an official release passes the image scan by itself, go back to it.
FROM golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
WORKDIR /src
COPY docker/edge/go.mod docker/edge/go.sum ./
RUN go mod download && go mod verify
COPY docker/edge/main.go ./
RUN CGO_ENABLED=0 go build -mod=readonly -trimpath -ldflags="-s -w" -o /caddy .

FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
RUN apk upgrade --no-cache
COPY --from=build /caddy /usr/bin/caddy
