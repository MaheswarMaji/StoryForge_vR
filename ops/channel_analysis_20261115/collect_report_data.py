import asyncio,datetime,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'backend'))
from db import db
from services import social,social_accounts
OUT=Path(__file__).parent
async def main():
 data={'retrieved_at':datetime.datetime.now(datetime.timezone.utc).isoformat()}
 data['learning_settings']=await db.settings.find({'key':{'$in':['channel_learning','channel_playbook']}},{'_id':0}).to_list(10)
 data['history']=await db.channel_playbook_history.find({},{'_id':0}).sort('at',-1).limit(5).to_list(5)
 data['snapshots']=await db.yt_video_stats.find({},{'_id':0}).sort('at',-1).limit(500).to_list(500)
 accounts=await db.social_accounts.find({'youtube.channel_id':{'$exists':True}},{'_id':1,'youtube.title':1,'youtube.channel_id':1}).to_list(30)
 data['channels']=[]
 for a in accounts:
  tok=await social_accounts.bind_owner(a['_id'])
  ch={'saved_channel':a.get('youtube',{})}
  try:
   ch['channel']=await asyncio.to_thread(social.yt_channel_info)
   ch['videos']=await asyncio.to_thread(social.yt_channel_uploads,100)
   ids=[v['video_id'] for v in ch['videos']]
   from services.channel_learning import _data_stats
   ch['video_details']=await asyncio.to_thread(_data_stats,ids)
  except Exception as e: ch['data_error']=str(e)[:500]
  try: ch['analytics']=await asyncio.to_thread(social.yt_analytics_28d)
  except Exception as e: ch['analytics_error']=str(e)[:600]
  data['channels'].append(ch)
  social.unbind(tok)
 (OUT/'data.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str))
 print(json.dumps({'retrieved_at':data['retrieved_at'],'settings':data['learning_settings'],'history_count':len(data['history']),'snapshots':len(data['snapshots']),'channels':data['channels']},ensure_ascii=False,default=str))
asyncio.run(main())
