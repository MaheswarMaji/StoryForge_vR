#!/bin/bash
# Wait for the package render to end, deploy the epithet-aware cast reconciler (API restart), then redraw the
# mis-cast scenes. Survives the Claude session.
cd /home/siddhesh/apps/storyforge/backend
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
SID=6adaf7ab464bead55f3a145d
until $PY -c "
import asyncio,sys
from db import db
async def m():
    n=await db.jobs.count_documents({'ref_id':'$SID','type':'produce','status':{'\$in':['queued','running']}})
    sys.exit(1 if n else 0)
asyncio.run(m())"; do sleep 60; done
echo "$(date) render ended; restarting API"
systemctl --user restart storyforge-api.service
sleep 45
$PY /home/siddhesh/apps/storyforge/ops/fix_cast_muchukunda_20261023.py
echo "$(date) done"
