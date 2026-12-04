import os,glob,json
from faster_whisper import WhisperModel
m=WhisperModel("large-v3-turbo",device="cpu",compute_type="int8",cpu_threads=6,download_root=os.path.expanduser("~/studio/models/asr"))
fs=sorted(glob.glob("/home/siddhesh/apps/storyforge/backend/media/sfx_library/*/*.wav"))
hit=0
for f in fs:
    try:
        segs,i=m.transcribe(f,beam_size=1,vad_filter=True,condition_on_previous_text=False)
        if not i.duration_after_vad or i.duration_after_vad<0.4:continue
        w=[s for s in segs if s.no_speech_prob<0.3 and s.avg_logprob>-0.6 and s.compression_ratio<2.2 and len(s.text.split())>=1]
        n=sum(len(s.text.split()) for s in w)
        if n:hit+=1;print("SPEECH",f.split("sfx_library/")[1],i.language,round(i.language_probability,2),n," ".join(s.text.strip() for s in w)[:160],flush=True)
    except Exception as e:print("ERR",f,str(e)[:100],flush=True)
print("DONE",len(fs),"files,",hit,"with speech")
