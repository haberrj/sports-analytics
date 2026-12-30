# Running Sports Analytics

Development, staging and production each need an independent project name, host, volume set, account server, provider credentials and secrets. Never use live records in staging. The existing deploy workflow runs on a push to master. Keep this branch separate until the offline migration and launch checklist have been rehearsed.

## Start a fresh local environment

Run `python scripts/local_env.py` once. It creates a private development .env with fresh keys and refuses to replace an existing file. Run `docker compose up -d --build` and `docker compose ps -a`. The development override publishes the site on 127.0.0.1 port 8001 and the sports database on loopback port 5432. The account server stays internal. Use `docker compose exec web python src/manage.py createsuperuser --database=accounts` to bootstrap staff. For a test verification email, open the matching file in /tmp/dev-mail inside the development worker. These files contain private, short-lived links. Destroy the development container when done.

The certificate service writes one key per database and a read-only public trust bundle. Both PostgreSQL 17 instances initialize non-superuser application roles, allow TLS connections and keep their own storage. A one-shot migration service migrates accounts and sports in order and checks isolation. Web starts after it succeeds. The worker starts once web is healthy. A completed certificate or migration job should have exit status zero. Do not copy the development override to production.

## Prepare a server

Supply every secret from a deployment secret store or a protected environment file outside version control. The required variables are DJANGO_SECRET_KEY (50+ random characters), DATA_KEYS (comma-separated Fernet keys, newest first), POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, DB_ADMIN_PASSWORD, ACCOUNT_DB_NAME, ACCOUNT_DB_USER, ACCOUNT_DB_PASSWORD and ACCOUNT_ADMIN_PASSWORD. The database services alone receive bootstrap administrator passwords. Select distinct role names, neither named bootstrap. Set ALLOWED_HOSTS, PUBLIC_URL (canonical HTTPS origin), ENVIRONMENT and CLOUDFLARE_TUNNEL_TOKEN. Use a separate deployment project and TLS certificates per environment. Mount encrypted disks for all data, logs and keys. Disk encryption and key escrow are operator responsibilities.

Production Compose sets DJANGO_PRODUCTION=true and keeps debug off. Use the base file explicitly. Keep the origin private. Terminate HTTPS at the trusted Cloudflare Tunnel, preserve Host, overwrite forwarding headers, prevent direct client access and bypass caching for private pages. Disable request bodies, tokens, full paths and query strings in proxy logs. Configure log deletion. The application serves its own static assets and gives each web request a correlation ID. Production checks deliberately leave HSTS subdomains and preloading off until the domain owner validates every affected host.

The [platform configuration](platform.md) covers worker, rights, email and feature flags. Complete the [privacy and launch review](launch.md) before enabling public registration, commercial functionality or outbound links.

## Upgrade from the original single database

1. Stop writers, including scheduled commands, and fence the tunnel. Keep an encrypted, tested backup of the original database and previous image and keys. Do not attach the new services directly to the sole live volume. Prepare two fresh databases with separate roles. Run the new migration command on the private database only. Check both versions support the migration.
2. Use a restored, disconnected copy of the pre-vault database as default with an empty migrated accounts database as the private destination. Run `python src/manage.py private_data import-legacy` with that isolated configuration. The transaction copies user IDs, password hashes, active and staff status, encrypted contact fields and historical preferences and records. It preserves snapshot references and dates. It rejects a populated target. Regrant only approved role and group memberships, invalidate old sessions and reverify imported contact addresses. Reconcile all users, exports, counts and balances. With a previously upgraded single-database installation containing vault records, restore the complete private schema and data from its encrypted dump instead of running this legacy importer.
3. Restore only sports tables and their sequences to the new sports database. Exclude django_session, django_admin_log, django_content_type, auth_*, vault_*, betting_preferences and betting_trackedbet. For an original dump preserve django_migrations, then migrate default with both servers configured. Never import sessions. Run `python src/manage.py check_partition`, `python src/manage.py check --deploy` and a private smoke test. Verify the app roles cannot access each other’s server. The Compose migration gate rejects residual legacy tables or privileged runtime roles.
4. Switch only after reconciliation. For a failed rehearsal discard the isolated targets. For a failed cutover, stop writes, restore the previous matching image, data and key set, then reconcile any post-cutover changes before reopening. Never combine two independent versions of the ledger. Retire the pre-cutover archive under the retention policy and replay deletion requests after a recovery.

The [Django router](https://docs.djangoproject.com/en/5.2/topics/db/multi-db/) keeps auth, permissions, admin history, sessions and vault together. The public database has no foreign keys into the private one. Ledger and favorite references to public data are scalar IDs. The application has credentials for both databases, so isolation does not protect against a compromised application process.

## Rotation and backups

Generate a new data key with `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` in a secure console. Escrow it, prepend it to DATA_KEYS, restart all readers, stop writers, run `python src/manage.py private_data rotate` and verify decryption with the new key alone on an isolated copy. Change Django signing keys separately. Expire sessions and links when rotating signing keys. Retain old data keys offline until their last backup expires. A lost key cannot be recovered from PostgreSQL. Renew the self-signed database certificates before one year. Schedule downtime, back up certificate volumes, provision new empty certificate and trust volumes, run the certificate service and restart databases and all clients together. Verify check_partition. Keep the data volumes intact.

Target a six-hour recovery point and four-hour recovery time. Measure both before release. On a dedicated host schedule `bash scripts/recovery.sh backup` every six hours. Point BACKUP_DIRECTORY to a monitored, private off-site mount and verify the mount is present before each run. Provision a separate recovery identity with age-keygen in secure storage. Set BACKUP_RECIPIENT to the verified public age key. The backup host needs no decryption key. Each pg_dump stream is encrypted before file creation and a completed directory appears only after both succeed. Quiesce writes for a coordinated cutover backup. Routine snapshots are sequential, so reconcile snapshot IDs across the pair. For managed databases set SOURCE_MODE=services and supply two verified TLS libpq profiles named sports_backup_db and sports_backup_accounts. Protect the service and password files.

Alert on backup failure, incomplete directories or newest completed snapshot older than six hours. Keep immutable copies independent of the application account. Run `CONFIRM_RETENTION=35-days bash scripts/recovery.sh expire` from the retention host after validating the restore window. It removes only the named files in matching backup directories older than 35 days.

Monthly and before schema changes, use a locked down recovery host with encrypted scratch storage, matching PostgreSQL tools, age, OpenSSL and an unprivileged user. Mount the archive read-only. Set RECOVERY_IDENTITY to the offline identity file and run `bash scripts/recovery.sh drill sports-YYYYMMDDTHHMMSSZ`. The drill checks integrity, decrypts to pg_restore, verifies the two schemas in a new loopback-only cluster and discards it. It cannot target production. Separately test encrypted field reads, aggregate counts and private export with the corresponding DATA_KEYS. For actual recovery restore to fresh isolated servers, verify, apply outstanding erasure requests, reset sequences and permissions, rotate sessions and use the cutover procedure above. Inspect failed scratch directories and remove them securely.

## Release and rollback

Use `python scripts/check_release.py --config-only` for topology checks. On a Docker host run `python scripts/check_release.py` for a disposable staging project with no public ports, production settings, verified TLS, both migrations, isolated worker check, health, static assets and persistence through restart and recreation. The probe never activates the tunnel. The current master workflow can deploy automatically. Complete the migration first, review the exact image and ensure a verified backup exists before any master push.

For an approved release, pin WEB_IMAGE to the release commit and run the following from the matching checkout.

```sh
docker compose -f docker-compose.yml --profile production config --quiet
docker compose -f docker-compose.yml pull web
docker compose -f docker-compose.yml up -d --no-build --wait web
docker compose -f docker-compose.yml exec -T web python src/manage.py check --deploy
docker compose -f docker-compose.yml --profile production up -d --no-build --wait
docker compose -f docker-compose.yml --profile production ps -a
```

Verify the public HTTPS hostname, health, status, protected sign-in, safety defaults and latest worker results. Keep the previous image and archive available. For an app-only regression stop writers and revert WEB_IMAGE after checking schema compatibility. For an incompatible migration follow the paired restore procedure. Never remove named volumes to resolve startup problems.
