#!/bin/bash
# Release Garuda once its pre-render gate test passes (runs without the Claude session).
OUT=/home/siddhesh/.claude/jobs/72ab4c81/tmp/gate_garuda.out; LOG=/home/siddhesh/logs/overnight_release.log
PY=/home/siddhesh/studio/runtime/miniforge/envs/storyforge/bin/python
for i in $(seq 1 180); do pgrep -f gate_garuda.py >/dev/null || break; sleep 30; done
cd /home/siddhesh/apps/storyforge/backend
if grep -q "^issues now: {}" $OUT && ! grep -q "^REJECTED" $OUT; then
  systemctl --user restart storyforge-api.service; sleep 20
  $PY -c "
import asyncio, sys
sys.path.insert(0, '.')
from db import db
import health
async def m():
    await db.stories.update_one({'_id': '6ad9b9b1a9ae410fe40e0c96'}, {'\$set': {'status': 'script_ready', 'stage': 'Released: script fixed and checked'}})
    health.telegram('▶️ StoryForge: Garuda’s script passed the new pre-render checks (sermon replaced with story). Released for rendering with the all-Qwen pipeline; expected around midday.')
asyncio.run(m())" >> $LOG 2>&1
  echo "$(date) garuda released after gate test" >> $LOG
else
  $PY -c "
import sys; sys.path.insert(0, '.')
import health
health.telegram('⏸ StoryForge: Garuda’s script did not pass the pre-render checks automatically; it stays held for review. Details: ~/.claude/jobs/72ab4c81/tmp/gate_garuda.out')" >> $LOG 2>&1
  echo "$(date) garuda NOT released (gate test failed)" >> $LOG
fi
