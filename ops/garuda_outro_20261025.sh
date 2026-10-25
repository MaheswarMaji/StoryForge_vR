#!/bin/bash
# Garuda renders under the pre-tagline code: once it ends (and the API has been redeployed), give it the tagline,
# the GD_Shimad_Katha end card, and its virality score
cd /home/siddhesh/apps/storyforge/backend
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
until $PY -c "
import asyncio,sys
from db import db
async def m():
    n=await db.jobs.count_documents({'ref_id':'6ad9b9b1a9ae410fe40e0c96','type':{'\$in':['produce','auto_repair']},'status':{'\$in':['queued','running']}})
    s=await db.stories.find_one({'_id':'6ad9b9b1a9ae410fe40e0c96'},{'media.final':1})
    sys.exit(0 if not n and (s.get('media') or {}).get('final') else 1)
asyncio.run(m())"; do sleep 60; done
sleep 120
$PY -u tools/finish_outro.py 6ad9b9b1a9ae410fe40e0c96
echo "$(date) Garuda outro done"
