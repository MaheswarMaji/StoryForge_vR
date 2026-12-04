import sys
from PIL import Image,ImageDraw
out,*fs=sys.argv[1:]
W,H=640,390;c=3
o=Image.new("RGB",(c*W,-(-len(fs)//c)*H),"white")
for k,f in enumerate(fs):
    im=Image.open(f).convert("RGB");im.thumbnail((W-4,H-26));x,y=k%c*W,k//c*H
    o.paste(im,(x,y+24));ImageDraw.Draw(o).text((x+4,y+6),f"{k+1}. "+f[-60:],fill="black")
o.save(out)
