#!/bin/bash
# Swap in frontend/build.next and restart the API once no StoryForge job is running (max 8 h wait).
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python; B=/home/siddhesh/apps/storyforge
while systemctl --user is-active -q sf-fix-test30s; do sleep 60; done
for i in $(seq 1 480); do
  N=$(cd $B/backend && $PY -c "
import asyncio,sys;sys.path.insert(0,'.')
import dotenv;dotenv.load_dotenv('.env')
from db import db
async def m(): print(await db.jobs.count_documents({'status':'running'}))
asyncio.run(m())" 2>/dev/null)
  if [ "$N" = "0" ]; then
    if [ -d $B/frontend/build.next ]; then rm -rf $B/frontend/build.prev; mv $B/frontend/build $B/frontend/build.prev && mv $B/frontend/build.next $B/frontend/build; fi
    systemctl --user restart storyforge-api.service; echo "$(date '+%F %T') deployed (frontend swapped, API restarted)"; exit 0
  fi
  sleep 60
done
echo "$(date '+%F %T') not deployed: a job kept running for 8 h"
