// Caddy exactly as its authors build it (cmd/caddy/main.go in v2.11.9), compiled here so that
// security fixes in Go and in its libraries do not have to wait for Caddy's next release.
package main

import (
	_ "time/tzdata"

	caddycmd "github.com/caddyserver/caddy/v2/cmd"

	_ "github.com/caddyserver/caddy/v2/modules/standard"
)

func main() {
	caddycmd.Main()
}
