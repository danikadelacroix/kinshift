# Deploying Kinshift

Kinshift runs on Azure, paid for by the owner's Azure for Students credit
($100 to use within 12 months).

| Piece | What | Cost |
|---|---|---|
| Machine | One small Linux machine (B2ats v2, 1 GB) in India South Central. It runs two containers: the app, and Caddy in front of it for HTTPS | Free hours for 12 months; its public address and disk come out of the credit |
| Database | Azure Database for PostgreSQL (B1ms, 32 GB), reachable only from the machine's address, TLS only | Free hours for 12 months |
| Image | Built by CI after the checks pass on `main`, published to `ghcr.io/anushkarajput-dev/kinshift` | Free |

The subscription allows only a few regions; India South Central is the one in
India.

## Try the container on a laptop first

With the dev database running (`./scripts/dev-db.sh start`):

    docker build -t kinshift:local .
    docker run --rm -p 8770:8080 \
      -e KINSHIFT_DATABASE_URL=postgresql+asyncpg://kinshift_app@host.docker.internal:54329/kinshift \
      -e KINSHIFT_MIGRATIONS_URL=postgresql+asyncpg://kinshift_owner@host.docker.internal:54329/kinshift \
      kinshift:local

Then open http://localhost:8770.

## Create everything, once

    az login
    ./scripts/azure-create.sh

It makes a resource group called `kinshift`, the machine, the database server,
two database roles and the database. It can be run again safely: each step is
skipped if its result exists.

**Passwords.** The script makes three random passwords (server admin, owner
role, app role), sends them straight to Azure and to the machine, and never
prints them or writes them on the laptop. The owner and app passwords live
only in `/opt/kinshift/.env` on the machine (readable by one user). The admin
password is kept nowhere; if it is ever needed, set a new one with
`az postgres flexible-server update --admin-password`.

**Access to the machine** is by an SSH key made for this purpose,
`~/.ssh/kinshift_azure`. Whoever holds that file can deploy.

## Deploy

Push to `main`, wait for CI to go green (it publishes the image), then:

    ./scripts/deploy.sh

It copies `deploy/compose.yml` and `deploy/Caddyfile` to the machine, pulls the
new image and restarts. The container runs the migrations as the owner role
before the app starts as the app role. If a migration fails the container
exits and Docker keeps retrying it; the site is down until that is fixed
(a plain machine has no "keep the old version" as a managed host would).

## Check it

    curl https://kinshift.indiasouthcentral.cloudapp.azure.com/api/health
    cd web && KINSHIFT_BASE_URL=https://kinshift.indiasouthcentral.cloudapp.azure.com npm run e2e

Then by hand (spec 003, check 26): the landing page to a confirmed
replacement, timed against 60 seconds; the no-show button; a chat as a
caregiver; the page on a phone.

## Look inside

    ssh -i ~/.ssh/kinshift_azure kinshift@kinshift.indiasouthcentral.cloudapp.azure.com
    cd /opt/kinshift && docker compose ps && docker compose logs --tail 50 app

## Watch the cost

    az consumption usage list --query "[].{what:instanceName, cost:pretaxCost}" -o table

or Cost Management in the Azure portal. Look a day or two after creating
things: that is when it shows whether the free hours are being applied.

## Stop paying for it

    az group delete -n kinshift

deletes the machine, the database and everything else in one go. It cannot be
undone, and the data goes with it.

## Known limits

- Sandbox limits are kept in memory, so they are right only with one process
  and reset on every deploy.
- The free hours end 12 months after the subscription started. After that the
  machine and the database are charged at full price unless they are deleted.
- One machine: a deploy or a restart is a few seconds of downtime.
- The machine is not patched automatically beyond Ubuntu's own unattended
  security updates.
- If the worker stops looking for work, health answers 503 and a job on the
  machine restarts the app after two failed checks, about two minutes apart.
