#!/bin/bash
# Deploy the QC remediation ladder once the E2E story's studio image batch has finished (no batch.py running).
for i in $(seq 1 240); do
  if ! pgrep -f "studio_story_batch_v012/batch.py" >/dev/null; then
    systemctl --user restart storyforge-api.service
    echo "$(date '+%F %T') API restarted: remediation ladder deployed (image batch finished)"; exit 0
  fi
  sleep 30
done
echo "$(date '+%F %T') not deployed: image batch still running after 2 h"
