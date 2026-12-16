"""Build the Relay Terrace pixel-art sample into a new or existing asset folder."""
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path
from PIL import Image, ImageDraw

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
ase = sys.argv[2]
colors = dict(zip('kdvbhgsafirwmtu', ('232536','34384b','48425b','62414b','9b5550','d78455','f5b96c','ffe6ad','55868c','8bc5b2','dee3c8','20716d','33998b','345866','bbb99a')))

def stamp(im, rows, x, y, flip=False):
    for j, row in enumerate(rows.strip().split()):
        for i, c in enumerate(row[::-1] if flip else row):
            if c != '.': im.putpixel((x+i,y+j),tuple(bytes.fromhex(colors[c]))+(255,))

front = '''....kkk.....
..kkssskk...
.kgsaaaggs k
kggaffassgsk
kggggggggshk
.kbbbbbbbhk.
.khsasasshk.
.ksakskashk.
..ksassshk..
...kssshk...
....kkk.....'''.replace('s k','sk')
back = '''....kkk.....
..kkssskk...
.kgsaaaggsk.
kggaffassgsk
kggggggggshk
.khhhbbbhhk.
.kbbvkkvbbk.
.kbvbvvvbkk.
..kvbvbvbk..
...kvvbkk...
....kkk.....'''
profile = '''....kkk.....
..kkssskk...
.kggsaaggsk.
kggaffagggsk
kgggggggggsk
.khhbbbhhkkk
.kbrrbhassk.
.kbirbhskak.
..kbvbhssssk
...kbkksshk.
....kk.kkk..'''
chest = '''..kkkkkk..
.kwwrrwwk.
kriiitrrik
kwirrittik
.kirtittk.
.kmtttmik.
kwwirrrrik
.kbbhhbbk.
..kkkkkk..'''
pack = '''..kkkkkk..
.kwwrrwwk.
kriiiirrik
kwkbbbbkik
.kbggshbk.
.kbaaggbk.
.kbhhhbbk.
.kbbwwbbk.
..kkkkkk..'''
side = '''..kkkkk.
.kwwrwik
kbbbiritk
kbgbritt k
kbgbtmmtk
kbhbtttik
.kbbrrrik
..kbhbbk
...kkkk.'''.replace('t k','tk')
boot=''' .kkk. kdvdk .kvd k .kbbk khhsk kbbbk .kkk. '''.replace('d k','dk')
arm='''.kk. kri k kiik .bsk .hsk .kk.'''.replace('i k','ik')
D=['S','E','N','W']; clips=[]; cells=[]
for face in D:
    for phase in [-1,0,1,2,3]:
        layers=[Image.new('RGBA',(32,32)) for _ in range(4)]
        shadow,legs,body,head=layers
        ImageDraw.Draw(shadow).ellipse((7,24,25,28),fill='#34384b')
        step=[0,1,0,-1,0][phase+1]; passpose=phase in (1,3); bob=int(not passpose); lateral=face in 'EW'; sign=1 if face=='E' else -1
        for n in [0,1]:
            turn=1 if n else -1
            x=(12+n*3+turn*step*3*sign) if lateral else 10+7*n
            y=21+(turn*step if not lateral else 0)-2*int(passpose and n==int(phase==3))
            stamp(legs,boot,x,y)
        stamp(body,side if lateral else pack if face=='N' else chest,11 if not lateral else 12,12+bob,face=='W')
        if lateral: stamp(body,arm,14-step*2*sign,14+bob)
        else:
            for n in [0,1]: stamp(body,arm,8+n*12,14+bob+(1 if n else -1)*step)
        stamp(head,profile if lateral else back if face=='N' else front,10,3+bob,face=='W')
        cells.append(layers)
    clips.extend([(f'idle_{face}',len(cells)-5,len(cells)-5),(f'walk_{face}',len(cells)-4,len(cells)-1)])

def flatten(layers):
    im=layers[0].copy()
    for layer in layers[1:]: im.alpha_composite(layer)
    return im

frames=[flatten(c) for c in cells]; sheet=Image.new('RGBA',(160,128)); meta=[]
for i,im in enumerate(frames):
    x,y=i%5*32,i//5*32;sheet.paste(im,(x,y));meta.append(dict(rect=[x,y,32,32],ms=400 if i%5==0 else 120))
sheet.save(out/'courier.png')
with tempfile.TemporaryDirectory() as td:
    tmp=Path(td); lua=['local s=Sprite(32,32,ColorMode.RGB)','local base=s.layers[1]']
    for i in range(1,20): lua.append('s:newEmptyFrame()')
    for j,name in enumerate(['Shadow','Boots','Field jacket','Helmet']):
        lua.append(('local l=base' if j==0 else 'l=s:newLayer()')+f'; l.name="{name}"')
        for i,c in enumerate(cells):
            p=tmp/f'{i}-{j}.png';c[j].save(p);lua.append(f's:newCel(l,{i+1},Image{{fromFile=[[{p.as_posix()}]]}},Point(0,0))')
    for i,f in enumerate(meta): lua.append(f's.frames[{i+1}].duration={f["ms"]/1000}')
    for name,a,b in clips: lua.append(f's:newTag({a+1},{b+1}).name="{name}"')
    lua.append(f's:saveAs([[{(out/"courier.aseprite").as_posix()}]])');script=tmp/'make.lua';script.write_text('\n'.join(lua),encoding='utf8');subprocess.run([ase,'-b','--script',str(script)],check=True)
    subprocess.run([ase,'-b',str(out/'courier.aseprite'),'--sheet',str(tmp/'roundtrip.png'),'--sheet-columns','5','--sheet-type','rows'],check=True)
    restored=Image.open(tmp/'roundtrip.png').convert('RGBA');assert restored.size==sheet.size and restored.tobytes()==sheet.tobytes()
(out/'courier.json').write_text(json.dumps(dict(pivot=[16,27],frames=meta,tags={n:[a,b] for n,a,b in clips}),indent=1))

# Four variants each of meadow, flagstone, canal, and cut-stone bank.
rng=random.Random(27);tiles=Image.new('RGB',(64,64));ids=[]
for k in range(16):
    group,v=divmod(k,4); im=Image.new('RGB',(16,16),['#527960','#778a83','#346a78','#566673'][group]);d=ImageDraw.Draw(im)
    if group==0:
        for _ in range(12):
            x,y=rng.randrange(16),rng.randrange(16);d.line((x,y,x+2,y),fill=rng.choice(['#5d8966','#476c60']));d.point((x+2,y-1),fill='#738f65')
    elif group==1:
        d.line((0,14,15,14),fill='#627579');d.line((0,15,15,15),fill='#52676c');x=3+v*3;d.line((x,0,x,13),fill='#637777');d.line((x+1,1,x+5,1),fill='#9ba396');d.line((2,11,4,11),fill='#81928a')
    elif group==2:
        for _ in range(5):
            x,y=rng.randrange(-2,16),rng.randrange(16);d.line((x,y,x+3,y),fill='#498895');d.point((x+4,y-1),fill='#629e9f')
    else:
        for y,col in [(0,'#b1b49c'),(1,'#899587'),(3,'#414c5a'),(11,'#485765'),(14,'#293d50'),(15,'#548795')]:d.line((0,y,15,y),fill=col)
        x=2+v*3;d.line((x,4,x,10),fill='#414f60');d.line((x+1,5,x+1,8),fill='#718083')
    tiles.paste(im,(v*16,group*16))
tiles.save(out/'tiles.png');world=Image.new('RGB',(192,128));
for y in range(8):
    row=[]
    for x in range(12):
        group=2 if y>=6 else 3 if y==5 else 1 if y in [2,3] or x in (3,4) else 0;v=rng.randrange(4);row.append(group*4+v);world.paste(tiles.crop((v*16,group*16,v*16+16,group*16+16)),(x*16,y*16))
    ids.append(row)
prop=Image.new('RGBA',(24,32));pd=ImageDraw.Draw(prop);pd.ellipse((2,23,22,29),fill='#34384b');pd.polygon([(3,20),(8,16),(18,16),(21,20),(21,25),(17,28),(6,27),(3,24)],fill='#43485a',outline='#232536');pd.polygon([(3,20),(8,16),(18,16),(21,20),(17,23),(7,23)],fill='#98a499');pd.rectangle((8,8,16,21),fill='#34384b');pd.rectangle((9,9,11,19),fill='#81998c');pd.polygon([(5,7),(10,2),(18,2),(20,5),(17,13),(7,13),(4,10)],fill='#dbbd83',outline='#232536');pd.polygon([(7,7),(11,4),(17,4),(15,9),(7,10)],fill='#20716d');pd.line((9,8,12,5,14,5),fill='#99e2c6');pd.line((7,12,16,12),fill='#9b5550');prop.save(out/'relay.png');world.paste(prop,(131,23),prop)
fern=Image.new('RGBA',(30,22));fd=ImageDraw.Draw(fern);fd.ellipse((2,13,27,20),fill='#39594f')
for ox,oy,dx,dy in [(14,16,-11,-9),(14,15,-2,-14),(15,15,10,-13),(12,16,-12,-3),(14,16,11,-6),(15,17,-6,-7),(16,16,3,-9)]:
    tip=(ox+dx,oy+dy); mid=(ox+dx//2,oy+dy//2);fd.polygon([(ox,oy),(mid[0]-3,mid[1]+1),tip,(mid[0]+3,mid[1]-2)],fill='#37645a',outline='#314f4d');fd.line((ox,oy,*tip),fill='#79a476');fd.line((mid[0],mid[1],tip[0],tip[1]),fill='#a5b875')
for xx,yy in [(8,10),(19,6),(14,9)]:fd.rectangle((xx,yy,xx+2,yy+1),fill='#c7866b');fd.point((xx,yy),fill='#f4cc8a')
fern.save(out/'fern.png');props=[dict(image='relay.png',xy=[131,23])]
for pos in [(-7,-4),(11,0),(29,-9),(119,-9),(152,-5),(168,5),(2,57),(23,53),(91,58),(157,56),(177,60)]:
    world.paste(fern,pos,fern);props.append(dict(image='fern.png',xy=pos))
(out/'terrace.json').write_text(json.dumps(dict(tileSize=16,tileset='tiles.png',rows=ids,props=props),indent=1))
route=[]
for face,dx,dy in [('E',1,0),('S',0,1),('W',-1,0),('N',0,-1)]:
    count=12 if dx else 4
    for k in range(count):route.append((D.index(face)*5+1+k%4,dx*2,dy*2))
x,y=62,25;preview=[]
for i,dx,dy in route:
    scene=world.copy();scene.paste(frames[i],(x,y),frames[i]);preview.append(scene.resize((576,384),Image.Resampling.NEAREST));x+=dx;y+=dy
assert (x,y)==(62,25) and all(len({frames[j].tobytes() for j in range(a,b+1)})==b-a+1 for _,a,b in clips)
preview[0].save(out/'terrace.gif',save_all=True,append_images=preview[1:],duration=120,loop=0,disposal=2);preview[0].save(out/'terrace.png')
style=Image.new('RGB',(160,64),'#454d58');style.paste(world.crop((0,0,64,32)),(0,32));style.paste(prop,(75,32),prop)
for j in range(4):style.paste(frames[j*5],(j*32,0),frames[j*5])
for i,col in enumerate(colors.values()):ImageDraw.Draw(style).rectangle((108+i%7*7,40+i//7*7,114+i%7*7,46+i//7*7),fill='#'+col)
style.save(out/'style.png');print(out)
