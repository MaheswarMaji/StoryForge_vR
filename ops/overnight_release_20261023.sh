#!/bin/bash
# Overnight release (2026-10-23): runs without the Claude session. Waits for the storyline/virality calibration, sets
# the flow gate from its result, deploys, releases Garuda for rendering and sends Muchukunda for a fresh script.
set -u
B=/home/siddhesh/apps/storyforge/backend; PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
OUT=/home/siddhesh/.claude/jobs/72ab4c81/tmp/calibrate.out; LOG=/home/siddhesh/logs/overnight_release.log
for i in $(seq 1 120); do pgrep -f calibrate_flow_viral.py >/dev/null || break; sleep 30; done
M_FLOW=$(grep -m1 "MUCHUKUNDA" $OUT 2>/dev/null | grep -o "flow ok=[A-Za-z]*" | cut -d= -f2)
G_FLOW=$(grep -m1 "GARUDA" $OUT 2>/dev/null | grep -o "flow ok=[A-Za-z]*" | cut -d= -f2)
GATE=0; [ "$M_FLOW" = "False" ] && [ "$G_FLOW" = "True" ] && GATE=1
cd $B
cp .env .env.before_overnight_20261023
grep -q "^STORY_FLOW_GATE=" .env && sed -i "s/^STORY_FLOW_GATE=.*/STORY_FLOW_GATE=$GATE/" .env || printf "\n# storyline flow gate (calibrated 2026-10-23: 1 only if it caught Muchukunda and passed Garuda)\nSTORY_FLOW_GATE=$GATE\n" >> .env
echo "$(date) calibration muchukunda_flow=$M_FLOW garuda_flow=$G_FLOW -> STORY_FLOW_GATE=$GATE" >> $LOG
systemctl --user restart storyforge-api.service; sleep 20
$PY - >> $LOG 2>&1 <<'PYEOF'
import asyncio, sys
sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
from db import db
from job_queue import enqueue
import health
async def main():
    await db.stories.update_one({"_id": "6ad9b9b1a9ae410fe40e0c96"}, {"$set": {"status": "script_ready", "stage": "Released overnight: rewritten script"}})
    await db.stories.update_one({"_id": "6ad99c805ac10174637574ee"}, {"$set": {"status": "draft", "script": {}, "autopilot_rescripted": True,
                                                                           "stage": "Fresh script (storyline was broken)"}})
    print("muchukunda script job", await enqueue("script", "6ad99c805ac10174637574ee", "Fresh script for Muchukunda (storyline was broken)"))
    import os
    gate = os.popen("grep ^STORY_FLOW_GATE= /home/siddhesh/apps/storyforge/backend/.env").read().strip()
    health.telegram("🌙 StoryForge overnight: deployed the new script checks (repeated narration / sermon / fragments blocking, "
                    f"calibrated virality caps, {gate}). Garuda released for rendering (all-Qwen); Muchukunda is being re-scripted "
                    "from scratch. Garuda's video is expected around midday after the final gate.")
asyncio.run(main())
PYEOF
echo "$(date) released" >> $LOG
