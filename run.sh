#!/usr/bin/env bash
# Usage: ./run.sh > result.json
set -euo pipefail
cd "$(dirname "$0")"
IMAGE="${IMAGE:-postgres:19@sha256:a3b48114862b375a73475637947e96ac529f8833eb805f85e9b3c7257e5f03e8}"
docker run -d --rm --name treelab -e POSTGRES_HOST_AUTH_METHOD=trust "$IMAGE" -c shared_buffers=512MB -c autovacuum=off >/dev/null
trap 'docker stop treelab >/dev/null' EXIT
until docker exec treelab psql -h 127.0.0.1 -U postgres -c 'select 1' >/dev/null 2>&1; do sleep 1; done
docker exec -i treelab psql -U postgres -q < setup.sql >&2
python3 measure.py
