# Deploying Kinshift

One Fly.io machine (Singapore) runs the container; the database is a free
Supabase Postgres in the same region. About $3.69 a month for the machine.

Not yet tried end to end. Steps marked (unverified) rest on the hosts' docs,
not on a run.

## Try the container on a laptop first

With the dev database running (`./scripts/dev-db.sh start`):

    docker build -t kinshift:local .
    docker run --rm -p 8770:8080 \
      -e KINSHIFT_DATABASE_URL=postgresql+asyncpg://kinshift_app@host.docker.internal:54329/kinshift \
      -e KINSHIFT_MIGRATIONS_URL=postgresql+asyncpg://kinshift_owner@host.docker.internal:54329/kinshift \
      kinshift:local

Then open http://localhost:8770. This has been run, with the browser tests
passing against it.

## What only the owner does

Accounts, the card, passwords and secrets. Use a personal email, never a work
one. Nobody else, including an assistant, should see the passwords.

### 1. Database (Supabase)

1. Create a project in the **Singapore** region. Save the database password
   it asks for in a password manager.
2. In Settings, turn the **Data API off**. Kinshift does not use it.
3. Open the SQL editor, paste `scripts/hosted-db-setup.sql`, replace
   `CHANGE_ME` with a second long random password, and run it.
4. Press **Connect** and copy the **Session pooler** host (port 5432). It looks
   like `aws-N-ap-southeast-1.pooler.supabase.com`, and cannot be guessed.

The two addresses the app needs, with `REF` the project's reference, `HOST`
the pooler host, and any special characters in a password percent-encoded:

    KINSHIFT_MIGRATIONS_URL = postgresql+asyncpg://postgres.REF:PASSWORD_1@HOST:5432/postgres?ssl=require
    KINSHIFT_DATABASE_URL   = postgresql+asyncpg://kinshift_app.REF:PASSWORD_2@HOST:5432/postgres?ssl=require

Use the session pooler, not the direct address (IPv6 only on the free plan)
and not the transaction pooler on port 6543 (it breaks prepared statements).

### 2. Machine (Fly.io)

    brew install flyctl
    fly auth signup
    fly launch --no-deploy --copy-config

If the name `kinshift` is taken, accept the one offered; the address becomes
`https://THAT-NAME.fly.dev`. Then set the two secrets. Typed like this they
do not end up in your shell history:

    fly secrets set --stage KINSHIFT_MIGRATIONS_URL="$(read -rs v; echo "$v")"
    fly secrets set --stage KINSHIFT_DATABASE_URL="$(read -rs v; echo "$v")"

(Each waits silently: paste the address, press Return.)

## Deploy

    fly deploy

The container runs the migrations, then starts the app. If a migration fails
the app does not start and Fly keeps the previous version running.

## Check it

    curl https://APP.fly.dev/api/health          # {"ok":true,"worker":"running"}
    cd web && KINSHIFT_BASE_URL=https://APP.fly.dev npm run e2e

Then by hand (spec 003, check 26): the landing page to a confirmed
replacement, timed against 60 seconds; the no-show button; a chat as a
caregiver; the page on a phone.

## Known limits

- Sandbox limits are kept in memory, so they are right only with one machine
  and reset on every deploy.
- A free Supabase project pauses after a week with no activity. The worker
  checks for jobs every moment the machine is up, which should count as
  activity (unverified).
- Whether a visitor can forge `Fly-Client-IP` is not stated in Fly's docs.
  If they can, the per-visitor limit can be dodged; the total limit still holds.
- (unverified) That the migrations run cleanly as Supabase's `postgres` role.
