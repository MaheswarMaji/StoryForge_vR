#!/bin/bash
# Start the acceptance test once the post-E2E deploy has happened and the API answers.
until grep -q "deployed" /home/siddhesh/logs/deploy_after_e2e.log 2>/dev/null; do sleep 120; done
until curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8001/api/templates | grep -q 401; do sleep 20; done
sleep 60
cd /home/siddhesh/apps/storyforge/backend
exec /home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python /home/siddhesh/apps/storyforge/ops/acceptance_openart_20261020.py
