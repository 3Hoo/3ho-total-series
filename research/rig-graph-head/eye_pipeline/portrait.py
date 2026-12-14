import hashlib
import json
from pathlib import Path
import math
from PIL import Image


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load(observation):
    data=json.loads(Path(observation).read_text(encoding='utf8'))
    if data.get('schema')!='eye_observer.v1' or data.get('status')!='observed':
        raise ValueError('need a bilateral eye observation, not an occlusion failure')
    src=Path(data['image']['path'])
    if digest(src)!=data['image']['sha256']:raise ValueError('source image changed')
    with Image.open(src) as im:
        im=im.convert('RGBA'); rgb=Image.alpha_composite(Image.new('RGBA',im.size,(224,224,224,255)),im).convert('RGB')
    return rgb,data


def portrait_box(image,data,factor=4.0):
    a,b=(data['eyes'][s]['iris']['centroid_xy_px'] for s in ('image_left','image_right'))
    gap=math.dist(a,b);side=round(factor*gap);x=round((a[0]+b[0])/2-side/2);y=round((a[1]+b[1])/2-.32*gap-side/2)
    if side<48 or min(x,y)<0 or x+side>image.width or y+side>image.height:
        raise ValueError('head crop is too small or extends outside the image')
    return (x,y,x+side,y+side)
