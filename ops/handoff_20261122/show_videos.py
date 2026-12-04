import os,sys,glob,hashlib,json,re
from dotenv import load_dotenv
load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
from pymongo import MongoClient
db=MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
R="/home/siddhesh/apps/storyforge"
sha=lambda p:hashlib.sha1(open(p,"rb").read()).hexdigest()
for c in ("6ab539e498207a98c150ac2e","6b01790e9e9924ef4e2702f0"):
    for s in db.stories.find({"channel_id":c,"status":{"$in":["in_review","needs_rework","rendering","approved"]}}):
        up=any(r.get("youtube") for r in (s.get("publish_by") or {}).values() if isinstance(r,dict))
        if s["status"]=="approved":
            if not up:print("APPROVED-NOT-UPLOADED",s.get("title_english"),bool((s.get("media") or {}).get("final")))
            continue
        i=s["_id"];m=s.get("media") or {};q=m.get("quality") or {}
        scenes={os.path.basename(f)[:2] for f in glob.glob(f"{R}/storage/gemini_paid/{i}/candidates/*.png")}
        live=[]
        for n in sorted(scenes):
            f=f"{R}/backend/media/frames/{i}/{n}.png"
            if os.path.exists(f) and any(sha(f)==sha(x) for x in glob.glob(f"{R}/storage/gemini_paid/{i}/candidates/{n}.*.png")):live.append(int(n)+1)
        bad="remarks-on-birth" in json.dumps((m.get("sfx") or {}),default=str)
        print("ST",s["status"],s.get("title_english"),"| gate-approvable",bool(s["status"]=="in_review" and q.get("ok") and q.get("final")==m.get("final") and not m.get("final_stale")),"| jobs",db.jobs.count_documents({"ref_id":i,"status":{"$in":["queued","running"]}}),"| fixed",len(live),live,"of",len(scenes),"pending",sorted(int(n)+1 for n in scenes if int(n)+1 not in live),"| badaudio",bad,"| uploaded",up,"| stage",str(s.get("stage"))[:70])
print("published today jobs",[(j.get("label"),j["status"],str(j["created_at"])) for j in db.jobs.find({"type":"publish"}).sort("created_at",-1).limit(2)])
