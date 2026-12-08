#!/bin/sh
# Starts as root only to make sure /data (the folder compose mounts from the
# host) exists and belongs to FINANCEER_UID:FINANCEER_GID, then runs the app as
# that user. Without this, Docker creates a missing ./data on the host as root
# and the app cannot write its database.
set -e

uid="${FINANCEER_UID:-1000}"
gid="${FINANCEER_GID:-1000}"

if [ "$(id -u)" = "0" ]; then
    mkdir -p /data
    chown "$uid:$gid" /data
    exec setpriv --reuid="$uid" --regid="$gid" --clear-groups -- "$@"
fi

exec "$@"
