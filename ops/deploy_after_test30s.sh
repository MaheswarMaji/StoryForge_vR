#!/bin/bash
# Deploy the QC fixes (regeneration keeps old image, coordinated GPU vision) once the 30 s test has finished.
while systemctl --user is-active -q sf-test30s; do sleep 60; done
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
for i in $(seq 1 480); do
  N=$(cd /home/siddhesh/apps/storyforge/backend && $PY -c "
import asyncio,sys;sys.path.insert(0,'.')
import dotenv;dotenv.load_dotenv('.env')
from db import db
async def m(): print(await db.jobs.count_documents({'status':'running'}))
asyncio.run(m())" 2>/dev/null)
  if [ "$N" = "0" ]; then systemctl --user restart storyforge-api.service; echo "$(date '+%F %T') API restarted (QC fixes deployed)"; exit 0; fi
  echo "$(date '+%F %T') waiting: $N running job(s)"; sleep 60
done
echo "$(date '+%F %T') gave up after 8 h: restart manually"
