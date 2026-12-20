from PIL import Image,ImageDraw,ImageFont
from functools import lru_cache
from timing import FPS
from math import sin,cos,pi
import subprocess,wave,random


ink='#352238';cream='#fff2d1';red='#bb4429';blue='#195861';gold='#f2b848';mint='#8dd3ba'
S=2
def coords(a):return [(round(x*S),round(y*S)) for x,y in a]
def box(x,y,w,h):return (round(x*S),round(y*S),round((x+w)*S),round((y+h)*S))
def rect(x,y,w,h,c,r=0):d.rounded_rectangle(box(x,y,w,h),r*S,c)
def oval(x,y,w,h,c):d.ellipse(box(x-w,y-h,2*w,2*h),c)
def dot(x,y,r,c):oval(x,y,r,r,c)
def poly(a,c):d.polygon(coords(a),c)
def stroke(a,c,w=2):d.line(coords(a),c,width=w*S,joint='curve')
def arc(x,y,w,h,a,b,c,z=3):d.arc(box(x,y,w,h),a,b,c,z*S)
@lru_cache(None)
def font(n,ser=False):return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVu'+('Serif' if ser else 'Sans')+'-Bold.ttf',n*S)
def text(x,y,s,n,c,ser=False,m=475):
    while font(n,ser).getlength(s)>m*S:n-=1
    d.text((x*S,y*S),s,font=font(n,ser),fill=c,anchor='mm')
def ease(t):
    t=max(0,min(1,t));return t*t*(3-2*t)
import audioop,bisect
from PIL import ImageFilter
dark='#291c24'
peach='#ffc494'
amber='#ffd67e'
def library(cfg):
    global d
    rng=random.Random(243)
    image=Image.new('RGB',(1080,1920),dark)
    d=ImageDraw.Draw(image)
    for j in range(5):
        y=84+111*j
        rect(0,y-102,540,108,'#301d1d')
        x=-12
        while x<540:
            w=rng.randint(13,31);h=rng.randint(55,97)
            c=rng.choice(['#7b4a35','#753829','#2f4543','#975537','#5c3534','#b07945','#364449'])
            rect(x,y-h,w,h,c,2)
            rect(x+2,y-h+4,2,h-7,'#b38957')
            for dy in [10,14,h-8]:rect(x+3,y-h+dy,w-6,1,'#d7b074')
            x+=w+2
        rect(0,y,540,12,'#482423')
        rect(0,y,540,3,'#986244')
    for x in (20,253,500):
        rect(x,0,13,575,'#512d23')
        rect(x,0,3,575,'#86624b')
    image=image.filter(ImageFilter.GaussianBlur(5))
    image=Image.blend(image,Image.new('RGB',image.size,'#160f1b'),.4)
    d=ImageDraw.Draw(image)
    rect(0,560,540,400,'#2b1922')
    rect(0,554,540,78,'#945536')
    for j in range(40):
        x=rng.randint(-60,500);y=rng.randint(556,623)
        stroke([(x,y),(x+rng.randint(10,80),y)],'#79442c',1)
    rect(0,621,540,10,'#533022')
    rect(0,0,540,114,'#241723')
    text(270,33,'MỘT Ý ĐỔI ĐỜI',16,amber)
    text(270,77,cfg['title'],38,cream,True,200)
    for x in (46,373):stroke([(x,77),(x+121,77)],'#a3794d',1)
    return image
def host(t,level):
    # narrator with dark hair, round glasses, rust sweater
    global d
    y,x=363,130
    rect(41,419,180,156,'#792e20',62)
    rect(48,415,163,146,'#c75732',53)
    stroke([(68,484),(65,531),(123,555)],'#9e3825',35)
    rect(112,404,39,44,peach,15)
    arc(93,399,78,56,0,180,'#e78248',6)
    base_draw=d
    head=Image.new('RGBA',(462,428))
    # Local drawing window starts at (20,242).
    d=ImageDraw.Draw(head)
    x-=20;y-=242
    dot(x-3,y-17,81,'#160f18')
    for z in (-68,73):dot(x+z,y+9,15,'#f29862')
    rect(x-64,y-61,139,131,'#e59460',48)
    rect(x-60,y-65,135,127,peach,46)
    for a,b,r in [(-49,-65,32),(-12,-75,35),(28,-72,28),(60,-58,20),(-65,-37,16)]:dot(x+a,y+b,r,'#211723')
    blink=ease(1-abs(((t+1.37)%3.23)-1.615)/.12)
    for z in (-22,40):
        dot(x+z,y,27,'#422329');dot(x+z,y,23,'#ffce9f')
        gaze=3*ease((sin(t*1.35)+.5)/1.1)
        oval(x+z+2+gaze,y,5,8-7*blink,dark)
        if blink<.62:dot(x+z+3+gaze,y-3,1.6,cream)
        arc(x+z-11,y-39,23,16,190,345,ink,4)
        oval(x+z,y+31,10,4,'#ed9075')
    stroke([(x+4,y),(x+15,y)],dark,4)
    # Upper and lower lips meet at precisely the same two corners.
    opening=ease((level-.055)/.86)
    half=12-2.6*opening
    upper=[];lower=[]
    for j in range(33):
        u=j/16-1
        q=1-u*u
        cx=x+12+half*u
        baseline=y+33+q*(5-7*opening)
        upper.append((cx,baseline))
        lower.append((cx,baseline+q*(2.6+11*opening)))
    poly(upper+lower[::-1],'#532229')
    if opening>.28:
        tongue=[]
        for j in range(7,26):
            u=(j-16)/9
            tongue.append((lower[j][0],lower[j][1]-1-(1-u*u)*4*(opening-.28)/.72))
        poly(tongue+[(a,b-1) for a,b in lower[7:26][::-1]],'#df7465')
    dx=5*sin(t*1.5);dy=3*sin(t*2.9)
    layer=head.transform(head.size,Image.Transform.AFFINE,(1,0,-2*dx,0,1,-2*dy),Image.Resampling.BILINEAR)
    im.paste(layer,(40,484),layer)
    d=base_draw
    # Rotate the forearm and palm as a unit around the elbow.
    theta=-.84+.22*sin(1.72*t)
    ex,ey=211,517
    wx,wy=ex+52*cos(theta),ey+52*sin(theta)
    stroke([(187,460),(ex,ey),(wx,wy)],'#c75732',29)
    dot(ex,ey,14.5,'#c75732')
    dot(wx,wy,12,'#ab4327')
    cx,cy=wx+8,wy-8
    oval(cx,cy,20,10,peach)
    stroke([(cx-7,cy-1),(cx-13,cy-12)],peach,8)
    dot(cx-13,cy-12,4,peach)
def pages(t):
    poly([(50,541),(172,548),(288,542),(311,608),(164,616),(33,603)],'#452028')
    for side in [-1,1]:
        poly([(167,554),(167+side*111,537),(167+side*125,594),(167,609)],cream)
        for j in range(6):
            y=557+j*7
            stroke([(167+side*13,y),(167+side*98,y-13)],'#c6a577',1)
    stroke([(166,555),(166,612)],'#b89064',2)
    poly([(170,584),(174,619),(184,612),(189,621),(181,582)],red)
def token(x,y,r,c):
    dot(x,y-r*.38,r*.35,c)
    rect(x-r*.57,y+r*.06,1.14*r,r*.68,c,round(r*.3))



def original_prop(kind,label,t,u,cfg):
    x=382;y=370+6*sin(t*2)
    if kind=='elephant':
        # elephant
        oval(x,y+6,94,65,'#9c9aad')
        for a in [-64,-31,30,55]:rect(x+a,y+30,31,66,'#9c9aad',9)
        dot(x-39,y-24,57,'#b2b3ca')
        oval(x-8,y-18,37,51,'#777a99')
        dot(x-64,y-35,5,ink)
        arc(x-126,y-42,46,114,-25,160,'#b2b3ca',18)
        arc(x-111,y-13,53,41,18,175,cream,8)
    elif kind=='phone':
        rect(x-63,y-118,126,234,ink,18)
        rect(x-56,y-110,112,215,blue,14)
        rect(x-20,y-105,40,7,dark,3)
        text(x,y-65,'23:48',24,cream)
        for j in range(3):
            h=y-26+j*39+4*sin(4*t+j)
            rect(x-47,h,94,31,cream,7)
            dot(x-32,h+15,8,[red,gold,mint][j])
            for k in range(2):
                rect(x-17,h+10+k*7,53-12*k,3,blue)
    elif kind in ('pillow','reading','bookmark'):
        if kind=='pillow':
            rect(x-103,y-81,206,167,mint,32)
            rect(x-96,y-74,192,153,'#cce7d3',29)
            y-=30*(1-ease(u*2))
        if kind=='reading':
            y+=48*(1-ease(u*2))
        rect(x-84,y-52,168,119,red,6)
        for side in (-1,1):
            def page(a,b):
                return x+side*a,y+b
            poly([page(0,-47),page(38,-60),page(78,-60),
                  page(78,52),page(38,52),page(0,62)],cream if side==1 else amber)
            for j in range(6):
                h=-32+j*13
                stroke([page(12,h+4),page(39,h),page(66,h)],'#ab7756',2)
        stroke([(x,y-46),(x,y+60)],'#b88156',2)
        if kind=='bookmark':
            h=y-60+44*ease(u*2)
            poly([(x+44,y-65),(x+60,y-65),(x+60,h+51),
                  (x+52,h+43),(x+44,h+51)],red)
    elif kind=='book':
        rect(296,y-117,178,242,'#e9bf79',6)
        rect(287,y-124,178,242,cream,5)
        rect(287,y-124,14,242,'#a94223',4)
        text(382,y-68,cfg['title'].upper(),26,ink,True,154)
        text(382,y-29,cfg['author'],13,ink,False,160)
        for n in range(12):arc(x-25-3*n,y+17-3*n,50+6*n,51+6*n,20+n*6,290+n,red,2)
    elif kind=='company':
        for h in range(3):
            ht=55+(70 if h==1 else 12)*ease(u*2)
            rect(296+60*h,405-ht,56,ht,[mint,cream,amber][h],3)
            for j in range(2):
                for m in range(int(ht//22)):
                    rect(307+60*h+j*19,416-ht+21*m,10,11,blue,1)
        for j in range(5):
            token(298+43*j,447+5*sin(j+t*3),26,amber if j%2 else cream)
    else:
        for j in range(8):
            a=j*pi/4+t*.22
            z=(x+91*cos(a),y+91*sin(a))
            stroke([(x,y),z],'#b59769',2)
            token(*z,22,cream if j%2 else mint)
        dot(x,y,36,amber)
        if kind=='answer':
            stroke([(x-16,y),(x-4,y+12),(x+18,y-13)],dark,6)
        else:
            text(x,y,'?',33,dark,True)
    text(377,512,label,17,cream)

def prop(i,t,u,cfg):
    kind,label=cfg['beats'][i]
    if str(i+1) not in drawings:return original_prop(kind,label,t,u,cfg)
    rect(279,229,226,294,'#472a24',10)
    rect(277,224,226,294,'#b47a49',10)
    rect(281,228,218,286,'#e1ac6b',7)
    rect(284,231,212,280,'#153d3b',5)
    stroke([(355,255),(425,255)],'#629589',1)
    paths=drawings[str(i+1)]
    length=sum(len(p['pts'])//2 for p in paths)
    n=length*min(1,.034+u*1.31)
    if kind=='money' and u>.39:text(390,344,'₫',22,amber)
    for p in paths:
        a=p['pts']
        pts=list(zip(a[::2],a[1::2]))
        visible=pts[:int(n)]
        if 0<n<len(pts):
            j=int(n); q=n-j
            if j>0:visible.append(tuple(x+(y-x)*q for x,y in zip(pts[j-1],pts[j])))
        if len(visible)>1:
            stroke([(290+x,271+y) for x,y in visible],p['color'],3)
        n-=len(pts)
        if n<=0:
            if visible:dot(290+visible[-1][0],271+visible[-1][1],3,cream)
            break
    text(390,485,label,17,cream,False,196)


def render(ref, output, plan, artwork, cfg):
    global d, im, drawings
    drawings = artwork
    cuts, starts = plan['cuts'], plan['cue_frames']
    if set(map(int, drawings)) != set(plan['board_beats']):
        raise ValueError('Missing storyboard assets')
    with wave.open(str(ref/'huu_dat.wav')) as src:
        if (src.getnchannels(),src.getsampwidth(),src.getframerate()) != (1,2,44100):
            raise ValueError('Unexpected master format')
        block = src.getframerate() // FPS
        levels = [min(1,audioop.rms(src.readframes(block),2)/3800) for _ in range(cuts[-1])]
    bg = library(cfg)
    area = (550,414,1050,1060)
    previous = None
    target = output/(cfg['master'].removesuffix('-60fps.mp4')+'-ink-1080p60.mp4')
    cmd = ['ffmpeg','-nostdin','-v','error','-n','-f','rawvideo','-s','1080x1920',
           '-pix_fmt','rgb24','-r',str(FPS),'-i','-','-i',str(ref/cfg['master']),
           '-map','0:v:0','-map','1:a:0','-c:a','copy','-c:v','libx264','-crf','17',
           '-preset','veryfast','-threads','3','-pix_fmt','yuv420p','-movflags','+faststart',str(target)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as encoder:
        for i,(start,end) in enumerate(zip(cuts,cuts[1:])):
            for f in range(start,end):
                im=bg.copy()
                d=ImageDraw.Draw(im)
                level=sum(levels[min(len(levels)-1,max(0,f+j))]*(6-abs(j)) for j in range(-5,6))/36
                host(f/FPS,level)
                prop(i,f/FPS,(f-start)/(end-start),cfg)
                if previous is not None and f-start<13:
                    im.paste(Image.blend(previous,im.crop(area),ease((f-start+1)/14)),area)
                if f==end-1:
                    previous=im.crop(area)
                pages(f/FPS)
                caption=plan['captions'][bisect.bisect_right(starts,f)-1]
                for j,v in enumerate(caption):
                    text(263,700+36*(j-(len(caption)-1)*.5),v,26,cream,False,445)
                rect(55,781,430,3,'#724536')
                rect(55,781,430*f/(cuts[-1]-1),3,amber)
                text(270,826,cfg['footer'],13,amber)
                encoder.stdin.write(im.tobytes())
            print('Beat',i+1,'complete',flush=True)
    if encoder.returncode:
        raise subprocess.CalledProcessError(encoder.returncode,cmd)
