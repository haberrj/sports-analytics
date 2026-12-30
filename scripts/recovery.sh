#!/usr/bin/env bash
# Encrypt each stream before writing to the off-site mount. No production restore target.
set -euo pipefail
umask 077
COPY_ROOT=${BACKUP_DIRECTORY:?Use a dedicated encrypted off-site backup mount}
[[ "$COPY_ROOT" == /* && "$COPY_ROOT" != / && -d "$COPY_ROOT" ]] || exit 2

dump_db() {
    if [[ "${SOURCE_MODE:-compose}" == services ]]; then
        pg_dump -Fc --no-owner --no-acl "service=sports_backup_$1"
    else
        docker compose -f docker-compose.yml exec -T "$1" sh -ec \
            'pg_dump -Fc --no-owner --no-acl -U "$POSTGRES_USER" "$POSTGRES_DB"'
    fi
}

case "${1:-}" in
backup)
    recipient=${BACKUP_RECIPIENT:?Use the verified full age public key for the offline recovery identity}
    [[ "$recipient" =~ ^age1[a-z0-9]{58}$ ]] || exit 2
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    dir="$COPY_ROOT/.pending-$stamp"
    mkdir "$dir"
    for service in db accounts; do
        dump_db "$service" | age --recipient "$recipient" \
             --output "$dir/$service.dump.age"
    done
    (cd "$dir" && sha256sum *.dump.age > checksums)
    mv -T "$dir" "$COPY_ROOT/sports-$stamp"
    echo "Completed sports-$stamp"
    ;;
expire)
    # Explicit, separate operation. Only matching snapshots on the dedicated mount.
    [[ "${CONFIRM_RETENTION:-}" == 35-days ]] || exit 2
    for dir in "$COPY_ROOT"/sports-????????T??????Z; do
        [[ -d "$dir" && ! -L "$dir" && -f "$dir/checksums" ]] || continue
        if [[ -n $(find "$dir" -maxdepth 0 -mtime +35 -print) ]]; then
            rm -- "$dir"/{accounts.dump.age,db.dump.age,checksums}
            rmdir -- "$dir"
        fi
    done
    ;;
drill)
    [[ "${2:-}" =~ ^sports-[0-9]{8}T[0-9]{6}Z$ ]] || exit 2
    dir="$COPY_ROOT/$2"
    (cd "$dir" && sha256sum --check checksums)
    work=$(mktemp -d)
    unset PGHOSTADDR PGSERVICE PGSERVICEFILE PGOPTIONS PGPASSFILE PGDATABASE PGUSER
    export PGHOST=127.0.0.1 PGPORT=${DRILL_PORT:-55439} PGSSLMODE=disable PGUSER=drill
    [[ "$PGPORT" =~ ^[0-9]{4,5}$ ]] || exit 2
    openssl rand -hex 32 > "$work/secret"
    export PGPASSWORD
    PGPASSWORD=$(cat "$work/secret")
    initdb -D "$work/data" --auth-local=reject --auth-host=scram-sha-256 -U "$PGUSER" --pwfile="$work/secret" --no-locale -E UTF8 >/dev/null
    pg_ctl -D "$work/data" -o "-h 127.0.0.1 -p $PGPORT -k ''" -l "$work/log" start
    cleanup_drill() {
        pg_ctl -D "$work/data" stop -m fast && rm -rf -- "$work"
    }
    trap cleanup_drill EXIT
    for service in db accounts; do
        createdb "$service"
        age --decrypt -i "${RECOVERY_IDENTITY:?Provide the offline age identity file}" "$dir/$service.dump.age" | \
            pg_restore --no-owner --no-acl --exit-on-error -d "$service"
    done
    psql -X -v ON_ERROR_STOP=1 -d db -c 'SELECT count(*) FROM games_game'
    psql -X -v ON_ERROR_STOP=1 -d accounts -c 'SELECT count(*) FROM vault_account'
    [[ $(psql -XAt -d accounts -c "SELECT to_regclass('public.games_game') IS NULL") == t ]]
    [[ $(psql -XAt -d db -c "SELECT to_regclass('public.vault_account') IS NULL") == t ]]
    echo "Isolated restoration passed"
    ;;
*) echo "Use backup, expire or drill <snapshot>" >&2; exit 2 ;;
esac
