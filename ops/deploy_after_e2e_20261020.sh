#!/bin/bash
# Deploy the asset-library / 81-tag SFX build once the Dhundhumar v2 E2E is finished and no StoryForge job runs.
set -u
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
cd /home/siddhesh/apps/storyforge/backend
while systemctl --user is-active -q sf-e2e-dhundhumar2; do sleep 120; done
# (motor returns a Future, so the count must be awaited inside a coroutine — the first version looped forever)
while [ "$($PY -c 'import asyncio
from db import db
async def m(): print(await db.jobs.count_documents({"status": "running"}))
asyncio.run(m())' 2>/dev/null | tail -1)" != "0" ]; do sleep 60; done
cd /home/siddhesh/apps/storyforge/frontend
if [ -d build.next ]; then rm -rf build.prev && mv build build.prev && mv build.next build; fi
systemctl --user restart storyforge-api.service
echo "$(date '+%F %T') deployed asset library + 81-tag SFX build"
