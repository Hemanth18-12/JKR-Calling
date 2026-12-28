# Render migration recovery

## Deployment log diagnosis

A successful build followed by `psycopg.OperationalError: failed to resolve host` means the migration process could not connect to its configured PostgreSQL endpoint. Installing more dependencies or relaxing the migration gate does not repair a stale hostname.

Alembic selects its connection in this exact order:

1. `MIGRATIONS_DATABASE_URL_SYNC`
2. `DATABASE_URL_SYNC`
3. `DATABASE_URL`

The API itself uses `DATABASE_URL`. In particular, an older deployment that served successful database queries can have a usable runtime URL even while migration startup fails on a stale override. Different private/public or direct/pooler endpoints may legitimately refer to the same database, so the diagnostic warns without switching them.

## Recovery steps

- Locate the **existing database with the application's data** in the relevant PostgreSQL provider dashboard; preserve and verify its backups first. Never delete/re-create the database to fix DNS.
- In the Render API service's Environment settings, check the key printed by the new migration diagnostic. Verify its exact connection URL against the intended existing database. Use a current same-account/same-region Render internal endpoint, or an actual external endpoint with the provider's TLS settings. Do not guess a public DNS suffix.
- Use a migration URL with appropriate DDL and role-management privileges. The runtime URL should keep its separate, least-privileged application role. Do not simply point migrations at an RLS-restricted or unrelated database to make deployment pass.
- Correct the stale value. If intentionally removing an override, verify that the remaining selected URL points to the same database and has the required privileges **before** saving.
- Deploy again. The migration target is now logged by source variable, hostname, port and database name without the password, username or query options. Connection errors are classified without raw driver errors. A failed migration still stops deployment; demo data is not seeded automatically.
- Use `uv run --no-sync alembic -c ../../packages/db/alembic.ini upgrade head` before starting the API. The build already installs both production packages; the new Blueprint's start command avoids reinstalling packages or adding dev dependencies at boot. If the service is managed with a manually configured start command, ensure it matches `render.yaml`.

After deployment, review the migration log for a successful upgrade, verify the API's `/health` and `/health/db` endpoints, check existing workspaces/contacts, and only then exercise authorized provider/test calls. These health checks are necessary but do not prove live voice providers or WhatsApp work; verify them independently.

Keep all URL values in the dashboard or a secure secret manager, not GitHub issues, terminal screenshots, or chat. This code doesn't change the production connection values or execute migrations against production.
