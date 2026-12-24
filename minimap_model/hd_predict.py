"""CPU-only minimap candidate order. No game, network or account access."""
from pathlib import Path
import os
os.environ.update(OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",OMP_NUM_THREADS="1")
import cv2,numpy as np,math
D=Path(__file__).resolve().parent
def load():
 cv2.setNumThreads(1)
 def arrays(name,cap):
  # Inspect the uncompressed byte count before loading.
  import zipfile
  path=D/name
  with zipfile.ZipFile(path)as z:
   if sum(f.file_size for f in z.infolist())>cap:raise ValueError(name)
  with np.load(path,allow_pickle=False)as f:return dict(f)
 weights=arrays('net.npz',8<<20)
 index=arrays('points.npz',64<<20)
 import json
 meta=(D/'maps.json').read_bytes()
 remaining=(64<<20)-sum(a.nbytes for a in index.values())-max(256000,len(meta))
 ug=arrays('underground.npz',remaining)
 ug['maps']=json.loads(meta)
 index['underground']=ug
 return weights,index

def silu(x):return x/(1+np.exp(np.clip(-x,-80,80)))
def soft(x):
 e=np.exp(x-x.max())
 return e/e.sum()
def pooled(a,n):
 if len(a)==n:return a
 if len(a)%n==0:
  k=len(a)//n
  return a.reshape(n,k,n,k,-1).mean((1,3))
 cuts=np.arange(n)*len(a)//n;ends=((np.arange(n)+1)*len(a)+n-1)//n
 integral=cv2.integral(a,sdepth=cv2.CV_64F)
 if integral.ndim==2:integral=integral[:,:,None]
 parts=integral[ends]-integral[cuts]
 return ((parts[:,ends]-parts[:,cuts])/np.outer(ends-cuts,ends-cuts)[:,:,None]).astype('float32')

def neural(pic,m):
 def linear(x,k):return (m[k]@x)+m[k+'b']
 def norm(x,k):return ((x-x.mean())/np.sqrt(x.var()+1e-5))*m[k]+m[k+'b']
 def conv(x,k,n=1,s=1,dw=False,act=True):
  w=m[k];c=x.shape[2]
  if n==1:v=x.reshape(-1,c)
  else:
   a=np.pad(x,((n//2,n//2),(n//2,n//2),(0,0)))
   v=np.lib.stride_tricks.sliding_window_view(a,(n,n),(0,1))[::s,::s]
   if dw:v=np.einsum('ijcxy,cxy->ijc',v,w.reshape(c,n,n))
   else:v=v.transpose(0,1,3,4,2).reshape(-1,n*n*c)
  shape=(len(x)+s-1)//s
  if not dw:v=(v@w.T).reshape(shape,shape,-1)
  v+=m[k+'b']
  return silu(v)if act else v
 n=len(pic);axis=(np.arange(n)-n/2)*144/n;d=np.hypot(axis[:,None],axis[None])
 x=(pic.astype('float32')-120)/60;x[(d<11)|(d>63)]=0
 a=conv(conv(x,'s0',5,3),'s1',3,2)
 visibility=1/(1+np.exp(np.clip(-conv(conv(a,'conf',3),'cm',act=False),-80,80)))
 w=.025+.975*visibility**2
 def stats(x,weights=w):
  p=pooled(weights,len(x));p=p/p.sum()
  mu=(p*x).sum((0,1));var=((x-mu)**2*p).sum((0,1))
  return [mu,np.sqrt(var+1e-5)]
 b=a;texture=[]
 for i in range(6):
  k='L'+str(i)
  q=conv(conv(conv(b,k+'0',3,2 if i in (1,3)else 1,True),k+'1'),k+'2',act=False)
  b=silu(q) if i in (1,3)else b+q
  if i in (1,3,5):texture.extend(stats(b))
 b=conv(b,'mixer')
 mask=pooled(w,len(b))
 grid=(pooled(b*mask,2)/pooled(mask,2)).transpose(2,0,1).flatten()
 raw=np.concatenate(stats(a)+stats(b)+texture+[grid])
 prior=.1+.9*visibility
 fc=silu(linear(np.concatenate(stats(a,prior)+stats(b,prior)),'fc'))
 country,cell,zoom=[soft(linear(fc,k)*f)for k,f in zip(('country','zone','zoom'),m['coef'])]
 emb=norm(linear(silu(norm(linear(np.clip((raw-m['mu'])/m['std'],-5,5),'e0'),'e1')),'e3'),'e4')
 gates=[];local=[]
 for i in range(len(country)):
  k='x'+str(i)
  a=silu(norm(linear(np.clip((emb-m[k+'mu'])/m[k+'std'],-5,5),k+'0'),k+'1'))
  v=linear(silu(linear(a,k+'4')),k+'6')
  gates.append(v[0]);local.append(soft(v[1:]/1.65))
 area=.62*country+.38*soft(np.asarray(gates)/1.85)
 geo=np.zeros_like(cell)
 for i,v in enumerate(local):geo[m['x'+str(i)+'grid']]+=v*area[i]
 strength=.5*max(.05,1-cell.max())
 cell=(1-strength)*cell+strength*geo;cell/=cell.sum()
 wt=.35*(1-cell.max())
 cell=(1-wt)*cell+wt*soft(linear(emb,'wide')/2)
 c=np.clip((np.concatenate([raw,emb])-m['cmu'])/m['cstd'],-5,5)
 fine=soft(linear(silu(norm(linear(c,'c0'),'c1')),'c4')/1.7)
 wt=.32*(1-cell.max())
 prob=(1-wt)*cell+wt*np.bincount(m['parent'],weights=fine,minlength=len(cell))
 return prob,zoom

def predict(pic,model,votes=None):
 m,index=model
 if pic is None or pic.ndim!=3 or pic.shape[2]!=3 or pic.shape[0]!=pic.shape[1]or len(pic)<112:raise ValueError('Expected square BGR minimap >=112px')
 if len(pic)>144:pic=cv2.resize(pic,(144,144),interpolation=cv2.INTER_AREA)
 if votes is None:votes=consensus(pic,index)
 p,z=neural(pic,m)
 cells=m['cells']
 lookup={tuple(v):i for i,v in enumerate(cells.tolist())}
 bonus=np.zeros(len(cells))
 for x,y,scale,strength,num in votes:
  k=lookup.get((int(x//1024),int(y//1024)))
  if k is not None:bonus[k]=max(bonus[k],min(18,max(0,strength-.9)*2.2))
 order=np.argsort(-(np.log(p+1e-6)+bonus))
 zoom=m['scales'][np.argsort(-z)].tolist()
 if votes and votes[0][3]>2:
  top=votes[0][2];zoom.remove(top);zoom.insert(0,top)
 scores=np.log(p+1e-6)+bonus
 conf=soft(scores)
 hint=None
 if votes:
  x,y,scale,mass,count=votes[0]
  lead=lookup.get((int(x//1024),int(y//1024)))
  if lead==order[0] and mass>=4 and count>=5 and (len(votes)==1 or mass>=1.5*votes[1][3]):
   hint=dict(x=float(x),y=float(y),zoom=scale,mass=mass,support=count)
 return dict(hint=hint,cell=[dict(p=float(conf[i]))for i in order[:3]],preferred_bounds=[[x*1024,y*1024,(x+1)*1024,(y+1)*1024]for x,y in cells[order].tolist()],zoom=[dict(value=x)for x in zoom[:3]])

def landmarks(img,query):
 gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
 a=cv2.GaussianBlur(gray,(3,3),.65)
 corners=cv2.goodFeaturesToTrack(a,0,.001,4 if not query else 2,blockSize=3)
 if corners is None:return np.empty((0,2)),None
 pts=corners[:,0]
 if query:
  d=np.linalg.norm(pts-57.5,axis=1)
  pts=pts[(d<50)&(d>9)]
 else:
  # Avoid low contrast flat areas.
  v=cv2.cornerMinEigenVal(a,3)
  pts=pts[v[pts[:,1].astype(int),pts[:,0].astype(int)]>0.000045]
 kp=[cv2.KeyPoint(float(x*2+.5),float(y*2+.5),31,0)for x,y in pts]
 if not kp:return np.empty((0,2)),None
 kp,desc=cv2.ORB_create(nlevels=1,edgeThreshold=17).compute(cv2.resize(gray,None,fx=2,fy=2),kp)
 if desc is None:return np.empty((0,2)),None
 xy=(np.float32([p.pt for p in kp])-.5)/2
 return xy,desc

def keys(d,i):
 return d[:,i*3].astype('int32')+(d[:,i*3+1].astype('int32')<<8)+((d[:,i*3+2].astype('int32')&7)<<16)

def consensus(pic,index):
 img=cv2.resize(pic,(116,116),interpolation=cv2.INTER_AREA)
 xy,d=landmarks(img,True)
 if d is None:return []
 # use gradient energy to retain unobstructed, lower contrast terrain
 grad=cv2.morphologyEx(cv2.cvtColor(img,cv2.COLOR_BGR2GRAY),cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))
 ink=cv2.blur((grad>78).astype(np.float32),(13,13))
 order=np.argsort(ink[xy[:,1].astype(int),xy[:,0].astype(int)]+.00024*np.arange(len(d)))[:150]
 xy=xy[order];d=d[order,:16]
 gray=cv2.resize(cv2.cvtColor(img,cv2.COLOR_BGR2GRAY),None,fx=2,fy=2)
 offsets=[(1,0),(0,1),(1,1),(-1,0),(0,-1),(-1,-1),(1,-1),(-1,1)]
 pos=(2*xy[None,:,:]+np.float32(offsets)[:,None,:]).reshape(-1,2).tolist()
 kp=[cv2.KeyPoint(x,y,31,0,0,0,i%len(xy))for i,(x,y)in enumerate(pos)]
 kp,more=cv2.ORB_create(nlevels=1,edgeThreshold=17).compute(gray,kp)
 group=np.arange(len(d))
 if more is not None:
  d=np.concatenate([d,more[:,:16]])
  group=np.r_[group,[p.class_id for p in kp]]
  xy=np.vstack([xy,(np.float32([p.pt for p in kp])-.5)/2])
 query=[];ref=[]
 for i in range(4):
  k=keys(d,i);p=index['ptr'+str(i)]
  start=p[k];length=p[k+1]-start
  length[length>25]=0
  j=np.repeat(np.arange(len(d),dtype='int32'),length)
  col=start[j]+np.arange(len(j),dtype='int32')-np.repeat(np.cumsum(length,dtype='int32')-length,length)
  query.append(j);ref.append(index['ix'+str(i)][col])
 q=np.concatenate(query);r=np.concatenate(ref)
 dist=np.bitwise_count(d[q]^index['d'][r]).sum(1,dtype=np.int16)
 use=dist<=30
 if use.sum()>6000:use=np.argpartition(dist,5999)[:6000]
 q=q[use];r=r[use];dist=dist[use]
 if not len(q):return []
 z=index['z'][r].astype('int32')
 xy0=index['xy'][r]-(xy[q]-57.5)*347.4/(116*z[:,None])
 # Staggered grids prevent coherent votes from splitting at arbitrary bin edges.
 xy0=np.tile(xy0,(2,1));z=np.tile(z,2);dist=np.tile(dist,2);q=np.tile(q,2)
 phase=np.repeat(np.arange(2,dtype='int32'),len(q)//2)
 ij=np.rint(xy0*z[:,None]/13+phase[:,None]*.5).astype('int32')
 key=ij[:,0]+8192*ij[:,1]+z*67108864+phase*536870912
 weights=np.minimum(1.,(34.-dist)/22)**2
 # At most one vote per query point per hypothesis.
 q=group[q]
 sort=np.lexsort((dist,q,key))
 a=sort[np.r_[True,(np.diff(key[sort])!=0)|(np.diff(q[sort])!=0)]]
 u=np.flatnonzero(np.r_[True,np.diff(key[a])!=0])
 mass=np.add.reduceat(weights[a],u)
 votes=[]
 for win in np.argsort(-mass)[:16]:
  pos=u[win];end=u[win+1]if win+1<len(u) else len(a)
  if end-pos<2:continue
  b=a[pos:end];v=(xy0[b]*weights[b,None]).sum(0)/mass[win]
  if any(abs(x-v[0])+abs(y-v[1])<18 for x,y,*_ in votes):continue
  votes.append((*v,int(z[b[0]]),float(mass[win]),len(b)))
 return votes
def verify_region(pic,bounds,zoom,tiles,origin,local=False):
 # Refine a proposed surface cell with the full resolution map, never with a class score alone.
 left,top,right,bottom=bounds
 units=347.4/zoom
 margin=math.ceil(units/2)+8
 ox,oy=origin
 lo=left+ox-margin;hi=top+oy-margin
 side=right-left+2*margin
 area=np.zeros((side,side),np.uint8)
 for j in range(hi//256,(hi+side-1)//256+1):
  for i in range(lo//256,(lo+side-1)//256+1):
   path=tiles/f'{i}_{j}.webp'
   if not path.is_file():continue
   image=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)
   if image is None:continue
   x=i*256-lo;y=j*256-hi
   l=max(0,x);u=max(0,y);r=min(side,x+256);b=min(side,y+256)
   area[u:b,l:r]=image[u-y:b-y,l-x:r-x]
 n=104
 size=round(side*n/units)
 if size<104 or size>1800:return None
 def high(gray):
  v=gray.astype('float32')
  return np.clip(v-cv2.GaussianBlur(v,(0,0),4),-10,10)
 reference=high(cv2.resize(area,(size,size),interpolation=cv2.INTER_AREA if size<=side else cv2.INTER_LINEAR))
 query=high(cv2.resize(cv2.cvtColor(pic,cv2.COLOR_BGR2GRAY),(n,n),interpolation=cv2.INTER_AREA))
 yy,xx=np.mgrid[:n,:n];dist=np.hypot(xx-51.5,yy-51.5)
 mask=((dist<44)&(dist>13)).astype(np.uint8)
 result=cv2.matchTemplate(reference,query,cv2.TM_CCORR_NORMED,mask=mask)
 result[~np.isfinite(result)|(result>1)]=-1
 _,best,_,(x,y)=cv2.minMaxLoc(result)
 patch=result[y-1:y+2,x-1:x+2].copy() if 0<x<result.shape[1]-1 and 0<y<result.shape[0]-1 else None
 cv2.circle(result,(x,y),6,-1,-1)
 other=cv2.minMaxLoc(result)[1]
 target=reference[y:y+n,x:x+n]
 def corr(m):
  a=query[m];b=target[m]
  return float((a@b)/max(1,np.linalg.norm(a)*np.linalg.norm(b)))
 halves=[corr((mask>0)&q) for q in (xx<52,xx>=52,yy<52,yy>=52)]
 if best<.50 or best-other<.10 or min(halves)<.25:return None
 # Keep a guard band around the peak to avoid accepting a truncated maximum.
 if local and (best<.65 or best-other<.16 or min(halves)<.40 or
               min(x,y,result.shape[1]-1-x,result.shape[0]-1-y)<7):return None
 # Subpixel correction comes from the unsuppressed peak's neighbours.
 def refine(a,b,c):
  bend=a-2*b+c
  return float(np.clip(.5*(a-c)/bend,-.5,.5)) if bend < -1e-6 else 0.
 dx=refine(*patch[1]) if patch is not None else 0.
 dy=refine(*patch[:,1]) if patch is not None else 0.
 return dict(map=2,group=0,floor=0,zoom=zoom,lng=left-margin+(x+52+dx)*side/size,
             lat=top-margin+(y+52+dy)*side/size,score=best,margin=best-other)

def shore(pic,box,tiles,ox,oy):
 left,top=box[:2]
 margin=180;lo=ox+left-margin;hi=oy+top-margin;side=1024+margin*2
 area=np.zeros((side,side,3),np.uint8)
 for j in range(hi//256,(hi+side-1)//256+1):
  for i in range(lo//256,(lo+side-1)//256+1):
   path=tiles/f'{i}_{j}.webp'
   if not path.is_file():continue
   image=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
   if image is None:continue
   x=i*256-lo;y=j*256-hi;l=max(0,x);u=max(0,y);r=min(side,x+256);b=min(side,y+256)
   area[u:b,l:r]=image[u-y:b-y,l-x:r-x]
 def color(img):
  b,g,r=cv2.split(img.astype('float32'))
  return cv2.GaussianBlur(np.clip((np.minimum(b,g)-r-78)/50,0,1)*np.clip((g-126)/48,0,1),(0,0),1.8)
 ref=color(area);q=color(cv2.resize(pic,(348,348)))
 yy,xx=np.mgrid[:348,:348];dd=np.hypot(yy-174,xx-174)
 mask=((dd>29)&(dd<156)).astype('uint8')
 res=cv2.matchTemplate(ref,q,cv2.TM_CCORR_NORMED,mask=mask)
 res[(res>1)|~np.isfinite(res)]=-1
 _,score,_,(x,y)=cv2.minMaxLoc(res)
 cv2.circle(res,(x,y),15,-1,-1)
 gap=score-cv2.minMaxLoc(res)[1]
 if score<.70 or gap<.16:return None
 a=ref[y:y+348,x:x+348]
 # Both the near island and an independent outer coast must support the offset.
 for mm in [mask&(dd<80),mask&(dd>=80)]:
  v=q[mm>0];b=a[mm>0]
  if min(v.sum(),b.sum())<20 or v@b/max(.01,np.linalg.norm(v)*np.linalg.norm(b))<.65:return None
 return dict(map=2,group=0,floor=0,zoom=1.,lng=left-margin+x+174,lat=top-margin+y+174,
             score=score,margin=gap,method='coast')

def surface(pic,model,tiles,origin,previous=None,previous_area=None,progressive=True,trace=None,votes=None):

 pred=predict(pic,model,votes)
 hint=pred['hint']
 if trace is not None:trace.update(hint=hint,attempts=[],stage='region')
 if progressive and hint:
  zoom=hint['zoom']
  # Radii in the 104-pixel verification frame. Use the same scale as the vote.
  x,y=round(hint['x']),round(hint['y'])
  for radius in (12,36,96):
   half=math.ceil(radius*347.4/(104*zoom))
   if half>=512:break
   box=[x-half,y-half,x+half,y+half]
   if trace is not None:trace['attempts'].append(half)
   found=verify_region(pic,box,zoom,tiles,origin,local=True)
   if found and max(abs(found['lng']-x),abs(found['lat']-y))<=half:
    if trace is not None:trace['stage']='local'+str(radius)
    return dict(found,rank=1,normalized=False,method='local',radius=half)

 gray=cv2.cvtColor(pic,cv2.COLOR_BGR2GRAY)
 bright=np.median(gray)>165 and pred['cell'][0]['p']<.5
 guesses=[pred]
 if bright:guesses.insert(0,predict(cv2.convertScaleAbs(pic,alpha=.65),model))
 blue,green,red=cv2.split(pic.astype('float32'))
 sea=np.mean((blue>red+35)&(green>red+18)&(blue>green))>.48
 if sea and previous_area is not None:
  area=previous_area()
  if area and area['map']==2 and not area.get('floor'):
   cx=(area['left']+area['right'])*.5;cy=(area['top']+area['bottom'])*.5
   old=[math.floor(cx/1024)*1024,math.floor(cy/1024)*1024]
   pos=shore(pic,old+[old[0]+1024,old[1]+1024],tiles,*origin)
   if pos:return dict(pos,rank=0,normalized=False)
 seen=set()
 for guess in guesses:
  zooms=[v['value'] for v in guess['zoom'] if v['value'] in (1.,1.5,2.,2.5,3.)]
  for rank,box in enumerate(guess['preferred_bounds'][:3],1):
   for z in zooms[:2]:
    key=(*box,z)
    if key in seen:continue
    seen.add(key)
    loc=verify_region(pic,box,z,tiles,origin)
    if loc is None and sea and z==1.:
     loc=shore(pic,box,tiles,*origin)
    if loc is None and previous and z>=2 and np.median(gray)>165:
     # A historical snapshot has a different y origin. Only use its geometry
     # for high-contrast matches in a missing tile, never in preference to live tiles.
     older,old_origin=previous
     alt=verify_region(pic,box,z,older,old_origin)
     if alt and alt['score']>=.65:
      i=math.floor((alt['lng']+origin[0])/256);j=math.floor((alt['lat']+origin[1])/256)
      if not (tiles/f'{i}_{j}.webp').is_file():
       loc=dict(alt,method='archived-tile')
    if loc:return dict(loc,rank=rank,normalized=guess is not pred)
 return None


def underground(pic,idx,zoom=2,fast=False):
 size=round(232/zoom)
 img=cv2.resize(pic,(size,size),interpolation=cv2.INTER_AREA if size<len(pic)else cv2.INTER_LINEAR)
 gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
 points=cv2.goodFeaturesToTrack(cv2.GaussianBlur(gray,(3,3),.65),0,.001,2,blockSize=3)
 if points is None:return []
 pts=points[:,0];d=np.linalg.norm(pts-(size-1)/2,axis=1)
 pts=pts[(d<.43*size)&(d>.075*size)][:(52 if fast else 150)]
 if not len(pts):return []
 kp=[cv2.KeyPoint(float(2*x+u),float(2*y+v),31,0,0,0,i) for i,(x,y)in enumerate(pts.tolist())for u,v in (((0,0),(1,1))if fast else ((0,0),(0,1),(1,0),(1,1),(-1,0),(0,-1)))]
 kp,desc=cv2.ORB_create(nlevels=1,edgeThreshold=17).compute(cv2.resize(gray,None,fx=2,fy=2),kp)
 if desc is None:return []
 desc=desc[:,:16]
 xy=(np.float32([p.pt for p in kp])-.5)/2
 ids=np.int32([p.class_id for p in kp])
 pairs=[]
 for i in range(3):
  k=desc[:,i*3].astype('int32')+256*desc[:,i*3+1].astype('int32')
  ptr=idx['ptr'+str(i)]
  start=ptr[k];n=ptr[k+1]-start;n[n>20]=0
  j=np.repeat(np.arange(len(n),dtype='int32'),n)
  r=idx['ix'+str(i)][start[j]+np.arange(len(j),dtype='int32')-np.repeat(np.cumsum(n,dtype='int32')-n,n)]
  pairs.append(np.stack((j,r)))
 q,r=np.hstack(pairs)
 dist=np.bitwise_count(desc[q]^idx['d'][r]).sum(1,dtype=np.int16)
 use=dist<=33
 if use.sum()>6000:use=np.argpartition(dist,5999)[:6000]
 q,r,dist=q[use],r[use],dist[use]
 if not len(q):return []
 p=idx['pos'][r]
 centre=p[:,:2]-xy[q]+(size-1)/2
 ij=np.rint(centre/5).astype('int32')
 k=ij[:,0]+2048*ij[:,1]+4194304*p[:,2].astype('int32')
 order=np.lexsort((dist,ids[q],k))
 a=order[np.r_[True,(np.diff(k[order])!=0)|(np.diff(ids[q[order]])!=0)]]
 u=np.flatnonzero(np.r_[True,np.diff(k[a])!=0])
 w=np.minimum(1.,(38.-dist)/22)**2
 sums=np.add.reduceat(w[a],u)
 votes=[]
 for i in np.argsort(-sums)[:8]:
  b=a[u[i]:u[i+1]if i+1<len(u)else len(a)]
  if len(b)<2:continue
  votes.append((int(p[b[0],2]),*(centre[b]*w[b,None]).sum(0)/sums[i]*(347.4/232),float(sums[i]),len(b),zoom))
 return votes

def attributes(pic,votes):
 gray=cv2.resize(cv2.cvtColor(pic,cv2.COLOR_BGR2GRAY),(32,32),interpolation=cv2.INTER_AREA)
 val=gray[4:-4,4:-4]
 hist=np.bincount(val.ravel()//16,minlength=16)/val.size
 first=votes[0] if votes else [0,0,0,0,0]
 other=max([v[3]for v in votes if v[0]!=first[0]]+[0])
 return np.float32([min(first[3],8),min(first[4],10),min(first[3]-other,6),np.mean(val<80),np.sort(hist)[-2:].sum(),val.std()/100])

def probe_floor(pic,idx):
 best=[]
 for z in (2,3,1):
  c=underground(pic,idx,z,True)
  if c and (not best or c[0][3]>best[0][3]):best=c
  if best and best[0][3]>=3:break
 return best

def floor_candidates(pic,idx,thorough=False):
 # The classifier only changes search order. Never veto an alternate map.
 votes=probe_floor(pic,idx)
 f=attributes(pic,votes)
 logit=float((f-idx['mean'])@idx['coeff']+idx['intercept'][0])
 prior=1/(1+math.exp(-max(-30,min(logit,30))))
 # A weak cue is not enough for an exhaustive multi-scale query on the fast path.

 choices=[]
 for z in dict.fromkeys(([votes[0][5]] if votes and votes[0][3]>=1.6 else [2])+([2,3,1] if thorough else [])):
  cand=underground(pic,idx,z)
  choices.extend(cand)
  if cand and cand[0][3]>=8 and cand[0][4]>=9:break
 ordered=sorted(choices,key=lambda v:-v[3]);result=[];used=set()
 for c in ordered:
  if c[0] in used:continue
  used.add(c[0]);result.append(c)
 return prior,result

def verify_floor(pic,idx,v,folder):
 i,x,y,mass,count,zoom=v
 group,floor,left,top,width,height,path=idx['maps'][i]
 if width*height>3000000:return None
 src=(folder/path).resolve()
 if not src.is_relative_to(folder.resolve()) or not src.is_file():return None
 im=cv2.imdecode(np.frombuffer(src.read_bytes(),np.uint8),-1)
 if im is None or im.shape[:2]!=(height,width):return None
 size=104;unit=347.4/zoom/size;span=round(144*unit)
 patch=cv2.getRectSubPix(im[:,:,:3].copy() if im.ndim==3 else im,(span,span),(float(x)-.5,float(y)-.5))
 if patch.ndim==3:patch=cv2.cvtColor(patch,cv2.COLOR_BGR2GRAY)
 if im.ndim==3 and im.shape[2]==4:
  alpha=cv2.getRectSubPix(im[:,:,3],(span,span),(float(x)-.5,float(y)-.5))
  patch=cv2.multiply(patch,alpha,scale=1/255)
 def high(a):
  f=a.astype('float32')
  return np.clip(f-cv2.GaussianBlur(f,(0,0),4),-10,10)
 a=high(cv2.resize(patch,(144,144),interpolation=cv2.INTER_AREA))
 b=high(cv2.resize(cv2.cvtColor(pic,cv2.COLOR_BGR2GRAY),(size,size),interpolation=cv2.INTER_AREA))
 yy,xx=np.mgrid[:size,:size];d=np.hypot(xx-51.5,yy-51.5)
 mask=((d>13)&(d<44)).astype('uint8')
 s=cv2.matchTemplate(a,b,cv2.TM_CCORR_NORMED,mask=mask)
 s[~np.isfinite(s)|(s>1)]=-1
 _,score,_,(u,vv)=cv2.minMaxLoc(s)
 cv2.circle(s,(u,vv),6,-1,-1)
 gap=score-cv2.minMaxLoc(s)[1]
 if score<.65 or gap<.16 or max(abs(u-20),abs(vv-20))>13:return None
 target=a[vv:vv+104,u:u+104]
 for half in (xx<52,xx>=52,yy<52,yy>=52):
  use=(mask>0)&half
  q=b[use];p=target[use]
  if float(q@p)/max(1,float(np.linalg.norm(q)*np.linalg.norm(p)))<.40:return None
 return dict(map=2,group=group,floor=floor,zoom=zoom,lng=left+x+(u-20)*span/144,lat=top+y+(vv-20)*span/144,score=score,margin=gap,method='floor')

def route(pic,model):
 if pic is None or pic.ndim!=3 or pic.shape[2]!=3 or pic.shape[0]!=pic.shape[1]or len(pic)<112:raise ValueError('Expected square BGR minimap >=112px')
 im=cv2.resize(pic,(144,144),interpolation=cv2.INTER_AREA) if len(pic)>144 else pic
 votes=consensus(im,model[1])
 strong=bool(votes and votes[0][3]>=4 and votes[0][4]>=5 and (len(votes)==1 or votes[0][3]>=1.5*votes[1][3]))
 trace={}
 c=None if strong else evaluate_floor(pic,model[1]['underground'],trace)
 if c and (trace['probability']>=.5 or c[3]>=8):return 'floor',votes,c,trace
 return 'surface',votes,c,trace

def evaluate_floor(pic,idx,trace,thorough=False):
 p,ranked=floor_candidates(pic,idx,thorough)
 trace.update(probability=p,shortlist=[idx['maps'][v[0]][1]for v in ranked[:3]])
 if not ranked:return None
 c=ranked[0]
 if c[3]<4 or c[4]<5 or (len(ranked)>1 and c[3]<ranked[1][3]*1.5):return None
 group,floor,x,y,*_=idx['maps'][c[0]]
 cx=x+c[1];cy=y+c[2]
 trace['floor_hint']=dict(map=2,group=group,floor=floor,zoom=c[5],left=cx-500,right=cx+500,top=cy-500,bottom=cy+500)
 return c

def locate_surface(pic,model,tiles,origin,previous=None,previous_area=None,progressive=True,trace=None):
 if trace is None:trace={}
 idx=model[1]['underground']
 mode,votes,c,meta=route(pic,model)
 trace.update(meta,route=mode)

 def confirm(c):
  result=verify_floor(pic,idx,c,tiles.parent.parent)
  if result:trace['stage']='floor'
  return result
 if mode=='floor':
  result=confirm(c)
  if result:return result
  c=None
 result=surface(pic,model,tiles,origin,previous,previous_area,progressive,trace,votes)
 if result:return result
 if not c:c=evaluate_floor(pic,idx,trace,True)
 return confirm(c) if c else None

if __name__=='__main__':
 import json,sys
 im=cv2.imdecode(np.frombuffer(Path(sys.argv[1]).read_bytes(),np.uint8),1)
 model=load()
 if len(sys.argv)>2:
  directory=Path(sys.argv[2]).resolve()
  grid=next(a for a in (v.split('\t')for v in (directory/'manifest.tsv').read_text('utf8').splitlines())if a[:2]==['grid','2'])
  tiles=(directory/grid[-1]).resolve()
  if not tiles.is_relative_to(directory) or grid[4]!='256':raise ValueError('Unexpected tile grid')
  result=locate_surface(im,model,tiles,tuple(map(int,grid[5:7])))
  if result is None:result={'status':'unverified','fallback':'global_now'}
 else:
  mode,votes,c,meta=route(im,model)
  result=dict(route=mode,**meta)
  if mode=='surface':result.update(predict(im,model,votes))
 print(json.dumps(result,ensure_ascii=False,indent=2))
