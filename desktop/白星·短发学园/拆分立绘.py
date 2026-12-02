"""Cut the painted student portrait into registered PSD layers and a Cubism texture atlas."""
from pathlib import Path
import json, base64
import cv2
import numpy as np
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer
from psd_tools.constants import Compression

base=Path(__file__).resolve().parent
out=base.parent/'stage/student'
out.mkdir(exist_ok=True)
rig=json.loads((base/'骨架.json').read_text(encoding='utf-8'))
src=np.array(Image.open(base/'白星·短发学园.png').convert('RGBA'))
h,w=src.shape[:2]
layers={}
def polygon(points):
    m=np.zeros((h,w),np.uint8)
    cv2.fillPoly(m,[np.int32(points)],255)
    return m
def extract(img,mask):
    layer=img.copy()
    layer[:,:,3]=np.minimum(layer[:,:,3],mask)
    img[:,:,3][mask>0]=0
    return layer
def polycut(img,points):
    return extract(img,polygon(points))
def repair(img,mask):
    img[:,:,:3]=cv2.inpaint(img[:,:,:3].copy(),mask,4,cv2.INPAINT_TELEA)
    img[:,:,3][mask>0]=253
def separate(img,mask):
    layer=extract(img,mask)
    repair(img,mask)
    return layer

body=src.copy()
head=polycut(body,[(0,0),(w,0),(w,697),(822,695),(705,700),(654,680),(623,651),(619,573),
 (597,588),(575,602),(556,610),(546,609),(527,603),(494,586),(464,566),(465,647),(442,666),
 (417,685),(370,710),(230,713),(0,708)])
# These cuts follow clothing seams and the silhouette of the held notebook.
layers['CoatSleeveL']=polycut(body,[(0,703),(220,714),(243,768),(256,846),(265,973),(267,1110),(271,1221),(300,1316),(315,1426),(305,1536),(0,1536)])
layers['BookHand']=polycut(body,[(535,1329),(553,1302),(565,1294),(583,1120),(588,1112),(787,1066),
 (797,1067),(800,1081),(818,1083),(826,1088),(802,1233),(758,1262),(724,1283),(738,1320),
 (752,1364),(731,1395),(693,1423),(669,1441),(596,1469),(576,1464),(566,1447),(549,1431),
 (539,1412),(536,1391),(533,1371),(542,1351)])
layers['CoatSleeveR']=polycut(body,[(w,719),(842,730),(818,827),(809,907),(805,1006),(796,1082),
 (819,1085),(803,1226),(750,1266),(708,1278),(722,1344),(711,1408),(690,1431),(714,1463),
 (805,1506),(854,1494),(892,1536),(w,1536)])
layers['Coat']=body
# Crown and lower locks retain continuous attachment through shared vertex weights.
layers['Ribbon']=polycut(head,[(118,0),(401,0),(445,28),(443,49),(398,64),(349,80),(320,109),(297,156),
 (275,216),(264,266),(248,298),(239,338),(204,408),(180,461),(123,467)])
for id,pts in [('LockL',[(0,474),(316,467),(360,507),(424,570),(461,607),(466,696),(429,724),(0,724)]),
               ('LockR',[(718,484),(1024,455),(1024,712),(630,711),(617,626),(642,563)])]:
    layers[id]=polycut(head,pts)
# Each lid is an opaque piece of the adjacent skin. The actor's actual lashes are
# registered along its lower edge. Moving the lid covers the stationary iris.
for side,marks in rig['eyes'].items():
    xs,top,closed=[np.array(marks[k],float) for k in ('x','top','closed')]
    eye_x=np.arange(int(xs[0])-1,int(xs[-1])+2)
    upper=np.interp(eye_x,xs,top);shut=np.interp(eye_x,xs,closed)
    lower=shut+7*np.sin(np.pi*(eye_x-eye_x[0])/(eye_x[-1]-eye_x[0]))+2
    outline=list(zip(eye_x,upper-3))+list(zip(eye_x[::-1],lower[::-1]))
    eye=separate(head,polygon(outline));layers['Eye'+side]=eye
    yy,xx=np.mgrid[0:h,0:w]
    # Repaint the skin behind the eye from the character's adjacent clear
    # cheek tone. Inpainting against dark lashes leaves brown iris ghosts.
    patch=polygon(outline)>0
    sy=423 if side=='L' else 415
    sx=np.clip(eye_x,401 if side=='L' else 592,495 if side=='L' else 670)
    skin=np.median(src[sy:sy+4,sx,:3],axis=0)
    skin=cv2.GaussianBlur(skin[None,:,:],(17,1),4)[0]
    columns=np.clip(xx[patch]-eye_x[0],0,len(eye_x)-1)
    lid_tint=np.clip((np.interp(xx[patch],eye_x,shut)-yy[patch])/34,0,1)
    head[patch,:3]=np.clip(skin[columns]-lid_tint[:,None]*np.array([.8,3.4,3.3]),0,255).astype(np.uint8)
    # Full-closure texture uses inpainted local skin, and a tapered lash edge.
    shut_y=np.interp(xx,xs,closed)
    progress=np.clip((xx-xs[0])/(xs[-1]-xs[0]),0,1)
    strength=np.sin(np.pi*progress)**.52
    thick=1.0+2.1*strength
    mask=polygon(list(zip(eye_x,upper-3))+list(zip(eye_x[::-1],(shut+1.8)[::-1])))
    lid=head.copy();lid[:,:,3]=mask
    lash=np.clip((1-abs(yy-shut_y)/thick)*1.45,0,1)*strength
    lid[:,:,:3]=np.round(lid[:,:,:3]*(1-lash[:,:,None])+np.array([75,44,41])*lash[:,:,None])
    layers['Lid'+side]=lid
# Preserve both painted lips; split them exactly along the artist's seam.
mouth=rig['mouth']; mx=np.arange(505,603)
seam=np.interp(mx,mouth['x'],mouth['seam'])
upper=seam-12;lower=seam+19
mask=polygon(list(zip(mx,upper))+list(zip(mx[::-1],lower[::-1])))
lip=separate(head,mask)
topmask=polygon(list(zip(mx,upper))+list(zip(mx[::-1],seam[::-1])))
layers['UpperLip']=extract(lip,topmask);layers['LowerLip']=lip
inside=np.zeros_like(src)
for i in range(5,93):
    x=mx[i];u=np.clip((x-510)/87,0,1);bulge=np.sin(np.pi*u)**.72
    y_top=seam[i]-3*bulge;y_bottom=seam[i]+1+17*bulge
    for y in range(int(y_top)-1,int(y_bottom)+2):
        f=np.clip((y-y_top)/max(1,y_bottom-y_top),0,1)
        color=np.array([101,48,55])+(np.array([181,97,98])-np.array([101,48,55]))*max(0,(f-.43)/.57)
        inside[y,x]=[*color.astype(int),255]
layers['MouthInside']=inside
layers['Head']=head
order=['Coat','CoatSleeveL','CoatSleeveR','BookHand','Head','LockL','LockR','Ribbon','EyeL','EyeR','LidL','LidR','MouthInside','UpperLip','LowerLip']
psd=PSDImage.new('RGBA',(w,h),color=(0,0,0,0))
items=[]
for id in order:
    im=Image.fromarray(layers[id]);bounds=im.getchannel('A').getbbox();tile=im.crop(bounds)
    layer=PixelLayer.frompil(tile,psd,id,top=bounds[1],left=bounds[0],compression=Compression.RLE)
    if id.startswith('Lid') or id=='MouthInside':layer.visible=False
    items.append((id,bounds,tile))
psd.save(base/'白星·短发学园分层.psd')
# Pack tight bounds with 3 px clear gutters to prevent texture bleed at the edges.
size=2048;atlas=Image.new('RGBA',(size,size));spaces=[(0,0,size,size)];meta={}
for id,b,tile in sorted(items,key=lambda item:-max(item[2].size)):
    tw,th=tile.size;rw,rh=tw+6,th+6
    valid=[(sw*sh-rw*rh,i) for i,(x,y,sw,sh) in enumerate(spaces) if sw>=rw and sh>=rh]
    if not valid:raise ValueError('Atlas overflow '+id)
    _,idx=min(valid);x,y,sw,sh=spaces.pop(idx)
    if sw-rw>sh-rh:spaces.extend([(x+rw,y,sw-rw,sh),(x,y+rh,rw,sh-rh)])
    else:spaces.extend([(x+rw,y,sw-rw,rh),(x,y+rh,sw,sh-rh)])
    atlas.paste(tile,(x+3,y+3))
    # Conservative 8px coverage lets the exporter discard transparent triangles.
    alpha=np.asarray(tile.getchannel('A'))
    padded=np.pad(alpha,((0,(-th)%8),(0,(-tw)%8)))
    occupied=padded.reshape(padded.shape[0]//8,8,padded.shape[1]//8,8).max(axis=(1,3))>0
    meta[id]={'box':b,'atlas':[x+3,y+3],'coverage':base64.b64encode(np.packbits(occupied,bitorder='little')).decode('ascii')}
atlas.save(out/'student.2048.png')
(base/'网格定位.json').write_text(json.dumps({id:meta[id] for id in order},indent=2),encoding='utf-8')
im=Image.fromarray(src)
im.save(out/'standing.webp',quality=95)
profile=Image.new('RGBA',(740,740),'#f0e9dc');profile.alpha_composite(im.crop((150,0,890,740)))
profile.resize((512,512),Image.Resampling.LANCZOS).convert('RGB').save(out/'avatar.png')
print('PSD and atlas',len(order),'layers')
