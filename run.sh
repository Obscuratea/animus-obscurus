#!/bin/sh
# Start Animus Obscurus and open it in the browser. Extra options are passed on (for example --data DIR).
cd "$(dirname "$0")" || exit 1
exec python3 server.py 8765 --open "$@"
