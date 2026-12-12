#!/bin/sh
# Start the browser server with the Node and Playwright package bundled in the Python driver.
set -eu
DRV="$(python3 -c 'import os, playwright; print(os.path.join(os.path.dirname(playwright.__file__), "driver"))')"
export PW_PKG="$DRV/package"
exec "$DRV/node" /browser/serve.js
