#!/usr/bin/env bash
# Puts the newest image on the machine. CI publishes the image to
# ghcr.io/anushkarajput-dev/kinshift after the tests pass on main; this pulls it
# and restarts. The container runs the migrations before the app starts.
set -euo pipefail
cd "$(dirname "$0")/.."
SITE="${KINSHIFT_DNS_LABEL:-kinshift}.${KINSHIFT_REGION:-indiasouthcentral}.cloudapp.azure.com"
KEY="$HOME/.ssh/kinshift_azure"

scp -q -i "$KEY" deploy/compose.yml deploy/Caddyfile "kinshift@$SITE:/opt/kinshift/"
ssh -i "$KEY" "kinshift@$SITE" \
  'cd /opt/kinshift && docker compose pull -q && docker compose up -d --remove-orphans && docker image prune -f >/dev/null'
for _ in $(seq 1 30); do
  if curl -fsS -m 5 "https://$SITE/api/health"; then echo; echo "Live at https://$SITE"; exit 0; fi
  sleep 4
done
echo "Not healthy after two minutes. Look with: ssh -i $KEY kinshift@$SITE 'cd /opt/kinshift && docker compose logs --tail 50 app'" >&2
exit 1
