#!/bin/bash
# wait for the owner's running re-compile, deploy the end-card fix, then re-run that re-compile (same exclusions)
export PATH=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin:/home/siddhesh/studio/bin:/usr/local/bin:/usr/bin:$PATH
cd /home/siddhesh/apps/storyforge/backend
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
SID=$($PY -c "
import asyncio
from db import db
async def m():
    j=await db.jobs.find_one({'type':'recompile','status':'running'}); print(j['ref_id'] if j else '')
asyncio.run(m())")
[ -z "$SID" ] && { echo "no running recompile"; exit 0; }
until $PY -c "
import asyncio,sys
from db import db
async def m():
    sys.exit(1 if await db.jobs.count_documents({'ref_id':'$SID','type':'recompile','status':{'\$in':['queued','running']}}) else 0)
asyncio.run(m())"; do sleep 30; done
echo "$(date) owner's recompile of $SID ended; deploying"
systemctl --user restart storyforge-api.service
sleep 40
$PY -c "
import asyncio
from job_queue import enqueue
print('recompile job', asyncio.run(enqueue('recompile', '$SID', 'Re-compile with corrected end card')))"
echo "$(date) done"
