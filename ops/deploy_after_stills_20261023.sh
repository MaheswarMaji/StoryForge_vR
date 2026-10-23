#!/bin/bash
# Wait for the package's stills batch to end, deploy the stills self-heal (API restart), lift the temporary hold and
# let the autopilot retry the render (only the failed scenes are redrawn).
cd /home/siddhesh/apps/storyforge/backend
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
SID=6adaf7ab464bead55f3a145d
until ! $PY -c "from services import studio_local as s; import sys; sys.exit(0 if s.stills_alive('$SID') else 1)"; do sleep 30; done
echo "$(date) stills batch ended; restarting API"
systemctl --user restart storyforge-api.service
sleep 40
$PY -c "
import asyncio
from db import db
async def m():
    await db.stories.update_one({'_id':'$SID'},{'\$unset':{'hold':'','hold_reason':''}})
asyncio.run(m())"
echo "$(date) hold lifted; running autopilot tick"
systemctl --user start storyforge-autopilot.service
echo "$(date) done"
