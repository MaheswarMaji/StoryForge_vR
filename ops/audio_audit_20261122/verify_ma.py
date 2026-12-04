import os,sys,asyncio,subprocess,json
sys.path.insert(0,"/home/siddhesh/apps/storyforge/backend")
from dotenv import load_dotenv
load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
from PIL import Image,ImageDraw
async def main():
    import pipeline
    from db import db
    from services import media,render_opts
    M="6af525a1f1e8b11070412c13";S=os.environ["S"]
    s=await db.stories.find_one({"_id":M});ch=await pipeline._load_channel(s)
    C=s["script"]["chunks"];keep=[i for i,c in enumerate(C) if not c.get("excluded")]
    L=[media.ffprobe_duration(pipeline.MEDIA_ROOT/"clips"/M/f"{i:02d}.mp4") for i in keep]
    o=min(pipeline._transition(render_opts.resolve(s,ch)),min(L)/3);v=str(pipeline.MEDIA_ROOT/"final"/f"{M}.mp4")
    sheet=Image.new("RGB",(5*384,-(-len(keep)//5)*234),"white");at=0
    for k,(i,d) in enumerate(zip(keep,L)):
        f=f"{S}/m{i}.jpg";subprocess.run(["ffmpeg","-loglevel","error","-y","-ss",str(at+d/2),"-i",v,"-frames:v","1","-vf","scale=382:-1",f],check=True)
        sheet.paste(Image.open(f),(k%5*384,k//5*234+17));ImageDraw.Draw(sheet).text((k%5*384+3,k//5*234+3),"scene %d  %d:%02d"%(i+1,at//60,at%60),fill="black")
        print("VO",i+1,C[i].get("voiceover"))
        at+=d-o
    sheet.save(f"{S}/mandhata_all.jpg")
    fx=sorted({x[8:] for p in (s["media"].get("sfx") or {}).get("placements",[]) for x in p.get("sfx",[]) if x.startswith("library:")})
    open(f"{S}/m_sfx.txt","w").write("\n".join("/home/siddhesh/apps/storyforge/backend/media/sfx_library/"+x for x in fx)+"\n")
    print("SFX",fx);print("music",s["media"].get("music"));print("thumb",s["media"].get("thumb"),"title",(s.get("metadata") or {}).get("title"))
    print("duration",media.ffprobe_duration(v),"frame_qc failing",[a for a,b in (s["media"].get("frame_qc") or {}).items() if isinstance(b,dict) and not b.get("ok",True)])
asyncio.run(main())
