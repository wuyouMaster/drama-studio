#!/bin/bash
cd "$(dirname "$0")" || exit 1
OPEN_BROWSER=1 exec ./scripts/dev.sh
