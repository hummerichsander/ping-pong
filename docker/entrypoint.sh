#!/bin/sh
# Migrate the database, then serve. ROOT_PATH goes to uvicorn, which passes it on as the ASGI root_path.
set -eu

data_dir=/data
if [ ! -w "$data_dir" ]; then
    echo "error: $data_dir is not writable by uid $(id -u). Mount a volume the container user can write to" \
        "(for a bind mount: chown 10001 on the host directory)." >&2
    exit 1
fi

alembic upgrade head

exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 \
    --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}" --root-path "${ROOT_PATH:-}"
