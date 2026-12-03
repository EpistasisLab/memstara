#!/bin/sh
# The sourced settings file supplies the database environment before control passes to the
# database process.
set -eu
. /settings/postgres.env
exec /usr/local/bin/docker-entrypoint.sh "$@"
