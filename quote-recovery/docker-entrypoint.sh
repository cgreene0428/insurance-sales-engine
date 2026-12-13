#!/bin/sh
# The host mounts the persistent disk at /data owned by root. Give it to the
# app user, then drop root before starting the service.
set -e
if [ "$(id -u)" = "0" ]; then
  mkdir -p /data && chown -R qr /data
  exec setpriv --reuid=qr --regid=qr --init-groups "$@"
fi
exec "$@"
