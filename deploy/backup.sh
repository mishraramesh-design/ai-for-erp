#!/usr/bin/env bash
# Backup of everything that is NOT in GitHub: the ERPNext site (database + files) and Studio's data.
# Run on the server from /docker/ai-for-erp:   bash backup.sh
# Creates /docker/backups/<date>/ ; copy that folder off the server (laptop, cloud drive).
# Restore: see the note at the bottom.
set -euo pipefail
D=/docker/backups/$(date +%Y%m%d-%H%M); mkdir -p "$D"
P=ai-for-erp
BACKEND=$(docker compose -p $P ps -q backend)
docker compose -p $P exec -T backend bench --site erp.local backup --with-files
docker cp "$BACKEND":/home/frappe/frappe-bench/sites/erp.local/private/backups "$D/erp-backups"
docker run --rm -v ${P}_studio-data:/data -v "$D":/out alpine tar czf /out/studio-data.tgz -C /data .
docker run --rm -v poc-services_poc-external-data:/data -v "$D":/out alpine tar czf /out/poc-external-data.tgz -C /data . 2>/dev/null || true
echo "Backup written to $D"; ls -lh "$D"
# Restore (fresh server): start pilot.compose.yml, then
#   docker compose -p ai-for-erp exec backend bench --site erp.local --force restore <sql.gz> --with-private-files <private.tar> --with-public-files <public.tar>
#   docker run --rm -v ai-for-erp_studio-data:/data -v <folder>:/in alpine tar xzf /in/studio-data.tgz -C /data
