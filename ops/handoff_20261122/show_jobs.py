import os
from dotenv import load_dotenv
load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
from pymongo import MongoClient
db=MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
for j in db.jobs.find({"status":{"$in":["queued","running"]}}):print(j["status"],j["type"],j.get("priority"),j.get("progress"),j.get("stage"),"|",j.get("label"))
