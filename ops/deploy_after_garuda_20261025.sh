#!/bin/bash
# deploy the virality target/floor change once Garuda's acceptance render has ended (never kill a running render)
cd /home/siddhesh/apps/storyforge/backend
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
until $PY -c "
import asyncio,sys
from db import db
async def m():
    n=await db.jobs.count_documents({'ref_id':'6ad9b9b1a9ae410fe40e0c96','type':{'\$in':['produce','auto_repair']},'status':{'\$in':['queued','running']}})
    sys.exit(1 if n else 0)
asyncio.run(m())"; do sleep 60; done
echo "$(date) Garuda render ended; restarting API"
systemctl --user restart storyforge-api.service
