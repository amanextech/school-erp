#!/bin/sh
# Recovery only: sets root@localhost back to the password in the secrets folder.
#
# Run it inside a temporary MariaDB started on the stopped database's volume with
# --skip-grant-tables --skip-networking (the commands are in backend/README.md).
# The password goes through standard input, never a command line.
set -e

attempts=0
until mariadb -uroot -e 'SELECT 1' >/dev/null 2>&1; do
    attempts=$((attempts + 1))
    [ "$attempts" -lt 60 ] || { echo 'MariaDB did not start.' >&2; exit 1; }
    sleep 1
done

printf "FLUSH PRIVILEGES; ALTER USER 'root'@'localhost' IDENTIFIED BY '%s';\n" \
    "$(cat /run/secrets/mariadb-root-password)" | mariadb -uroot
echo 'root@localhost matches the secret file again.'
