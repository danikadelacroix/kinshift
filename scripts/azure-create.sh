#!/usr/bin/env bash
# Creates everything Kinshift needs on Azure, once. Safe to run again: each
# step is skipped if its result already exists. Needs `az login` done first.
#
#   one small Linux machine  (free hours on Azure for Students)  runs the container
#   one managed Postgres     (free hours on Azure for Students)  holds the data
#
# The three database passwords are made here, sent straight to Azure and to the
# machine, and never printed or written on this laptop.
set -euo pipefail
cd "$(dirname "$0")/.."

GROUP=kinshift
REGION="${KINSHIFT_REGION:-indiasouthcentral}"
LABEL="${KINSHIFT_DNS_LABEL:-kinshift}"
KEY="$HOME/.ssh/kinshift_azure"
SITE="$LABEL.$REGION.cloudapp.azure.com"
SSH="ssh -i $KEY -o StrictHostKeyChecking=accept-new kinshift@$SITE"

[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C kinshift-deploy -f "$KEY"
az group create -n "$GROUP" -l "$REGION" -o none

if ! az vm show -g "$GROUP" -n kinshift-vm -o none 2>/dev/null; then
  echo "Creating the machine..."
  az vm create -g "$GROUP" -n kinshift-vm \
    --image Canonical:ubuntu-24_04-lts:server:latest --size Standard_B2ats_v2 \
    --os-disk-size-gb 30 --storage-sku StandardSSD_LRS \
    --admin-username kinshift --ssh-key-values "$KEY.pub" \
    --public-ip-sku Standard --public-ip-address-dns-name "$LABEL" \
    --custom-data deploy/cloud-init.yml -o none
  az vm open-port -g "$GROUP" -n kinshift-vm --port 80,443 --priority 900 -o none
fi
IP="$(az vm show -d -g "$GROUP" -n kinshift-vm --query publicIps -o tsv)"

DB="$(az postgres flexible-server list -g "$GROUP" --query "[0].name" -o tsv)"
admin_pw=""
if [ -z "$DB" ]; then
  DB="kinshift-pg-$(openssl rand -hex 3)"
  admin_pw="$(openssl rand -hex 24)"
  echo "Creating the database server $DB (several minutes)..."
  # Reachable only from the machine's address, and only over TLS.
  az postgres flexible-server create -g "$GROUP" -n "$DB" -l "$REGION" \
    --tier Burstable --sku-name Standard_B1ms --storage-size 32 --version 16 \
    --admin-user kinadmin --admin-password "$admin_pw" \
    --public-access "$IP" --backup-retention 7 --yes -o none
fi
DB_HOST="$DB.postgres.database.azure.com"

echo "Waiting for the machine to finish its first start..."
$SSH 'cloud-init status --wait >/dev/null; docker --version'
if ! $SSH 'test -f /opt/kinshift/.env'; then
  if [ -z "$admin_pw" ]; then  # the server exists but was never set up: give it a new admin password
    admin_pw="$(openssl rand -hex 24)"
    az postgres flexible-server update -g "$GROUP" -n "$DB" --admin-password "$admin_pw" -o none
  fi
  scp -q -i "$KEY" deploy/bootstrap-db.sh "kinshift@$SITE:/opt/kinshift/"
  printf '%s\n' "$admin_pw" "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" \
    | $SSH "bash /opt/kinshift/bootstrap-db.sh $DB_HOST $SITE && rm /opt/kinshift/bootstrap-db.sh"
fi
echo "Ready. Deploy with scripts/deploy.sh; the site will be https://$SITE"
