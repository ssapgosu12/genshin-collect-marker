"""Deterministic HoYoLAB mark/unmark verification. No LLM or screen matching.

Uses a dedicated browser profile and the account's ordinary same-site session.
Never reads/export cookies or changes any marker other than the requested ID.
"""
import argparse
import asyncio
import hashlib
import json
import os
import math
import time
import sys
import subprocess
from functools import lru_cache
from urllib.request import Request, urlopen
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright, Error as PlaywrightError

ROOT = Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
STATE = ROOT / "official-mark-state.json"
RESULT = ROOT / "official-mark-result.json"
API = "https://sg-public-api.hoyolab.com/common/map_user/ys_obc/v1/map/point/"
MAP = "https://act.hoyolab.com/ys/app/interactive-map/index.html?lang=ko-kr"
# Official regional investigation containers, not generic Mora investigation pins.
MORA_LABEL_IDS = frozenset((129,359,366,596,329,723,819,838))
OCULUS_ELEMENTS = {5:'바람',6:'바위',194:'번개',403:'풀',508:'물',626:'불',694:'달',833:'얼음'}
OTHER_LABEL_IDS = frozenset((85,111,112,356))


def collectible_kind(name, category=None, label_id=None):
    name = ' '.join(name.lower().split())
    if label_id in MORA_LABEL_IDS or 'mora chest' in name or ('모라' in name and '상자' in name):
        return 'mora'
    if label_id in OCULUS_ELEMENTS or name.endswith('oculus') or '신의 눈동자' in name:
        return 'oculus'
    if category in (13,186):
        return 'chest'
    if 'chest' in name.split():
        return 'chest'
    if category==4 or label_id in OTHER_LABEL_IDS:
        return 'mora'
    return None


def collectible_name(target):
    kind=target.get('kind')
    label=int(target.get('label_id') or 0)
    name=' '.join(target.get('label_name','').split())
    if kind=='oculus':
        element=OCULUS_ELEMENTS.get(label)
        if not element and '신의 눈동자' in name:
            element=name.split('신의 눈동자')[0].strip()
        return f'신의 눈({element})' if element else '신의 눈'
    if kind=='chest':
        detail={17:'평범',44:'정교',45:'진귀',46:'화려',269:'신묘',
                18:'선령',205:'번개 선령',148:'따뜻한 선령'}.get(label,name)
        return f'상자({detail})' if detail else '상자'
    if kind=='mora':
        detail='모라상자' if label in MORA_LABEL_IDS or '모라' in name and '상자' in name else name
        detail={85:'전망 포인트',111:'서적',112:'레시피',356:'음반'}.get(label,detail)
        return f'기타({detail})' if detail else '기타'
    return '수집품'


def catalog_get(map_id,route,lang='en-us'):
    base='https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc'
    url=base+route+f'&map_id={map_id}&app_sn=ys_obc&lang={lang}'
    with urlopen(Request(url,headers={'Origin':'https://act.hoyolab.com','Referer':'https://act.hoyolab.com/'}),timeout=30) as response:
        body=json.load(response)
    if body.get('retcode')!=0:
        raise RuntimeError('공식 수집품 목록 조회 실패')
    return body['data']


@lru_cache(maxsize=8)
def map_place_labels(map_id):
    rows=[]
    def add(nodes):
        for node in nodes:
            if int(node.get('map_id',map_id))==map_id and node.get('name'):
                bounds=[float(node[key]) for key in ('l_x','l_y','r_x','r_y')]
                if all(math.isfinite(value) for value in bounds):rows.append((node['name'],bounds))
            add(node.get('children') or [])
    add(catalog_get(map_id,'/v1/map/map_anchor/list?',lang='ko-kr')['list'])
    return rows


def collectible_place(target):
    x,y=float(target['x']),float(target['y'])
    containing=[]
    for name,(left,top,right,bottom) in map_place_labels(int(target['map'])):
        left,right=sorted((left,right));top,bottom=sorted((top,bottom))
        if left<=x<=right and top<=y<=bottom:
            containing.append(((right-left)*(bottom-top),name))
    return min(containing)[1]+' 인근' if containing else '공식 지도'


def classified_labels(tree,label_names=None):
    labels={}
    categories=set()
    def walk(node, category):
        children=node.get('children') or []
        if children:
            for child in children:
                walk(child,category)
        else:
            kind=collectible_kind(node.get('name',''),category,int(node['id']))
            if kind:
                labels[int(node['id'])]=kind
                categories.add(category)
                if label_names is not None:label_names[int(node['id'])]=node.get('name','')
    for node in tree:
        walk(node,int(node['id']))
    if not labels:
        raise RuntimeError('수집품 종류 분류 실패')
    return labels,categories


def fetch_catalog(map_id):
    names={}
    labels,categories=classified_labels(catalog_get(map_id,'/v2/map/label/tree?',lang='ko-kr')['tree'],names)
    points={}
    for category in sorted(categories):
        data=catalog_get(map_id,'/v3/map/point/list?label_ids='+str(category))
        for point in data['point_list']:
            label=int(point['label_id'])
            sign=point.get('icon_sign')
            if label not in labels or not isinstance(sign,(int,float)):
                continue
            x,y=float(point['x_pos']),float(point['y_pos'])
            if not math.isfinite(x) or not math.isfinite(y):
                continue
            points[int(point['id'])]={'id':int(point['id']),'label_id':label,'label_name':names[label],'kind':labels[label],
                'area_id':point.get('area_id'),'map':map_id,'x':x,'y':y,'underground':bool(sign)}
    return list(points.values())


def nearest_collectible(points, location, kind, excluded, maximum, marked=(), program_marked=()):
    if not math.isfinite(maximum) or maximum<=0:
        raise ValueError('거리 임계값은 양수여야 합니다.')
    x,y=float(location['lng']),float(location['lat'])
    if not math.isfinite(x) or not math.isfinite(y) or kind not in ('oculus','chest','mora'):
        raise ValueError('잘못된 위치 또는 수집 종류')
    underground=int(location['floor'])>0
    nearby=[]
    for point in points:
        if point['map']!=location['map'] or point['kind']!=kind:
            continue
        distance=math.hypot(point['x']-x,point['y']-y)
        nearby.append((distance,point['id'],point))
    # A surface map image can remain visible while the player is underground.
    # Use the opposite plane only if no pin on the map-derived plane is in range.
    # Collected/reserved pins still count as plane evidence, preventing a second
    # capture from switching planes just because the first pin was marked.
    preferred_near=any(d<=maximum and p['underground']==underground for d,_,p in nearby)
    opposite_near=any(d<=maximum and p['underground']!=underground for d,_,p in nearby)
    fallback=not preferred_near and opposite_near
    selected_plane=not underground if fallback else underground
    candidates=[(d,id,p) for d,id,p in nearby if p['underground']==selected_plane and id not in excluded]
    distance,_,point=min(candidates,key=lambda item:(item[0],item[1])) if candidates else (math.inf,0,None)
    if distance>maximum:
        if kind=='chest':
            close=[(d,id) for d,id,p in nearby if p['underground']==selected_plane
                   and id in marked and d<=max(maximum*.5,5.0)]
            if close:
                id=min(close)[1]
                return None,'이미 마킹되었습니다' if id in program_marked else '이미 마킹되었을수 있습니다'
        if not candidates:
            return None,'같은 종류·지상/지하의 미획득 후보 없음'
        return None,f'가장 가까운 후보 {distance:.2f} > 거리 제한 {maximum:g}'
    return dict(point,distance=distance,map_underground=underground,
                plane_selection='nearby-point-fallback' if fallback else 'map-floor'),None


# Offsets from the median nearest-point displacement on each public chest map.
GAMEDOT_MAPS={2:('teyvat',6.5,3.5),7:('enkanomiya',412.5,-1082),
    9:('underground-mines',567,-1203.6),34:('last-months-ocean',289,-1385.25),
    36:('ancient-sacred-mountain',52.8,21.5),37:('temple-of-space',-56.3,-1760),
    40:('frost-moon',-38.1,7.2)}
GAMEDOT_LISTS={
    '몬드 상자':(2,226,0),'드래곤 스파인 상자':(2,229,0),'리월 상자':(2,228,0),
    '층암거연 지상 상자':(2,3020,0),'침옥 협곡 상자':(2,5404,0),'이나즈마 상자':(2,1956,0),
    '수메르 상자':(2,3193,0),'폰타인 상자':(2,4688,0),'나타 상자':(2,5508,0),
    '노드크라이 상자':(2,5832,0),'스네즈나야 상자':(2,5911,0),
    '연하궁 상자':(7,2800,0),'층암거연 지하 상자':(9,3019,0),'지난날의 바다 상자':(34,5427,0),
    '태고의 신성한 산 상자':(36,5755,0),'공간의 신전 상자':(37,5891,0),'서리달 상자':(40,5900,0),
    '바람 신의 눈':(2,235,5),'바위 신의 눈':(2,236,6),'번개 신의 눈':(2,1955,194),
    '풀 신의 눈':(2,3194,403),'물 신의 눈':(2,4691,508),'불 신의 눈':(2,5511,626),
    '달 신의 눈':(2,5836,694),'얼음 신의 눈':(2,5906,833),
    '지난날의 바다 · 물':(34,4691,508),'태고의 신성한 산 · 불':(36,5511,626),'서리달 · 달':(40,5836,694),
    '몬드 감실':(2,1175,0),'리월 감실':(2,1176,0),'이나즈마 감실':(2,2048,0),
    '수메르 감실':(2,3245,0),'폰타인 감실':(2,4690,0),'지난날의 바다 감실':(34,4690,0),
    '나타 감실':(2,5513,0),'변방 감실':(2,5835,0),'스네즈나야 감실':(2,5910,0),
    '서리달 월령 감실':(40,5904,0)}


@lru_cache(maxsize=1)
def reward_links():
    # Static public catalogue, no user progress. Old or moved pins must not inherit a link.
    data=json.loads((ROOT/'reward-links.json').read_text(encoding='utf8'))
    index={}
    seen=set()
    locations=data.pop('locations',{})
    described=data.pop('described')
    moved=data.pop('moved',{})
    for group in data.pop('bundles'):
        ids=[i for i,_ in group['official']]
        if not ids or len(group['members'])<len(ids) or len(set(ids))!=len(ids):raise ValueError('보상 묶음 오류')
        for server,point,_,grade in group['members']:
            if (server,point) in seen or grade not in (17,44,45,46,269):raise ValueError('보상 중복')
            seen.add((server,point))
        for oid,sig in group['official']:
            key=f"{group['mid']}/{oid}"
            if key in index or key in data:raise ValueError('공식 보상 중복')
            index[key]=dict(fingerprint=sig,bundle=group)
    for key,row in data.items():
        if len(row)==2:
            index[key]={'fingerprint':row[0],'support':True}
            continue
        signature,wiki,server,point,content,grade,status,basis,distance=row
        if (server,point) in seen or grade not in (17,44,45,46,269) or status not in ('연결','검토'):
            raise ValueError('보상 대응표가 잘못됐습니다.')
        seen.add((server,point))
        index[key]=dict(fingerprint=signature,wiki=wiki,server=server,point=point,content=content,
                        grade=grade,status=status,basis=basis,distance=distance)
    for key,(signature,grade) in described.items():
        entry=index.setdefault(key,dict(fingerprint=signature))
        if entry['fingerprint']!=signature or grade not in (17,44,45,46,269) or entry.get('support') or 'bundle' in entry:
            raise ValueError('공식 보상 등급표 오류')
        if entry.get('status')!='연결':entry['described']=grade
    for previous,current in moved.items():
        alias=index['2/'+previous]
        main=index['2/'+str(current)]
        if not alias.get('support') or main.get('status')!='연결' or 'moved_from' in main:
            raise ValueError('이동한 상자 대응 오류')
        alias['alternate']=current
        main['moved_from']=int(previous)
    for key,info in locations.items():index[key]['location']=info
    return index


def reward_signature(values):
    raw=json.dumps(values,ensure_ascii=False,separators=(',',':')).encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def reward_for(p):
    if 'id' not in p:return None
    row=reward_links().get(f"{p['map']}/{p['id']}")
    if row and row['fingerprint']==reward_signature([p['map'],p['id'],p['label_id'],float(p['x']),float(p['y']),p['underground']]):
        return row
    return None


def reward_pairs(spec,points,marked,pins):
    mid,wiki,_=spec
    code=GAMEDOT_MAPS[mid][0]
    incoming={}
    for pin in pins:
        if pin['mapCode']!=code or pin['exception'] is not False or '이벤트' in pin['name']:continue
        categories=pin['content'].get('category') or {}
        for item in pin['points']:
            key=(str(pin['server']),item['id'])
            if key in incoming or type(item.get('state')) is not bool:
                raise ValueError('게임닷 핀 중복 또는 상태 오류')
            grade=categories.get(item.get('category'),{}).get('name','')
            signature=reward_signature([float(item['x']),float(item['y']),grade,
                                        sorted(item.get('tag') or []),item.get('content') or ''])
            incoming[key]=(signature,item['state'])
    pairs=[]
    grouped={}
    local={p['id']:p for p in points if p['map']==mid}
    for p in points:
        if p['kind']!='chest' or p['map']!=mid:continue
        reward=reward_for(p)
        if reward and 'bundle' in reward:
            grouped[p['id']]=(p,reward['bundle'])
            continue
        if not reward or reward.get('status')!='연결' or reward['wiki']!=wiki or reward.get('location',{}).get('no_reward'):continue
        key=(reward['server'],reward['point'])
        if key not in incoming or reward['content']!=incoming[key][0]:continue
        grade=collectible_name(dict(kind='chest',label_id=reward['grade']))
        if reward['basis']=='묶음 내 상대 배치 추정':grade+=' · 추정'
        previous=reward.get('moved_from')
        if previous:
            if previous not in local or not reward_for(local[previous]):continue
            # Never clear two marks silently or propagate a duplicate historical state.
            if previous in marked and p['id'] in marked:continue
        target=local[previous] if previous and previous in marked else p
        info=reward.get('location',{})
        together={}
        if info.get('representative') and info.get('starts'):
            ids=[p['id'],*info['starts']]
            if any(i not in local or not reward_for(local[i]) for i in ids):continue
            if len({i in marked for i in ids})>1:continue
            together['official_ids']=ids
        pairs.append(dict(official=target['id'],pin=key[0],point=key[1],name=grade,
                          basis=reward['basis'],source=target['label_name'],x=target['x'],y=target['y'],
                          distance=reward['distance'] if target is p else '이동 전',
                          alternate=(p['id'] if target is not p else previous),
                          a=target['id'] in marked,b=incoming[key][1],**together))
    for oid,(p,group) in grouped.items():
        ids=[i for i,_ in group['official']]
        if oid!=ids[0] or group['wiki']!=wiki or not all(i in grouped for i in ids):continue
        members=group['members']
        if any(incoming.get((s,i),(None,))[0]!=sig for s,i,sig,_ in members):continue
        a={i in marked for i in ids}
        b={incoming[s,i][1] for s,i,_,_ in members}
        # A partially completed group has no single boolean state. Never expand it.
        if len(a)!=1 or len(b)!=1:continue
        pairs.append(dict(official=oid,pin=members[0][0],point=members[0][1],name=f'상자 {len(members)}개 묶음',
                          source=group['reason'],basis='전체 상태 일치',x=p['x'],y=p['y'],distance='묶음',
                          official_ids=ids,game_ids=[(s,i) for s,i,_,_ in members],a=a.pop(),b=b.pop()))
    return pairs,len(incoming)


def gamedot_pairs(spec,points,marked,pins):
    mid,_,eye=spec
    code,dx,dy=GAMEDOT_MAPS[mid]
    if not eye:return reward_pairs(spec,points,marked,pins)
    candidates={}
    total=0
    for pin in pins:
        if pin['mapCode']!=code or pin['exception'] is not False or '이벤트' in pin['name']:continue
        for item in pin['points']:
            total+=1
            if type(item.get('state')) is not bool:raise ValueError('게임닷 수집 상태를 확인할 수 없습니다.')
            tags=item.get('tag') or []
            label=eye
            key=(str(pin['server']),item['id'])
            if key in candidates:raise ValueError('게임닷 핀 중복')
            candidates[key]=(item['x']+dx,item['y']+dy,label,'지하' in tags,item['state'])
    # Both directions must have an isolated nearest neighbour, including already equal entries.
    cells={}
    for p in points:
        if p['map']==mid and p['kind']==('oculus' if eye else 'chest'):
            cells.setdefault((int(p['x']//24),int(p['y']//24)),[]).append(p)
    near={}
    reverse={}
    for key,(x,y,label,below,state) in candidates.items():
        for i in range(int(x//24)-1,int(x//24)+2):
            for j in range(int(y//24)-1,int(y//24)+2):
                for p in cells.get((i,j),()):
                    distance=math.hypot(p['x']-x,p['y']-y)
                    if distance<=20:
                        near.setdefault(key,[]).append((distance,p['id'],p))
                        reverse.setdefault(p['id'],[]).append((distance,key))
    pairs=[]
    for key,hits in near.items():
        hits.sort(key=lambda h:h[:2])
        d,oid,p=hits[0]
        rev=sorted(reverse[oid])
        x,y,label,below,state=candidates[key]
        if d>9 or rev[0][1]!=key or any(len(seq)>1 and seq[1][0]-d<6 for seq in (hits,rev)):continue
        if p['label_id']!=label or p['underground']!=below:continue
        if not key[0].isdigit() or not isinstance(key[1],str) or not key[1]:continue
        pairs.append(dict(official=oid,pin=key[0],point=key[1],name=collectible_name(p),
                          x=p['x'],y=p['y'],distance=round(d,2),a=oid in marked,b=state))
    return pairs,total


def sync_changes(pairs,mode):
    if mode not in ('merge','official','gamedot'):raise ValueError('동기화 방향 오류')
    changes=[]
    for pair in pairs:
        if pair['a']==pair['b']:continue
        to_game=pair['a'] if mode=='merge' else mode=='official'
        changes.append(dict(pair,to_game=to_game,desired=pair['a'] if to_game else pair['b']))
    return changes


async def gamedot_request(page,path,body=None):
    return await page.evaluate('''async ([path,body])=>{
        if(location.origin!=='https://gamedot.org')throw Error('게임닷 지도로 돌아가세요.');
        const options={credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)};
        if(body)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
        const r=await fetch(path,options);
        if(!r.ok)throw Error('게임닷 HTTP '+r.status);
        return await r.json();
    }''',[path,body])


SYNC_SCOPES={
    '전체 지역 · 상자·신의 눈·감실':tuple(GAMEDOT_LISTS.values()),
    '전체 지역 · 상자':tuple(spec for name,spec in GAMEDOT_LISTS.items() if name.endswith('상자')),
    '전체 지역 · 신의 눈':tuple(spec for spec in GAMEDOT_LISTS.values() if spec[2]),
    '전체 지역 · 감실':tuple(spec for name,spec in GAMEDOT_LISTS.items() if name.endswith('감실')),
    **{name:(spec,) for name,spec in GAMEDOT_LISTS.items()},
}


async def sync_maps(session,spec,mode,selected,stop,notify,on_removed,on_game_removed=None):
    scopes=SYNC_SCOPES[spec] if isinstance(spec,str) else (spec,)
    names={value:name for name,value in GAMEDOT_LISTS.items()}
    if selected is not None:
        # Validate the entire intended batch before its first write.
        requested={row['scope'] for row in selected}
        scopes=tuple(v for v in scopes if names[v] in requested)
        if not scopes or len(scopes)!=len(requested):raise RuntimeError('비교 범위가 바뀌었습니다. 다시 비교하세요.')
    if mode=='starts':
        sites=set(session.enabled())
        if not sites:raise RuntimeError('동기화할 지도를 켜세요.')
        if selected is not None:
            sites&={r['site'] for r in selected}
        if 'official' in sites:await session.open()
        if 'gamedot' in sites and not await session.check_connection('gamedot'):
            raise RuntimeError('원신맵스 로그인이 필요합니다.')
        cache={};changes=[];used=set();skipped=0
        for mid,wiki,eye in scopes:
            if eye:continue
            if stop.is_set():return [],'비교 중단'
            if mid not in cache:
                points={p['id']:p for p in await session.points(mid) if p['kind']=='chest'}
                client=OfficialMap(session.page,mid) if 'official' in sites else None
                marked=await client.read() if client else set()
                cache[mid]=points,client,marked
            points,client,marked=cache[mid]
            scope=names[mid,wiki,eye]
            data=None
            rows=[(int(k.split('/')[1]),r) for k,r in reward_links().items()
                  if k.startswith(f'{mid}/') and r.get('wiki')==wiki and r.get('status')=='연결'
                  and any(r.get('location',{}).get(field) for field in ('starts','game_starts'))]
            if not rows:continue
            notify(scope+' · 시작점과 보상 비교 중')
            for oid,link in rows:
                p=points.get(oid)
                info=link['location']
                if not p or reward_for(p)!=link or info.get('no_reward'):
                    skipped+=1
                    continue
                for site in sorted(sites):
                    game=site=='gamedot'
                    if game:
                        if not info.get('game_starts'):continue
                        if data is None:
                            code=GAMEDOT_MAPS[mid][0]
                            data=await gamedot_request(session.gamedot_page,f'/api/sites/genshin/maps/{code}/pins?type=wiki&id={wiki}&state=true')
                        try:pair=await session.game_pair(dict(p,link_starts=True),data)
                        except RuntimeError:
                            skipped+=1
                            continue
                        flags={(r['pin'],r['point']):r['b'] for r in [pair]+pair['starts']}
                    else:
                        if not info.get('starts') or info.get('representative'):continue
                        if not all((reward_for(points.get(i,{})) or {}).get('support') for i in info['starts']):
                            skipped+=1
                            continue
                        flags={i:i in marked for i in [oid]+info['starts']}
                    if not any(flags.values()) or all(flags.values()):continue
                    # A shared trigger alone cannot identify which individual reward was taken.
                    if not next(iter(flags.values())) and info.get('shared_starts'):
                        skipped+=1
                        continue
                    missing=[ref for ref,v in flags.items() if not v and (mid,site,ref) not in used]
                    if not missing:continue
                    used.update((mid,site,ref) for ref in missing)
                    row=dict(scope=scope,official=oid,pin=link['server'],point=link['point'],site=site,
                             name='시작점 보완' if next(iter(flags.values())) else '보상·시작점 보완',
                             x=p['x'],y=p['y'],distance=f'{len(missing)}개',to_game=game,desired=True,
                             source=MAP_NAMES[site],basis='기존 기록 유지',before=flags)
                    row['game_ids' if game else 'official_ids']=missing
                    changes.append(row)
        if selected is None:
            return changes,f'시작점 ↔ 보상 · 누락 {len(changes)}행 · 공유 시작점 또는 변경된 관계 보류 {skipped}건'
        if any(r not in changes for r in selected) or len({(r['scope'],r['site'],r['official']) for r in selected})!=len(selected):
            raise RuntimeError('비교 후 상태가 바뀌었습니다. 다시 비교하세요.')
        done=0
        for row in selected:
            mid=GAMEDOT_LISTS[row['scope']][0]
            site=row['site']
            for ref in row['game_ids' if row['to_game'] else 'official_ids']:
                if stop.is_set():return [],f'중단 · {done}개 등록 확인'
                if site not in session.enabled():raise RuntimeError('선택한 지도가 꺼져 있습니다.')
                if site=='official':
                    await cache[mid][1].set_mark(ref,True)
                else:
                    await session.set_game(dict(target=dict(map=mid),game_pin=dict(pin=ref[0],point=ref[1])),True)
                done+=1
                notify(f'시작점 ↔ 보상 · {done}개 등록 확인')
                await asyncio.sleep(.35)
        return [],f'적용 완료 · {done}개 등록 확인'
    mid,wiki,_=scopes[0]
    code=GAMEDOT_MAPS[mid][0]
    if mode not in ('merge','official','gamedot'):raise ValueError('동기화 방향 오류')
    await session.open()
    page=getattr(session,'gamedot_page',None)
    if not page or page.is_closed() or page.context!=session.browser:
        page=session.gamedot_page=await session.browser.new_page()
        await page.goto('https://gamedot.org/genshin/map/'+code+'/wiki/'+str(wiki),wait_until='domcontentloaded')
    async def check_login():
        if (await gamedot_request(page,'/api/auth/me')).get('authenticated') is not True:
            raise RuntimeError('게임닷 로그인이 필요합니다.')
    await check_login()
    snapshots={}
    changes=[]
    total=matched=0
    used_official=set()
    used_game=set()
    for number,current in enumerate(scopes,1):
        if stop.is_set():return [],'비교 중단 · 저장한 변경이 없습니다.'
        mid,wiki,_=current
        label=names[current]
        notify(f'{"적용 전 확인" if selected is not None else "비교 중"} {number}/{len(scopes)} · {label}')
        try:
            if mid not in snapshots:
                client=OfficialMap(session.page,mid)
                snapshots[mid]=(client,await client.read(),await session.points(mid))
            client,marked,points=snapshots[mid]
            code=GAMEDOT_MAPS[mid][0]
            api='/api/sites/genshin/maps/'+code
            data=await gamedot_request(page,api+'/pins?type=wiki&id='+str(wiki)+'&state=true')
            if str(data['source']['refId'])!=str(wiki):raise ValueError('게임닷 목록이 변경됐습니다.')
            pairs,count=gamedot_pairs(current,points,marked,data['pins'])
        except Exception as exc:
            raise RuntimeError(f'{label} 비교 실패 · 저장 전 중단 · {exc}') from exc
        total+=count
        for pair in pairs:
            official={(mid,i) for i in pair.get('official_ids',[pair['official']])}
            game={(mid,*key) for key in pair.get('game_ids',[(pair['pin'],pair['point'])])}
            if used_official & official or used_game & game:
                raise RuntimeError(f'{label}에 중복 대응이 있어 중단했습니다. 다시 비교하세요.')
            used_official.update(official)
            used_game.update(game)
            matched+=len(game)
        changes.extend(dict(row,scope=label) for row in sync_changes(pairs,mode))
    if stop.is_set():return [],'비교 중단 · 저장한 변경이 없습니다.'
    if selected is None:
        return changes,f'{len(scopes)}개 목록 비교 완료 · 대응 {matched:,}핀 · 제외 {total-matched:,}핀 · 변경 {len(changes):,}행'
    def identity(row):return (row['scope'],row['official'])
    fresh={identity(row):row for row in changes}
    if len(set(map(identity,selected)))!=len(selected) or any(fresh.get(identity(row))!=row for row in selected):
        raise RuntimeError('비교 후 상태가 바뀌었습니다. 다시 비교하세요.')
    async def state(row):
        await check_login()
        data=await gamedot_request(page,api+'/pins/multiple?ids='+row['pin']+'&state=true')
        values=[p['state'] for pin in data['pins'] if str(pin['server'])==row['pin'] and pin['mapCode']==code
                for p in pin['points'] if p['id']==row['point']]
        if len(values)!=1 or type(values[0]) is not bool:raise RuntimeError('게임닷 상태 확인 실패')
        return values[0]
    done=0
    total_writes=sum(len(r.get('game_ids' if r['to_game'] else 'official_ids',[None])) for r in selected)
    for row in selected:
        mid=GAMEDOT_LISTS[row['scope']][0]
        client=snapshots[mid][0]
        code=GAMEDOT_MAPS[mid][0]
        api='/api/sites/genshin/maps/'+code
        official_ids=row.get('official_ids',[row['official']])
        game_ids=row.get('game_ids',[(row['pin'],row['point'])])
        targets=game_ids if row['to_game'] else official_ids
        for pos,target in enumerate(targets):
            if stop.is_set():break
            try:
                # The rest of this group must still match the preview, including completed writes.
                for j,(server,pid) in enumerate(game_ids):
                    expected=row['desired'] if row['to_game'] and j<pos else row['b']
                    if await state(dict(pin=server,point=pid))!=expected:raise RuntimeError('게임닷 상태 변경 감지')
                saved=await client.read()
                if row.get('alternate') in saved:raise RuntimeError('이동 전후 상자 상태 변경 감지')
                for j,oid in enumerate(official_ids):
                    expected=row['desired'] if not row['to_game'] and j<pos else row['a']
                    if (oid in saved)!=expected:raise RuntimeError('공식 지도 상태 변경 감지')
                if stop.is_set():break
                if row['to_game']:
                    server,pid=target
                    await gamedot_request(page,api+'/collect',dict(pin=server,point=pid,state=row['desired']))
                    if await state(dict(pin=server,point=pid))!=row['desired']:raise RuntimeError('게임닷 저장 확인 실패')
                    if not row['desired'] and on_game_removed:on_game_removed(mid,server,pid)
                else:
                    await client.set_mark(target,row['desired'])
                    if not row['desired']:on_removed(mid,target)
                done+=1
                notify(f'{done}/{total_writes}개 저장 확인 · {row["scope"]}')
            except Exception as exc:
                raise RuntimeError(f'{done}/{total_writes}개 확인 후 중단 · 일부 완료 묶음은 두 지도에서 직접 확인하세요 · {exc}') from exc
            if done<total_writes:await asyncio.sleep(.35)
        if stop.is_set():break
    return [],('중단 · ' if done<total_writes else '적용 완료 · ')+f'{done}/{total_writes}개 저장 확인'




MAP_NAMES={'official':'티바트 공식맵','gamedot':'원신맵스'}


def enabled_maps(settings):
    return [site for site in MAP_NAMES if settings.get(site+'_enabled',site=='official')]


def chrome_profile_busy():
    # Chrome opens this file for deletion on exit. Only a sharing violation
    # means another process holds it. A leftover file alone is harmless.
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    create=kernel.CreateFileW
    create.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                    wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    create.restype=wintypes.HANDLE
    handle=create(str(ROOT/'official-browser-profile'/'lockfile'),0x80000000,3,None,3,0,None)
    if handle==ctypes.c_void_p(-1).value:
        return ctypes.get_last_error()==32
    kernel.CloseHandle(wintypes.HANDLE(handle))
    return False


class RegistrationSession:
    """One browser on the existing sequential worker; targets live in capture JSON."""
    def __init__(self):
        self.runtime=None
        self.browser=None
        self.page=None
        self.catalogs={}
        self.reward_cache={}
        self.visible=False
        self.gamedot_page=None
        self.enabled=lambda: ['official']

    async def open(self, visible=False, site='official'):
        if (self.browser or self.page) and (not visible or self.visible):
            try:
                page=self.page if site=='official' else self.gamedot_page
                if page and not page.is_closed():
                    await page.evaluate('1')
                    if visible:await page.bring_to_front()
                    return
                page=await self.browser.new_page()
            except PlaywrightError:
                await self.close()
        if not self.browser or (visible and not self.visible):
            await self.close()
            self.runtime=await async_playwright().start()
            self.browser=await self.runtime.chromium.launch_persistent_context(
                str(ROOT/'official-browser-profile'),channel='chrome',headless=not visible,
                viewport={'width':1280,'height':900})
            self.visible=visible
            page=self.browser.pages[0] if self.browser.pages else await self.browser.new_page()
        if site=='gamedot':
            await page.goto('https://gamedot.org/genshin/map/teyvat',wait_until='domcontentloaded',timeout=60000)
            self.gamedot_page=page
        else:
            shown=''
            if visible:
                tree=await asyncio.to_thread(catalog_get,2,'/v2/map/label/tree?')
                labels,_=classified_labels(tree['tree'])
                shown=','.join(str(label) for label in sorted(labels))
            await page.goto(MAP+f'#/map/2?shown_types={shown}&zoom=-3.00',wait_until='domcontentloaded',timeout=60000)
            self.page=page

    async def login_in_chrome(self,sites,stop,notify):
        # Chrome owns the app profile exclusively throughout interactive sign-in.
        paths=[Path(os.environ[key])/'Google/Chrome/Application/chrome.exe'
               for key in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA') if os.environ.get(key)]
        chrome=next((path for path in paths if path.is_file()),None)
        if chrome is None:raise RuntimeError('로그인에 필요한 Google Chrome을 찾지 못했습니다.')
        urls={'official':MAP+'#/map/2','gamedot':'https://gamedot.org/genshin/map/teyvat'}
        targets=[urls[site] for site in sites]
        if not targets or stop.is_set():return
        await self.close()
        process=subprocess.Popen([str(chrome),'--user-data-dir='+str(ROOT/'official-browser-profile'),
                                  '--disable-background-mode','--no-first-run','--new-window',*targets])
        notify('일반 Chrome에서 로그인한 다음 열려 있는 앱 전용 Chrome 창을 모두 닫으세요. 닫으면 연결을 확인합니다.')
        # An elevated launcher may exit immediately after handing off to Chrome.
        # Allow the real browser to acquire the profile before re-opening it.
        handed_off=False
        while process.poll() is None:
            if stop.is_set():return
            await asyncio.sleep(.5)
        for _ in range(10):
            if stop.is_set():return
            if chrome_profile_busy():
                handed_off=True
                break
            await asyncio.sleep(.2)
        while handed_off and chrome_profile_busy():
            if stop.is_set():return
            await asyncio.sleep(.5)
        if process.returncode and not handed_off:
            raise RuntimeError('Chrome 로그인 창이 정상적으로 종료되지 않았습니다. 창을 닫고 다시 시도하세요.')

    async def check_connection(self,site,visible=False):
        await self.open(visible=visible,site=site)
        if site=='official':
            await OfficialMap(self.page,2).read()
            return True
        return (await gamedot_request(self.gamedot_page,'/api/auth/me')).get('authenticated') is True

    async def game_remaining(self,mid,points):
        if not await self.check_connection('gamedot'):
            raise RuntimeError('원신맵스 로그인이 필요합니다.')
        ids=set()
        code=GAMEDOT_MAPS[mid][0]
        for spec in GAMEDOT_LISTS.values():
            if spec[0]!=mid:continue
            data=await gamedot_request(self.gamedot_page,f'/api/sites/genshin/maps/{code}/pins?type=wiki&id={spec[1]}&state=true')
            if str(data['source']['refId'])!=str(spec[1]):raise RuntimeError('원신맵스 목록이 바뀌었습니다.')
            for pair in gamedot_pairs(spec,points,set(),data['pins'])[0]:
                if not pair['b']:ids.update(pair.get('official_ids',[pair['official']]))
        return [p for p in points if p['id'] in ids]

    def reward_candidates(self,points,location,maximum,basis,recognize_starts=False):
        # Index the verified public snapshot once per catalogue refresh. Keep the
        # original coordinates on target so its fingerprint survives retries.
        mid=location['map']
        cache=self.reward_cache.get(mid)
        if not cache or cache[0] is not points:
            cells={}
            anchors=[]
            for p in points:
                if p['kind']!='chest' or p['map']!=mid:continue
                link=reward_for(p) or {}
                info=link.get('location',{})
                off=(p['x'],p['y'])
                for anchor in info.get('start_pins',[]):
                    anchors.append((p,link,anchor))
                positions=link.get('bundle',{}).get('positions')
                if not positions:positions=[info.get('xy',off)]
                for idx,game in enumerate(positions):
                    entry=(p,link,off,game,idx)
                    for cell in {(int(x//32),int(y//32)) for x,y in (off,game)}:
                        cells.setdefault(cell,[]).append(entry)
            self.reward_cache[mid]=(points,cells,anchors)
        cells=self.reward_cache[mid][1]
        x,y=float(location['lng']),float(location['lat'])
        if not math.isfinite(maximum) or maximum<=0 or not math.isfinite(x+y):
            raise ValueError('잘못된 탐색 범위')
        under=location['floor']>0
        seen=set();hits=[];blocked=[]
        radius=maximum+10
        starts=[]
        if recognize_starts:
            for p,link,anchor in self.reward_cache[mid][2]:
                sx,sy,oid,pid,below=anchor
                d=math.hypot(x-sx,y-sy)
                if d<=maximum:
                    starts.append((below!=under,d,oid,pid,dict(p,distance=d,reward_xy=[sx,sy],
                                   start_pin=[oid,pid],map_underground=under),link))
        for (cx,cy),entries in cells.items():
            if abs(cx*32+16-x)>radius+16 or abs(cy*32+16-y)>radius+16:continue
            for p,link,off,game,idx in entries:
                key=(p['id'],idx)
                if key in seen:continue
                seen.add(key)
                info=link.get('location',{})
                label=p['label_id']
                bundle=link.get('bundle',{})
                multi='positions' in bundle
                a=math.dist(off,(x,y));b=math.dist(game,(x,y))
                gap=math.dist(off,game)
                plane=p['underground']!=under
                if not link and f"{mid}/{p['id']}" in reward_links():
                    if a<=maximum:blocked.append((plane,a,'지도 핀 정보 변경 · 개별 확인 필요'))
                    continue
                if info.get('no_reward'):
                    if a<=maximum:blocked.append((plane,a,'별도 상자 보상이 확인되지 않는 임무·기믹입니다.'))
                    continue
                if info.get('start_only') and recognize_starts:
                    if min(a,b)<=maximum:
                        starts.append((plane,min(a,b),p['id'],link['point'],
                            dict(p,distance=min(a,b),reward_xy=list(off if a<=b else game),
                                 start_pin=[p['id'],link['point']],map_underground=under),link))
                    continue
                if info.get('start_only') and min(a,b)<=maximum:
                    blocked.append((plane,min(a,b),'도착지 미확인 · 설정에서 시작점도 인식을 켜면 시작점 등록이 가능합니다.'))
                    continue
                if link.get('support') or info.get('start_only') or (
                        label in (18,148,205,64,597,226,600) and 'xy' not in info and not multi):
                    if a<=maximum:blocked.append((plane,a,'시작점 인근 · 보상 상자 위치에서 등록하세요.'))
                    continue
                if bundle and not multi:
                    if a<=maximum:blocked.append((plane,a,'묶음 내 개별 보상 위치 확인 필요'))
                    continue
                arrival=multi or info.get('arrival') or (label in (18,148,205,64,597,226,600) and not info.get('siblings'))
                if arrival or basis=='gamedot':
                    center=game;score=b
                    if arrival and a<min(b,maximum) and (gap>maximum or info.get('start_pins') and info.get('arrival_estimate')):
                        blocked.append((plane,a,'시작점 인근 · 보상 상자 위치에서 등록하세요.'))
                elif basis=='official' or gap>20:
                    center=off;score=a
                    if basis=='both' and gap>20 and b<a:
                        center=game;score=b
                elif info.get('siblings'):
                    # Group markers often share one challenge icon. Prefer the individual chest.
                    center=game
                    score=.8*b+.2*min(a,b)
                else:
                    center=((off[0]+game[0])/2,(off[1]+game[1])/2)
                    score=.6*math.dist(center,(x,y))+.4*min(a,b)+max(0,gap-10)*.2
                if score>maximum or math.dist(center,(x,y))>maximum:continue
                target=dict(p,distance=score,reward_xy=list(center),map_underground=under,
                            plane_selection='nearby-point-fallback' if plane else 'map-floor')
                if multi:target['member']=idx
                hits.append((plane,score,key,target,link))
        hits.sort(key=lambda r:r[:3])
        if starts:
            starts.sort(key=lambda r:r[:2])
            level,d,oid,pid,start,link=starts[0]
            if (not hits or (level,d)<hits[0][:2]) and (not blocked or (level,d)<=min(blocked)[:2]):
                if any(v[0]==level and v[1]-d<1 and v[2:4]!=(oid,pid) for v in starts[1:]):
                    raise RuntimeError('시작점이 여러 개입니다. 더 가까이 이동하세요.')
                return [(start,link)]
        if blocked and (not hits or min(blocked)[:2]<=hits[0][:2]):
            raise RuntimeError(min(blocked)[2])
        if not hits:raise RuntimeError('반경 안에 확인된 보상 위치가 없습니다.')
        plane,best,_,first,link=hits[0]
        siblings=link.get('location',{}).get('siblings',[first['id']])
        choices=[]
        for level,score,_,p,row in hits:
            if level!=plane:break
            if p['id'] not in siblings:
                if score-best<1.5:raise RuntimeError('가까운 상자가 여러 개입니다. 상자에 더 가까이 이동하세요.')
                break
            if len(siblings)>1 and not set(siblings)==set(row.get('location',{}).get('siblings',[])):break
            choices.append((p,row))
        return choices

    async def game_pair(self,target,data=None):
        if data is None and not await self.check_connection('gamedot'):
            raise RuntimeError('원신맵스 로그인이 필요합니다.')
        mid=target['map']
        if target['kind']=='oculus':
            spec=next((v for v in GAMEDOT_LISTS.values() if v[0]==mid and v[2]==target['label_id']),None)
        else:
            link=reward_for(target) or {}
            if 'member' in target:
                spec=(mid,link['bundle']['wiki'],0)
            else:
                spec=(mid,link['wiki'],0) if link.get('status')=='연결' else None
        if not spec:raise RuntimeError('원신맵스 단독 대응이 없는 핀입니다. 묶음은 지도 동기화에서 확인하세요.')
        code=GAMEDOT_MAPS[mid][0]
        if data is None:data=await gamedot_request(self.gamedot_page,f'/api/sites/genshin/maps/{code}/pins?type=wiki&id={spec[1]}&state=true')
        if str(data['source']['refId'])!=str(spec[1]):raise RuntimeError('원신맵스 목록이 바뀌었습니다.')
        if 'member' in target:
            group=link['bundle']
            states={}
            for pin in data['pins']:
                if pin['mapCode']!=code or pin['exception'] is not False or '이벤트' in pin['name']:continue
                cats=pin['content'].get('category') or {}
                for item in pin['points']:
                    grade=cats.get(item.get('category'),{}).get('name','')
                    sig=reward_signature([float(item['x']),float(item['y']),grade,
                                          sorted(item.get('tag') or []),item.get('content') or ''])
                    key=(str(pin['server']),item['id'],sig)
                    if key in states:raise RuntimeError('중복된 보상 핀입니다.')
                    states[key]=item.get('state')
            flags=[states.get(tuple(row[:3])) for row in group['members']]
            if any(type(v)!=bool for v in flags):raise RuntimeError('묶음 보상 정보 변경 · 등록 보류')
            idx=target['member']
            server,pid=group['members'][idx][:2]
            return dict(pin=server,point=pid,b=flags[idx],last=all(flags[:idx]+flags[idx+1:]))
        points=await self.points(mid)
        if target['kind']=='chest':
            # The chest link is keyed by immutable IDs. Only these rows can enter its fingerprint checks.
            ids={target['id'],link.get('moved_from'),*link.get('location',{}).get('starts',[])}
            points=[p for p in points if p['id'] in ids]
        pairs,_=gamedot_pairs(spec,points,set(),data['pins'])
        matches=[r for r in pairs if r['official']==target['id'] and 'game_ids' not in r]
        if len(matches)!=1:raise RuntimeError('원신맵스에서 같은 보상 핀을 확인하지 못했습니다.')
        pair=matches[0]
        if target['kind']=='chest' and target.get('link_starts'):
            expected=link.get('location',{}).get('game_starts',[])
            if expected:
                found={}
                for pin in data['pins']:
                    if pin['mapCode']!=code or pin['exception'] is not True:continue
                    for item in pin['points']:
                        sig=reward_signature([float(item['x']),float(item['y']),sorted(item.get('tag') or []),
                                              item.get('content') or '',pin['name']])
                        key=(str(pin['server']),item['id'],sig)
                        if key in found:raise RuntimeError('중복된 시작점입니다.')
                        found[key]=item.get('state')
                pair['starts']=[]
                for server,pid,sig in expected:
                    flag=found.get((server,pid,sig))
                    if type(flag)!=bool:raise RuntimeError('원신맵스 시작점 정보 변경 · 등록 보류')
                    pair['starts'].append(dict(pin=server,point=pid,b=flag))
        return pair

    async def set_game(self,state,desired):
        ref=state['game_pin']
        await self.open(site='gamedot')
        page=self.gamedot_page
        api='/api/sites/genshin/maps/'+GAMEDOT_MAPS[state['target']['map']][0]
        async def read():
            if (await gamedot_request(page,'/api/auth/me')).get('authenticated') is not True:
                raise RuntimeError('원신맵스 로그인이 필요합니다.')
            data=await gamedot_request(page,api+'/pins/multiple?ids='+ref['pin']+'&state=true')
            values=[p['state'] for group in data['pins'] if str(group['server'])==ref['pin']
                    and group['mapCode']==GAMEDOT_MAPS[state['target']['map']][0]
                    for p in group['points'] if p['id']==ref['point']]
            if len(values)!=1 or type(values[0]) is not bool:raise RuntimeError('원신맵스 저장 상태 확인 실패')
            return values[0]
        if await read()==desired:return False
        if 'gamedot' not in self.enabled():raise RuntimeError('원신맵스가 꺼져 있습니다.')
        await gamedot_request(page,api+'/collect',dict(pin=ref['pin'],point=ref['point'],state=desired))
        if await read()!=desired:raise RuntimeError('원신맵스 저장 확인 실패 · 같은 핀으로 재시도하세요.')
        return True

    async def close(self):
        self.gamedot_page=None
        browser,runtime=self.browser,self.runtime
        self.runtime=self.browser=self.page=None
        self.visible=False
        try:
            if browser:
                try: await browser.close()
                except PlaywrightError: pass
        finally:
            if runtime:
                try: await runtime.stop()
                except PlaywrightError: pass

    async def ensure_login(self, stop, timeout=600):
        """Read-only sign-in check; never treats a visible map as authentication."""
        await self.open(visible=True)
        deadline=asyncio.get_running_loop().time()+timeout
        while not stop.is_set():
            if self.page is None or self.page.is_closed():
                raise RuntimeError('지도 창이 닫혔습니다. 지도 열기를 눌러 로그인을 완료하세요.')
            try:
                await OfficialMap(self.page,2).read()
                return
            except (RuntimeError,PlaywrightError):
                if asyncio.get_running_loop().time()>=deadline:
                    raise RuntimeError('로그인을 확인하지 못했습니다. 지도 열기를 눌러 다시 시도하세요.')
                await asyncio.sleep(1)
        raise asyncio.CancelledError()

    async def points(self, map_id):
        cached=self.catalogs.get(map_id)
        if not cached or time.monotonic()-cached[0]>600:
            self.catalogs[map_id]=(time.monotonic(),await asyncio.to_thread(fetch_catalog,map_id))
        return self.catalogs[map_id][1]

    async def register_reward(self,file,record,write_record,reserved,registered,client):
        state=record['registration']
        sites=state['destinations']
        mid=record['location']['map']
        points=await self.points(mid)
        by_id={p['id']:p for p in points}
        marked=await client.read() if client else set()
        maximum=float(state['max_distance'])
        def save():
            write_record(file,{'registration':state})
        resume='operations' in state
        if not resume:
            choices=self.reward_candidates(points,record['location'],maximum,state['search_basis'],state.get('recognize_starts',False))
            held=reserved(file,mid)
            prior=registered(file,mid) if registered and held else set()
            for target,link in choices:
                oid=target['id']
                if oid in held-prior:raise RuntimeError('같은 보상 등록 대기 중')
                info=link.get('location',{})
                focus=target.get('start_pin')
                target['link_starts']=bool(focus) or state.get('link_starts',True)
                multi='member' in target
                if multi and 'gamedot' not in sites:
                    raise RuntimeError('공통 핀의 개별 수집 확인에는 원신맵스가 필요합니다.')
                pair=None
                if 'gamedot' in sites and (not focus or focus[1]) and (link.get('status')=='연결' or multi):
                    pair=await self.game_pair(target)
                elif 'gamedot' in sites and not client:
                    raise RuntimeError('원신맵스 대응 미확인 · 등록 보류')
                ops=[]
                if focus:
                    state['notice']='시작점 등록 · 별도 보상 핀은 변경하지 않습니다.'
                    if info.get('uncertain_reward'):state['notice']='시작점 등록 · 독립 상자 보상 미확인'
                    if not focus[0] and not pair:raise RuntimeError('이 시작점은 원신맵스에만 있습니다.')
                elif not target['link_starts'] and (info.get('starts') or info.get('game_starts')):
                    state['notice']='시작점은 별도 등록이 필요합니다.'
                if client and (not multi or pair['last']):
                    ids=info.get('starts',[]) if target['link_starts'] else []
                    main=not info.get('representative') or target['link_starts']
                    if focus:
                        main=focus[0]==oid
                        ids=[focus[0]] if focus[0] and not main else []
                    if main and oid not in marked:ops.append(dict(site='official',id=oid))
                    for i in ids:
                        if i not in by_id or not (reward_for(by_id[i]) or {}).get('support'):
                            raise RuntimeError('공식맵 시작점 정보 변경 · 등록 보류')
                        if i not in marked:ops.append(dict(site='official',id=i,start=True))
                if pair:
                    for n,r in enumerate([pair]+pair.get('starts',[])):
                        if n and not target['link_starts']:continue
                        if focus and r['point']!=focus[1]:continue
                        if not r['b']:ops.append(dict(site='gamedot',pin=r['pin'],point=r['point'],start=bool(n)))
                if not ops:
                    if info.get('representative') and not target['link_starts'] and not pair:
                        raise RuntimeError('공식맵에는 시작점만 있습니다. 시작점 함께 마킹을 켜세요.')
                    continue
                # The shared completion flag must follow verification of the last chest.
                if multi:ops.sort(key=lambda o:o['site']=='official')
                if pair:
                    primary=next(r for r in [pair]+pair.get('starts',[]) if not focus or r['point']==focus[1])
                    state['game_pin']=dict(pin=primary['pin'],point=primary['point'])
                    state['game_preexisting']=primary['b']
                elif 'gamedot' in sites and not focus:
                    state['notice']='원신맵스 대응 미확인 · 공식맵만 저장'
                if multi and not pair['last'] and client:
                    state['notice']='공식맵 공통 핀은 마지막 상자에서 등록'
                if info.get('arrival_estimate') and not focus:state['notice']='사진·설명으로 추정한 도착지'
                if link.get('basis')=='묶음 내 상대 배치 추정':
                    state['estimate']=True
                state.update(target=target,operations=ops,confirmed_maps=[],status='sending',reason='보상 저장 확인 중')
                save()
                break
            else:
                raise RuntimeError('이미 마킹되었습니다' if choices[0][0]['id'] in prior else '이미 마킹되었을수 있습니다')
        target=state['target']
        if target['map']!=mid or target['kind']!='chest' or not 0<=target['distance']<=maximum:
            raise RuntimeError('고정된 대상이 현재 등록 조건과 다릅니다.')
        current=by_id.get(target['id'])
        if not current or any(current[k]!=target[k] for k in ('x','y','label_id','underground')):
            raise RuntimeError('고정된 보상 핀 정보가 변경되었습니다.')
        if resume and any(o['site']=='gamedot' and not o.get('done') for o in state['operations']):
            pair=await self.game_pair(target)
            valid={(v['pin'],v['point']) for v in [pair]+pair.get('starts',[])}
            if any(o['site']=='gamedot' and (o['pin'],o['point']) not in valid for o in state['operations']):
                raise RuntimeError('보상 대응이 변경되어 재시도를 중단했습니다.')
        for op in state['operations']:
            if op.get('done'):continue
            site=op['site']
            if site not in self.enabled():raise RuntimeError(MAP_NAMES[site]+'가 꺼져 있습니다.')
            if site=='official' and 'member' in target:
                if 'gamedot' not in self.enabled():raise RuntimeError('공통 핀 처리 전 원신맵스 확인이 필요합니다.')
                group=await self.game_pair(target)
                if not group['last'] or not group['b']:raise RuntimeError('개별 상자 수집 상태 확인 필요')
            retry=op.get('attempted',False)
            op['attempted']=True
            save()
            if site=='official':
                if op.get('start') and not (reward_for(by_id.get(op['id'],{})) or {}).get('support'):
                    raise RuntimeError('고정된 시작점이 변경되었습니다.')
                outcome=await client.set_mark(op['id'],True) if op['id'] not in marked else {'changed':False}
                changed=outcome.get('changed') if isinstance(outcome,dict) else None
            else:
                changed=await self.set_game(dict(target=target,game_pin=op),True)
            if changed is False and not retry:op['preexisting']=True
            op['done']=True
            if all(o.get('done') for o in state['operations'] if o['site']==site):
                state['confirmed_maps'].append(site)
            save()
        state.update(status='marked',reason=' · '.join(MAP_NAMES[s] for s in state['confirmed_maps'])+' 저장 확인',
                     marked_at=datetime.now(timezone.utc).isoformat())
        save()
        return state

    async def register(self, file, read_record, write_record, reserved, registered=None):
        record=read_record(file)
        state=record.get('registration',{})
        if record.get('queue_state') in ('held','deleted'):
            return {'status':'ignored','reason':'큐에서 보관 또는 삭제한 항목'}
        if state.get('action')=='unmark':
            return await self.unregister(file,read_record,write_record)
        if state.get('status')=='marked':
            return state
        if not record.get('register_requested'):
            return {'status':'ignored','reason':'이전 시험 캡처는 자동 등록하지 않음'}
        try:
            location=record['location']
            kind=record['kind']
            maximum=float(state['max_distance'])
            sites=state.setdefault('destinations',['official'])
            if not sites or not (set(sites)-set(state.get('confirmed_maps',[])))<=set(self.enabled()):
                raise RuntimeError('캡처할 때 선택한 지도가 꺼져 있습니다. 설정을 확인하세요.')
            client=None
            if 'official' in sites and 'official' not in state.get('confirmed_maps',[]):
                await self.open()
                client=OfficialMap(self.page,int(location['map']))
            target=state.get('target')
            if kind=='chest' and 'search_basis' in state and (target is None or 'operations' in state):
                return await self.register_reward(file,record,write_record,reserved,registered,client)
            if target is None:
                marked=await client.read() if client else set()
                points=await self.points(int(location['map']))
                excluded=marked|reserved(file,int(location['map']))
                target,reason=nearest_collectible(points,location,kind,excluded,maximum,marked=marked)
                if target is None:
                    if reason=='이미 마킹되었을수 있습니다' and registered is not None:
                        _,reason=nearest_collectible(points,location,kind,excluded,maximum,
                            marked=marked,program_marked=registered(file,int(location['map'])))
                    state.update(status='unregistered',reason=reason)
                    write_record(file,{'registration':state})
                    return state
                state.update(target=target,status='sending',reason='저장 확인 중')
                # Persist the immutable target before the first possible POST.
                write_record(file,{'registration':state})
            else:
                # Resumption may confirm a previous ambiguous request, but never
                # replace its target with another nearby collectible.
                if target['map']!=location['map'] or target['kind']!=kind:
                    raise ValueError('저장된 대상과 캡처 종류/지도가 다릅니다.')
                if target['distance']>maximum:
                    if 'gamedot' in sites or not client or target['id'] not in await client.read():
                        raise ValueError(f'고정된 대상 거리 {target["distance"]:.2f} > 거리 제한 {maximum:g}')
            done=state.setdefault('confirmed_maps',[])
            for site in sites:
                if site in done:continue
                if site not in self.enabled():raise RuntimeError(MAP_NAMES[site]+'가 꺼져 있습니다.')
                if site=='official':
                    state['outcome']=await client.set_mark(target['id'],True)
                else:
                    pair=await self.game_pair(target)
                    ref=dict(pin=pair['pin'],point=pair['point'])
                    if state.get('game_pin',ref)!=ref:raise RuntimeError('원신맵스 대상이 바뀌어 저장하지 않았습니다.')
                    if 'game_pin' not in state:
                        if pair['b'] and 'official' not in done:
                            state.pop('target',None)
                            raise RuntimeError('이미 마킹되었을수 있습니다')
                        state.update(game_pin=ref,game_preexisting=pair['b'])
                        write_record(file,{'registration':state})
                    if state.get('game_preexisting') and pair['b']:continue
                    if not pair['b']:
                        if state.get('game_preexisting'):
                            state['game_preexisting']=False
                            write_record(file,{'registration':state})
                        await self.set_game(state,True)
                done.append(site)
                write_record(file,{'registration':state})
            state.update(status='marked',reason=' · '.join(MAP_NAMES[s] for s in done)+' 저장 확인',
                         marked_at=datetime.now(timezone.utc).isoformat())
        except Exception as exc:
            saved=' · '.join(MAP_NAMES[s] for s in state.get('confirmed_maps',[]))
            state.update(status='unregistered',reason=(saved+' 저장됨 · ' if saved else '')+str(exc))
        write_record(file,{'registration':state})
        return state

    async def unregister(self,file,read_record,write_record,shared=None):
        record=read_record(file)
        state=record.get('registration',{})
        if record.get('queue_state') in ('held','deleted'):return state
        if state.get('status')=='unmarked':
            write_record(file,{'register_requested':False,'queue_state':'held'})
            return state
        state['action']='unmark'
        try:
            target=state['target']
            if record.get('kind')!=target['kind'] or int(target['map'])<=0 or int(target['id'])<=0:
                raise ValueError('등록 해제 대상 기록이 올바르지 않습니다.')
            remaining=state.setdefault('confirmed_maps',['official'])
            if 'operations' in state:
                for op in state['operations']:
                    if op.get('done') and not op.get('undone') and op['site'] not in remaining and state.get('status')!='marked':
                        remaining.append(op['site'])
            selected=state.setdefault('undo_maps',[site for site in remaining if site in self.enabled()])
            if not set(selected)<=set(self.enabled()):
                raise RuntimeError('등록 해제를 요청한 지도가 꺼져 있습니다.')
            if not selected and remaining and state.get('status')!='sending':
                raise RuntimeError('이 기록을 등록한 지도가 꺼져 있습니다.')
            # A resumed undo never expands to a newly enabled destination.
            state.update(action='unmark',status='sending',reason='등록 해제 확인 중')
            write_record(file,{'registration':state})
            for site in list(selected):
                if 'operations' in state:
                    for op in reversed(state['operations']):
                        if op['site']!=site or not op.get('done') or op.get('undone'):continue
                        if site not in self.enabled():raise RuntimeError('등록 해제할 지도가 꺼져 있습니다.')
                        if op.get('preexisting') or (op.get('start') and not target.get('start_pin') and shared and shared(file,target,op)):
                            op['undone']=True
                            continue
                        if site=='official':
                            await self.open()
                            await OfficialMap(self.page,int(target['map'])).set_mark(op['id'],False)
                        else:
                            await self.set_game(dict(target=target,game_pin=op),False)
                        op['undone']=True
                        write_record(file,{'registration':state})
                elif site=='official':
                    await self.open()
                    if site not in self.enabled():raise RuntimeError('공식맵이 꺼져 있습니다.')
                    state['outcome']=await OfficialMap(self.page,int(target['map'])).set_mark(int(target['id']),False)
                elif not state.get('game_preexisting'):
                    await self.set_game(state,False)
                remaining.remove(site)
                selected.remove(site)
                write_record(file,{'registration':state})
            state.pop('undo_maps',None)
            if remaining:
                state.pop('action',None)
                state.update(status='marked',reason='선택한 지도에서 등록 해제')
                write_record(file,{'registration':state})
                return dict(state,status='unmarked')
            state.update(status='unmarked',reason='등록 해제 확인')
            write_record(file,{'registration':state,'register_requested':False,'queue_state':'held'})
        except Exception as exc:
            state.update(status='unregistered',reason='등록 해제 실패: '+str(exc))
            write_record(file,{'registration':state})
        return state


def save(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def point_ids(reply):
    if reply.get("retcode") != 0:
        raise RuntimeError(f"Official API retcode={reply.get('retcode')}: {reply.get('message', '')}")
    rows = reply.get("data", {}).get("list")
    if not isinstance(rows, list):
        raise RuntimeError("Unknown mark-list schema; refusing to write")
    if any(not isinstance(row, dict) or not isinstance(row.get("point_id"), (int, str)) for row in rows):
        raise RuntimeError("Unknown mark-list entries; refusing to write")
    return {int(row["point_id"]) for row in rows}


def digest(ids):
    return hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest()


class OfficialMap:
    def __init__(self, page, map_id):
        self.page, self.map_id = page, map_id

    async def request(self, action, point=None):
        params = {"map_id": self.map_id, "app_sn": "ys_obc", "lang": "ko-kr"}
        if point is not None:
            params["point_id"] = point
        return await self.page.evaluate("""async ({url, params, write}) => {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), 20000);
            try {
                const options = {credentials:'include', cache:'no-store', signal:controller.signal};
                if (write) {
                    options.method='POST';
                    options.headers={'Content-Type':'application/json'};
                    options.body=JSON.stringify(params);
                } else { url += '?' + new URLSearchParams(params); }
                const response=await fetch(url, options);
                if (!response.ok) throw Error('HTTP '+response.status);
                return await response.json();
            } finally {clearTimeout(timeout);}
        }""", {"url": API + action, "params": params, "write": point is not None})

    async def read(self):
        return point_ids(await self.request("mark_map_point_list"))

    async def set_mark(self, point, desired):
        current = await self.read()
        if (point in current) == desired:
            return {"changed": False, "confirmed": desired}
        action = "add_mark_map_point" if desired else "new_del_mark_map_point"
        outcome = None
        try:
            reply = await self.request(action, point)
            outcome = {"retcode": reply.get("retcode"), "message": reply.get("message")}
        except Exception as exc:
            # An unanswered POST may have succeeded. Read the same ID before any
            # future retry; never select a replacement marker.
            outcome = {"transport_error": str(exc)}
        for attempt in range(6):
            try:
                if (point in await self.read()) == desired:
                    return {"changed": True, "confirmed": desired, "reply": outcome}
            except Exception:
                pass
            await asyncio.sleep(1 + attempt / 2)
        raise RuntimeError(f"Write could not be confirmed for point {point}: {outcome}")

    async def scene(self):
        return await self.page.evaluate("""() => ({
            hash:location.hash,
            popupCount:document.querySelectorAll('.map-popup').length,
            popupVisible:[...document.querySelectorAll('.map-popup')].some(e=>{
                const r=e.getBoundingClientRect(); return r.width>0 && r.height>0;
            }),
            markButtonCount:[...document.querySelectorAll('button')].filter(e=>
                ['맵 핀','맵 핀 취소'].includes(e.textContent.trim())).length
        })""")


async def run(args):
    existing = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None
    if existing and existing.get("needs_restore") and args.operation != "restore":
        raise RuntimeError("An earlier test needs restoration. Run with --operation restore first.")
    if args.operation == "restore":
        if not existing or not existing.get("needs_restore"):
            raise RuntimeError("No unfinished restoration")
        args.map_id, args.point = existing["map_id"], existing["point_id"]
    report = {"started_utc": datetime.now(timezone.utc).isoformat(),
              "map_id": args.map_id, "point_id": args.point, "operation": args.operation,
              "llm_calls": 0, "steps": [], "success": False}
    save(RESULT, report)
    async with async_playwright() as p:
        browser = await p.chromium.launch_persistent_context(
            str(ROOT / "official-browser-profile"), channel="chrome", headless=False,
            viewport={"width": 1280, "height": 900},
            args=["--disable-background-timer-throttling"],
        )
        page = browser.pages[0] if browser.pages else await browser.new_page()
        client = OfficialMap(page, args.map_id)
        original = None
        baseline = None
        journal = existing
        try:
            # No label filters, far from the test pin, at the broad map zoom.
            url = MAP + f"#/map/{args.map_id}?shown_types=&center=2008.50,-1084.00&zoom=-3.00"
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            print("LOGIN_NEEDED: Log into the official map in the opened Chrome window.", flush=True)
            deadline = asyncio.get_running_loop().time() + args.login_timeout
            last_error = None
            while asyncio.get_running_loop().time() < deadline:
                try:
                    baseline = await client.read()
                    break
                except Exception as exc:
                    last_error = str(exc)
                    await asyncio.sleep(3)
            if baseline is None:
                raise RuntimeError("Login/read unavailable: " + str(last_error))
            print("AUTHENTICATED: mark-list read succeeded", flush=True)
            if args.operation == "restore":
                original = bool(existing["original"])
                report["steps"].append(await client.set_mark(args.point, original))
                journal["needs_restore"] = False
                save(STATE, journal)
            else:
                original = args.point in baseline
                report["baseline"] = {"marked": original, "count": len(baseline), "sha256": digest(baseline)}
                scene = await client.scene()
                report["before_scene"] = scene
                if scene["popupCount"] or scene["markButtonCount"]:
                    raise RuntimeError("Test requires no floating marker popup/buttons")
                journal = {"map_id": args.map_id, "point_id": args.point,
                           "original": original, "needs_restore": True,
                           "baseline_hash": digest(baseline)}
                save(STATE, journal)
                desired = not original
                report["steps"].append({"set_opposite": await client.set_mark(args.point, desired)})
                interim = await client.read()
                if baseline.symmetric_difference(interim) != {args.point}:
                    raise RuntimeError("Unexpected marker changes detected; will restore the test pin only")
                report["steps"].append({"repeat_same_state": await client.set_mark(args.point, desired)})
                await page.reload(wait_until="domcontentloaded")
                after_reload = await client.read()
                if (args.point in after_reload) != desired:
                    raise RuntimeError("Changed state did not survive reload")
                report["changed_reload_confirmed"] = True
                report["after_scene"] = await client.scene()
                await page.screenshot(path=str(ROOT / "inspection" / "machine-mark-no-popup.png"))
        except Exception as exc:
            report["error"] = str(exc)
        finally:
            if original is not None and journal and journal.get("needs_restore"):
                try:
                    report["steps"].append({"restore": await client.set_mark(args.point, original)})
                    await page.reload(wait_until="domcontentloaded")
                    final = await client.read()
                    if (args.point in final) != original:
                        raise RuntimeError("Restoration did not survive reload")
                    report["restored_reload_confirmed"] = True
                    report["final"] = {"count": len(final), "sha256": digest(final),
                                       "same_as_baseline": final == baseline}
                    journal["needs_restore"] = False
                    save(STATE, journal)
                    await page.screenshot(path=str(ROOT / "inspection" / "machine-restored-no-popup.png"))
                except Exception as exc:
                    report["restore_error"] = str(exc)
                    print("RESTORATION_REQUIRED: " + str(exc), flush=True)
            report["success"] = not report.get("error") and not report.get("restore_error")
            if args.operation == "roundtrip":
                report["success"] = bool(report["success"] and report.get("changed_reload_confirmed")
                                         and report.get("restored_reload_confirmed")
                                         and report.get("final", {}).get("same_as_baseline"))
            report["finished_utc"] = datetime.now(timezone.utc).isoformat()
            save(RESULT, report)
            print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
            await browser.close()
    return 0 if report["success"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map-id", type=int, default=2)
    parser.add_argument("--point", type=int, default=105015)
    parser.add_argument("--operation", choices=["roundtrip", "restore"], default="roundtrip")
    parser.add_argument("--login-timeout", type=int, default=600)
    options = parser.parse_args()
    if options.map_id <= 0 or options.point <= 0:
        parser.error("map and point IDs must be positive")
    raise SystemExit(asyncio.run(run(options)))
