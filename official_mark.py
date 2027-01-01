"""Deterministic HoYoLAB mark/unmark verification. No LLM or screen matching.

Uses a dedicated browser profile and the account's ordinary same-site session.
Never reads/export cookies or changes any marker other than the requested ID.
"""
import argparse
import re
from collections import deque
from datetime import timedelta
import asyncio
import hashlib
import json
import os
import math
import random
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
    data.pop('catalog',None)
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


async def map_request(page,site,url,body=None):
    """Use the persistent Chrome context, independently of the tab's current document."""
    origin='https://gamedot.org' if site=='gamedot' else 'https://act.hoyolab.com'
    if not url.startswith('https://gamedot.org/api/' if site=='gamedot' else API):
        raise ValueError('지도 요청 주소 오류')
    probe=body is None and (url.startswith(API+'mark_map_point_list?') or url.endswith('/api/auth/me'))
    wait=0
    for attempt in range(3):
        if wait:await asyncio.sleep(wait)
        try:
            if probe:connection_event('request',site,attempt=attempt+1)
            response=await page.context.request.fetch(url,method='POST' if body is not None else 'GET',
                data=body,headers={'Origin':origin,'Referer':origin+'/','Cache-Control':'no-cache'},
                timeout=9000,max_redirects=0)
            try:
                if probe:connection_event('response',site,http=response.status)
                if response.status in (401,403) or 300<=response.status<400:
                    raise RuntimeError(f'{MAP_NAMES[site]} 로그인 또는 권한 확인 필요 (HTTP {response.status})')
                if site=='gamedot' and response.status in (429,500,502,503,504):
                    # A capacity rejection will not improve by retrying immediately.
                    stage='저장' if body is not None else '인증 조회' if url.endswith('/auth/me') else '핀 조회'
                    headers=response.headers
                    hint=headers.get('retry-after','') if isinstance(headers,dict) else ''
                    delay=int(hint) if hint.isascii() and hint.isdigit() and len(hint)<=6 else 0
                    overloaded=response.status==429 or bool(delay)
                    if response.status==500 and 'text/plain' in str(headers.get('content-type','')):
                        overloaded=overloaded or 'concurrent connections' in (await response.text()).lower()
                    if overloaded or body is not None or attempt==2:
                        reason='서버 혼잡' if overloaded else '서버 오류'
                        err=RuntimeError(f'원신맵스 {reason} (HTTP {response.status}) · {stage} 실패')
                        err.retry_after=max(30 if overloaded else 0,delay)
                        raise err
                    wait=1.0+attempt
                    continue
                if response.status in (408,502,503,504):
                    raise TimeoutError(f'HTTP {response.status}')
                if not response.ok:raise RuntimeError(f'{MAP_NAMES[site]} HTTP {response.status}')
                data=await response.json()
                if not isinstance(data,dict):raise ValueError('응답 형식')
                if probe:connection_event('decoded',site,retcode=data.get('retcode'),authenticated=data.get('authenticated') if type(data.get('authenticated'))==bool else None)
                return data
            finally:
                await response.dispose()
        except (PlaywrightError,TimeoutError,ValueError) as exc:
            if probe:connection_event('request_error',site,exc)
            if attempt or body is not None or type(exc).__name__=='TargetClosedError':
                raise RuntimeError(f'{MAP_NAMES[site]} 응답 확인 실패 · {type(exc).__name__}') from exc
            wait=.3


async def gamedot_request(page,path,body=None):
    return await map_request(page,'gamedot','https://gamedot.org'+path,body)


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
        await session.open(site='gamedot')
        page=session.gamedot_page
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


# In-memory only. Never store exception text, request data, URLs or response bodies.
_connection_events=deque(maxlen=300)
_kst=timezone(timedelta(hours=9))

def connection_event(stage,site='',error=None,**values):
    row={'kst':datetime.now(_kst).isoformat(timespec='milliseconds'),'stage':stage}
    if site in MAP_NAMES:row['site']=site
    for key,value in values.items():
        if type(value) in (bool,int) and abs(value)<2**32:row[key]=value
    if error is not None:
        cause=error.__cause__ or error
        text=(str(error)+' '+str(cause)).lower()
        for key,exc in [('error',error),('cause',cause)]:
            kind=type(exc).__name__
            row[key]=kind if kind in ('RuntimeError','TimeoutError','Error','TargetClosedError',
                'FileNotFoundError','PermissionError','JSONDecodeError','TypeError','ValueError',
                'ConnectionError','OSError','KeyError','AttributeError','BrokenPipeError','NotImplementedError') else 'other'
            code=getattr(exc,'winerror',None)
            if type(code)==int:row['winerror']=code
        row['category']=next((k for k in ('enotfound','eai_again','econnreset','econnrefused','etimedout',
            'certificate','unable_to_verify','self_signed','tls','proxy','timeout','targetclosederror',
            'has been closed','processsingleton','user data directory','executable doesn','access is denied',
            'launch_persistent_context','did not find','schema','entries','retcode=-2004','jsondecodeerror')
            if k in text),'other')
        for code in ('err_connection_reset','err_connection_closed','err_name_not_resolved',
                     'err_proxy_connection_failed','err_cert_authority_invalid','err_network_changed',
                     'err_internet_disconnected','err_socket_not_connected','err_access_denied',
                     'err_timed_out','err_connection_refused','err_ssl_protocol_error','eacces',
                     'eperm','enoent','epipe','err_module_not_found','cannot find module',
                     'driver connection closed','failed to launch','failed to start'):
            if code in text:
                row['reason']=code
                break
        tb=error.__traceback__
        frames=[]
        while tb:
            if tb.tb_frame.f_globals.get('__name__') in (__name__,'capture_app','__main__'):
                frames.append(tb.tb_lineno)
            tb=tb.tb_next
        row['lines']=frames[-6:]
    _connection_events.append(row)

def connection_report(version):
    profile=ROOT/'official-browser-profile'
    connection_event('export',profile=profile.is_dir(),profile_locked=chrome_profile_busy(),
                     local_state=(profile/'Local State').is_file(),windows_build=sys.getwindowsversion().build,
                     packaged=bool(getattr(sys,'frozen',False)))
    events=_connection_events.copy()
    return json.dumps({'version':version,'events':list(events)},ensure_ascii=False,indent=2)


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


class _MapChrome:
    """Read and update map state only after interactive Chrome has released the app profile."""
    def __init__(self,chrome):
        import msvcrt
        self.context=self.request=self
        self.gate=asyncio.Lock()
        self.seq=0
        self.tabs={}
        self.buffer=bytearray()
        self.proc=None
        r,self.out=os.pipe()
        try:self.inp,w=os.pipe()
        except OSError:
            os.close(r);os.close(self.out)
            raise
        try:
            handles=[msvcrt.get_osfhandle(fd) for fd in (r,w)]
            info=subprocess.STARTUPINFO()
            info.lpAttributeList={'handle_list':handles}
            for h in handles:os.set_handle_inheritable(h,True)
            self.proc=subprocess.Popen([str(chrome),'--user-data-dir='+str(ROOT/'official-browser-profile'),
                '--headless','--no-first-run','--disable-background-mode','--remote-debugging-pipe',
                '--remote-debugging-io-pipes='+','.join(map(str,handles)),'about:blank'],
                startupinfo=info,close_fds=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        except BaseException:
            os.close(self.inp);os.close(self.out)
            raise
        finally:
            os.close(r);os.close(w)

    def is_closed(self):
        return self.proc.poll() is not None

    def _call(self,method,params=None,session=None):
        self.seq+=1
        msg=dict(id=self.seq,method=method,params=params or {})
        if session:msg['sessionId']=session
        raw=json.dumps(msg).encode()+b'\0'
        while raw:
            sent=os.write(self.out,raw)
            if not sent:raise ConnectionError('Chrome 연결 종료')
            raw=raw[sent:]
        while True:
            while b'\0' not in self.buffer:
                chunk=os.read(self.inp,65536)
                if not chunk:raise ConnectionError('Chrome 종료')
                self.buffer.extend(chunk)
                if len(self.buffer)>32<<20:raise ValueError('지도 응답 크기 초과')
            end=self.buffer.index(0)
            packet=json.loads(self.buffer[:end])
            del self.buffer[:end+1]
            if packet.get('id')!=self.seq:continue
            if 'error' in packet:raise RuntimeError('Chrome 지도 탭 오류')
            return packet['result']

    def _fetch(self,origin,url,data):
        if origin not in self.tabs:
            target=self._call('Target.createTarget',{'url':'about:blank'})['targetId']
            sid=self._call('Target.attachToTarget',dict(targetId=target,flatten=True))['sessionId']
            nav=self._call('Page.navigate',{'url':origin+'/robots.txt'},sid)
            if nav.get('errorText'):raise RuntimeError('Chrome '+nav['errorText'][:60])
            for _ in range(100):
                state=self._call('Runtime.evaluate',dict(expression='location.origin',returnByValue=True),sid)
                if state['result'].get('value')==origin:break
                time.sleep(.05)
            else:raise RuntimeError('지도 주소 확인 실패')
            self.tabs[origin]=sid
        sid=self.tabs[origin]
        js="""async ([origin,url,data])=>{
          if(location.origin!==origin)throw Error();
          const opts={credentials:'include',redirect:'error',cache:'no-store',signal:AbortSignal.timeout(9000)};
          if(data!==null)Object.assign(opts,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
          const r=await fetch(url,opts);
          return [r.status,r.headers.get('retry-after')||'',r.headers.get('content-type')||'',await r.text()];
        }"""
        reply=self._call('Runtime.evaluate',dict(expression='('+js+')('+json.dumps([origin,url,data])+')',
                         awaitPromise=True,returnByValue=True),sid)
        if 'exceptionDetails' in reply:raise ConnectionError('Chrome 지도 응답 확인 실패')
        return reply['result']['value']

    async def fetch(self,url,*,method,data,headers,timeout,max_redirects):
        origin=headers['Origin']
        if (origin,url.startswith(API),url.startswith('https://gamedot.org/api/')) not in (
                ('https://act.hoyolab.com',True,False),('https://gamedot.org',False,True)):
            raise ValueError('지도 요청 주소 오류')
        async with self.gate:
            if self.is_closed():raise PlaywrightError('Chrome 종료')
            task=asyncio.create_task(asyncio.to_thread(self._fetch,origin,url,data))
            try:
                status,delay,mime,body=await asyncio.wait_for(asyncio.shield(task),20)
            except (asyncio.CancelledError,TimeoutError):
                if not self.is_closed():self.proc.terminate()
                await asyncio.gather(task,return_exceptions=True)
                raise
            except (OSError,RuntimeError,KeyError) as exc:
                connection_event('chrome_request_error','official' if url.startswith(API) else 'gamedot',exc,exit_code=self.proc.poll())
                raise PlaywrightError('Chrome 지도 연결 실패') from exc
        class Response:
            async def text(self):return body
            async def json(self):return json.loads(body)
            async def dispose(self):pass
        result=Response()
        result.status=status
        result.ok=200<=status<300
        result.headers={'retry-after':delay,'content-type':mime}
        return result

    async def close(self):
        async with self.gate:
            if not self.is_closed():
                try:os.write(self.out,b'{"id":0,"method":"Browser.close"}\0')
                except OSError:pass
            os.close(self.out);os.close(self.inp)
            try:await asyncio.to_thread(self.proc.wait,5)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                await asyncio.to_thread(self.proc.wait,3)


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
        self.progress=lambda text:None
        self.automatic=False
        self.server_retry={}
        self.open_lock=asyncio.Lock()
        self.use_map_chrome=False

    async def open(self, visible=False, site='official'):
        async with self.open_lock:
            await self._open(visible,site)

    async def _open(self,visible,site):
        if self.browser and not visible:
            for tab in (self.page,self.gamedot_page):
                if tab and not tab.is_closed():
                    if site=='gamedot' and (not self.gamedot_page or self.gamedot_page.is_closed()):self.gamedot_page=tab
                    if site=='official' and (not self.page or self.page.is_closed()):self.page=tab
                    return
            await self.close()
        if visible and self.visible:
            try:
                page=self.page if site=='official' else self.gamedot_page
                if page and not page.is_closed() and (not self.browser or self.page is not self.gamedot_page):
                    await page.bring_to_front()
                    return
                page=await self.browser.new_page()
            except PlaywrightError:
                await self.close()
        if not self.browser or (visible and not self.visible):
            await self.close()
            if chrome_profile_busy():
                raise RuntimeError('앱 전용 Chrome 창을 모두 닫은 후 다시 확인하세요.')
            if visible or not self.use_map_chrome:
                connection_event('driver_start',site,visible=visible)
                manager=async_playwright()
                try:
                    self.runtime=await manager.start()
                except Exception as exc:
                    connection=getattr(manager,'_connection',None)
                    init=getattr(connection,'_init_task',None)
                    if isinstance(init,asyncio.Task):
                        if not init.done():init.cancel()
                        await asyncio.gather(init,return_exceptions=True)
                    transport=getattr(connection,'_transport',None)
                    proc=getattr(transport,'_proc',None)
                    if isinstance(proc,asyncio.subprocess.Process) and proc.returncode is None:
                        try:await asyncio.wait_for(proc.wait(),.5)
                        except TimeoutError:
                            if proc.returncode is None:proc.kill()
                            await proc.wait()
                    connection_event('driver_failed',site,exc,exit_code=getattr(proc,'returncode',None))
                    if visible or sys.platform!='win32':raise
                    self.use_map_chrome=True
            if self.use_map_chrome and not visible:
                chrome=self._chrome()
                if not chrome:raise RuntimeError('Google Chrome을 찾지 못했습니다.')
                if chrome_profile_busy():raise RuntimeError('앱 전용 Chrome 창을 닫으세요.')
                connection_event('chrome_direct',site)
                self.browser=self.page=self.gamedot_page=_MapChrome(chrome)
                return
            connection_event('browser_start',site)
            try:
                self.browser=await self.runtime.chromium.launch_persistent_context(
                    str(ROOT/'official-browser-profile'),channel='chrome',headless=not visible,
                    viewport={'width':1280,'height':900},timeout=15000)
            except Exception:
                await self.close()
                raise
            version=getattr(getattr(self.browser,'browser',None),'version','')
            parts=version.split('.') if isinstance(version,str) else []
            connection_event('browser_ready',site,**{'chrome_'+str(i):int(x) for i,x in enumerate(parts[:4]) if re.fullmatch('[0-9]{1,6}',x)})
            self.visible=visible
            page=self.browser.pages[0] if self.browser.pages else await self.browser.new_page()
        if not visible:
            # Network requests use Chrome's session without rendering either interactive map.
            if site=='gamedot':self.gamedot_page=page
            else:self.page=page
            return
        if site=='gamedot':
            await page.goto('https://gamedot.org/genshin/map/teyvat',wait_until='domcontentloaded',timeout=60000)
            self.gamedot_page=page
        else:
            shown=''
            try:
                tree=await asyncio.wait_for(asyncio.to_thread(catalog_get,2,'/v2/map/label/tree?'),3)
                labels,_=classified_labels(tree['tree'])
                shown=','.join(str(label) for label in sorted(labels))
            except (OSError,ValueError,KeyError,RuntimeError):
                pass
            await page.goto(MAP+f'#/map/2?shown_types={shown}&zoom=-3.00',wait_until='domcontentloaded',timeout=60000)
            self.page=page

    @staticmethod
    def _chrome():
        paths=[Path(os.environ[key])/'Google/Chrome/Application/chrome.exe'
               for key in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA') if os.environ.get(key)]
        return next((path for path in paths if path.is_file()),None)

    async def login_in_chrome(self,sites,stop,notify):
        # Chrome owns the app profile exclusively throughout interactive sign-in.
        chrome=self._chrome()
        connection_event('login_prepare',chrome_found=chrome is not None,official='official' in sites,gamedot='gamedot' in sites)
        if chrome is None:raise RuntimeError('로그인에 필요한 Google Chrome을 찾지 못했습니다.')
        urls={'official':MAP+'#/map/2','gamedot':'https://gamedot.org/genshin/map/teyvat'}
        targets=[urls[site] for site in sites]
        if not targets or stop.is_set():return
        await self.close()
        process=subprocess.Popen([str(chrome),'--user-data-dir='+str(ROOT/'official-browser-profile'),
                                  '--disable-background-mode','--no-first-run','--new-window',*targets])
        connection_event('login_window_started')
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
        connection_event('launcher_exit',exit_code=process.returncode,handed_off=handed_off)
        while handed_off and chrome_profile_busy():
            if stop.is_set():return
            await asyncio.sleep(.5)
        connection_event('login_window_closed')
        if process.returncode and not handed_off:
            raise RuntimeError('Chrome 로그인 창이 정상적으로 종료되지 않았습니다. 창을 닫고 다시 시도하세요.')

    async def check_connection(self,site,visible=False):
        for attempt in range(2):
            try:
                connection_event('check',site,attempt=attempt+1,reuse=self.browser is not None)
                await self.open(visible=visible,site=site)
                connection_event('context_ready',site)
                if site=='official':
                    await OfficialMap(self.page,2).read()
                    return True
                authenticated=(await gamedot_request(self.gamedot_page,'/api/auth/me')).get('authenticated')
                if type(authenticated)!=bool:raise RuntimeError('원신맵스 인증 응답 형식 오류')
                return authenticated
            except Exception as exc:
                connection_event('check_error',site,exc)
                if not isinstance(exc,(PlaywrightError,RuntimeError)):raise
                # The tab can outlive its request context. Only repeat the read-only probe.
                cause=exc.__cause__ or exc
                if visible or attempt or type(cause).__name__!='TargetClosedError':raise
                connection_event('reopen',site)
                await self.close()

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
        if data is None:
            self.progress('원신맵스 · 로그인 및 수집품 목록 확인 중')
            await self.open(site='gamedot')
            path=f'/api/sites/genshin/maps/{code}/pins?type=wiki&id={spec[1]}&state=true'
            data=await self.game_read(self.gamedot_page,path)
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

    async def game_read(self,page,path):
        # Avoid sending a second request into a known outage on the first recovery probe.
        if self.automatic:
            auth=await gamedot_request(page,'/api/auth/me')
            if auth.get('authenticated') is False:raise RuntimeError('원신맵스 로그인이 필요합니다.')
            if auth.get('authenticated') is not True:raise RuntimeError('원신맵스 인증 응답 형식 오류')
            return await gamedot_request(page,path)
        # Both independent reads must succeed. A public pin list alone is not proof of login.
        auth,data=await asyncio.gather(gamedot_request(page,'/api/auth/me'),gamedot_request(page,path),
                                       return_exceptions=True)
        if isinstance(auth,BaseException):raise auth
        if auth.get('authenticated') is False:raise RuntimeError('원신맵스 로그인이 필요합니다.')
        if auth.get('authenticated') is not True:raise RuntimeError('원신맵스 인증 응답 형식 오류')
        if isinstance(data,BaseException):raise data
        return data

    async def set_game(self,state,desired):
        ref=state['game_pin']
        await self.open(site='gamedot')
        page=self.gamedot_page
        api='/api/sites/genshin/maps/'+GAMEDOT_MAPS[state['target']['map']][0]
        async def read():
            data=await self.game_read(page,api+'/pins/multiple?ids='+ref['pin']+'&state=true')
            values=[p['state'] for group in data['pins'] if str(group['server'])==ref['pin']
                    and group['mapCode']==GAMEDOT_MAPS[state['target']['map']][0]
                    for p in group['points'] if p['id']==ref['point']]
            if len(values)!=1 or type(values[0]) is not bool:raise RuntimeError('원신맵스 저장 상태 확인 실패')
            return values[0]
        # Only a fresh, authenticated snapshot of this exact pin may replace
        # the redundant pre-read. Retries and undo always consult the server.
        if not (desired and time.monotonic()<state.get('verified_until',0)) and await read()==desired:return False
        if 'gamedot' not in self.enabled():raise RuntimeError('원신맵스가 꺼져 있습니다.')
        failure=None
        try:
            await gamedot_request(page,api+'/collect',dict(pin=ref['pin'],point=ref['point'],state=desired))
        except (RuntimeError,PlaywrightError,TimeoutError) as exc:
            # A lost reply is ambiguous. Read back the same pin, never replay the POST.
            failure=exc
        if getattr(failure,'retry_after',0):
            # Reconciliation happens on the queued attempt, before any further POST.
            raise failure
        for delay in (0,.35,1):
            if delay:await asyncio.sleep(delay)
            if await read()==desired:return True
        if failure and 'HTTP 500' in str(failure):raise failure
        raise RuntimeError('원신맵스 저장 확인 실패 · 같은 핀으로 재시도하세요.')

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
        if self.automatic and not cached:
            # A game-only retry after restarting must not require HoYoLAB to be online.
            local=json.loads((ROOT/'reward-links.json').read_text('utf8')).get('catalog',{}).get(str(map_id))
            if local:
                self.catalogs[map_id]=(time.monotonic()-3540,local)
                return local
        if not cached or time.monotonic()-cached[0]>3600:
            try:
                fresh=await asyncio.wait_for(asyncio.to_thread(fetch_catalog,map_id),8)
            except (OSError,RuntimeError,ValueError):
                # The shipped public coordinates contain no account progress.
                fresh=cached[1] if cached else json.loads((ROOT/'reward-links.json').read_text('utf8')).get('catalog',{}).get(str(map_id))
                if not fresh:raise
                self.progress('공식 수집품 목록 응답 지연 · 저장된 좌표 사용')
                self.catalogs[map_id]=(time.monotonic()-3540,fresh)
            else:
                self.catalogs[map_id]=(time.monotonic(),fresh)
        return self.catalogs[map_id][1]

    async def register_reward(self,file,record,write_record,reserved,registered):
        state=record['registration']
        sites=state['destinations']
        mid=record['location']['map']
        maximum=float(state['max_distance'])
        self.progress('수집품 목록과 기존 등록 확인 중')
        points=await self.points(mid)
        by_id={p['id']:p for p in points}
        locked=state.get('target')
        if locked:
            current=by_id.get(locked['id'])
            if (not current or locked['map']!=mid or locked['kind']!=record['kind']
                    or not 0<=locked['distance']<=maximum
                    or any(current[k]!=locked[k] for k in ('x','y','label_id','underground'))):
                raise RuntimeError('고정된 보상 핀 정보 또는 거리 제한이 변경되었습니다.')
            choices=[(locked,reward_for(locked) or {})]
        else:
            if record['kind'] in ('oculus','mora'):
                point,reason=nearest_collectible(points,record['location'],record['kind'],set(),maximum)
                if not point:raise RuntimeError(reason)
                choices=[(point,{})]
            else:
                choices=self.reward_candidates(points,record['location'],maximum,state['search_basis'],state.get('recognize_starts',False))
            held=reserved(file,mid)
            prior=registered(file,mid) if registered and any(p['id'] in held for p,_ in choices) else set()

        def save():
            write_record(file,{'registration':state})

        for target,link in choices:
            oid=target['id']
            if not locked and oid in held-prior:raise RuntimeError('같은 보상 등록 대기 중')
            info=link.get('location',{})
            focus=target.get('start_pin')
            target['link_starts']=bool(focus) or state.get('link_starts',True)
            multi='member' in target
            if multi and 'gamedot' not in sites:
                raise RuntimeError('공통 핀의 개별 수집 확인에는 원신맵스가 필요합니다.')
            if not locked:
                state.update(target=target,operations=[],confirmed_maps=[],pending_maps=list(sites))
                if 'gamedot' in sites and record['kind']=='chest':
                    state['expected_game']=reward_signature([link.get('server'),link.get('point'),link.get('bundle'),info.get('game_starts')])
                state.pop('notice',None)
                state.pop('estimate',None)
            ops=state['operations']
            done=state['confirmed_maps']
            pending=state.setdefault('pending_maps',[s for s in sites if s not in done])
            errors=state.setdefault('site_errors',{})
            if focus:
                state['notice']='시작점 등록 · 별도 보상 핀은 변경하지 않습니다.'
                if info.get('uncertain_reward'):state['notice']='시작점 등록 · 독립 상자 보상 미확인'
            elif not target['link_starts'] and (info.get('starts') or info.get('game_starts')):
                state['notice']='시작점은 별도 등록이 필요합니다.'
            if info.get('arrival_estimate') and not focus:state['notice']='사진·설명으로 추정한 도착지'
            if link.get('basis')=='묶음 내 상대 배치 추정':state['estimate']=True
            game_supported=(record['kind']=='oculus' or link.get('status')=='연결' or multi) and (not focus or focus[1])
            if 'gamedot' in pending and not game_supported:
                if locked or 'official' not in sites:raise RuntimeError('원신맵스 대응 미확인 · 등록 보류')
                pending.remove('gamedot')
                state['notice']='원신맵스 대응 미확인 · 공식맵만 저장'
            state.update(status='sending',reason='보상 저장 확인 중')
            save()  # Both routes must use exactly this target, even after a crash.
            retryable=set()
            server_wait={}
            group=None

            async def apply(site):
                nonlocal group
                if site not in self.enabled():
                    retryable.add(site)
                    errors[site]='지도 OFF'
                    return
                if (not locked or self.automatic) and self.server_retry.get(site,0)>time.time():
                    retryable.add(site)
                    errors[site]='서버 복구 대기'
                    server_wait[site]=self.server_retry[site]-time.time()
                    return
                own=[o for o in ops if o['site']==site]
                verified_until=0
                try:
                    if site=='official':
                        if multi:
                            if 'gamedot' in pending:
                                errors[site]='공통 핀 · 원신맵스 확인 대기'
                                if 'gamedot' in retryable:retryable.add(site)
                                return
                            if group is None or (group['last'] and not group['b']):
                                group=await self.game_pair(target)
                            if not group['last']:
                                state['notice']='공식맵 공통 핀은 마지막 상자에서 등록'
                                pending.remove(site)
                                errors.pop(site,None)
                                save()
                                return
                            if not group['b']:raise RuntimeError('개별 상자 수집 상태 확인 필요')
                        self.progress('티바트 공식맵 · 등록 상태 확인 중')
                        await self.open()
                        client=OfficialMap(self.page,mid)
                        marked=await client.read()
                        ids=info.get('starts',[]) if target['link_starts'] else []
                        main=not info.get('representative') or target['link_starts']
                        if focus:
                            main=focus[0]==oid
                            ids=[focus[0]] if focus[0] and not main else []
                        if not main and not ids and 'gamedot' not in sites:
                            raise RuntimeError('등록할 공식맵 시작점이 없습니다.')
                        for i in ids:
                            if i not in by_id or not (reward_for(by_id[i]) or {}).get('support'):
                                raise RuntimeError('공식맵 시작점 정보 변경 · 등록 보류')
                        valid=([oid] if main else [])+list(ids)
                        if any(o['id'] not in valid for o in own):raise RuntimeError('고정된 시작점이 변경되었습니다.')
                        if not own:
                            own=[dict(site=site,id=i,start=i!=oid) for i in valid if i not in marked]
                            ops.extend(own)
                        client.initial_marks=(time.monotonic(),marked)
                    else:
                        expected=state.get('expected_game')
                        if expected and expected!=reward_signature([link.get('server'),link.get('point'),link.get('bundle'),info.get('game_starts')]):
                            raise RuntimeError('원신맵스 대응이 변경되어 재시도를 중단했습니다.')
                        verified_until=time.monotonic()+2
                        pair=await self.game_pair(target)
                        if multi:group=pair
                        refs=[r for n,r in enumerate([pair]+pair.get('starts',[]))
                              if (not n or target['link_starts']) and (not focus or r['point']==focus[1])]
                        valid={(v['pin'],v['point']) for v in refs}
                        if not refs or any((o['pin'],o['point']) not in valid for o in own):
                            raise RuntimeError('보상 대응이 변경되어 등록을 중단했습니다.')
                        ref=dict(pin=refs[0]['pin'],point=refs[0]['point'])
                        if state.get('game_pin',ref)!=ref:raise RuntimeError('원신맵스 대상이 변경되었습니다.')
                        state['game_pin']=ref
                        state.setdefault('game_preexisting',refs[0]['b'])
                        if not own:
                            own=[dict(site=site,pin=r['pin'],point=r['point'],start=r is not pair)
                                 for r in refs if not r['b']]
                            ops.extend(own)
                        else:
                            verified_until=0
                    for op in own:
                        if op.get('done'):continue
                        if site not in self.enabled():
                            retryable.add(site)
                            errors[site]='지도 OFF'
                            return
                        self.progress(MAP_NAMES[site]+' · 저장 및 서버 확인 중')
                        retry=op.get('attempted',False)
                        op['attempted']=True
                        save()
                        if site=='official':
                            outcome=await client.set_mark(op['id'],True) if op['id'] not in marked else {'changed':False}
                            changed=outcome.get('changed') if isinstance(outcome,dict) else None
                        else:
                            changed=await self.set_game(dict(target=target,game_pin=op,verified_until=verified_until),True)
                        if changed is False and not retry:op['preexisting']=True
                        op['done']=True
                        state.setdefault('marked_at',datetime.now(timezone.utc).isoformat())
                        save()
                except Exception as exc:
                    reason=str(exc)
                    if 'retcode=-2004' in reason:reason='티바트 공식맵 로그인이 필요합니다.'
                    if isinstance(exc,PlaywrightError):reason='Chrome 연결 중단'
                    server_wait[site]=getattr(exc,'retry_after',0)
                    errors[site]=reason or type(exc).__name__
                    if 'retcode=-2004' not in reason and (isinstance(exc,(TimeoutError,ConnectionError,PlaywrightError)) or any(
                        word in reason for word in ('HTTP 5','HTTP 408','HTTP 429','응답 확인 실패','저장 확인 실패','could not be confirmed','서버 오류'))):
                        retryable.add(site)
                    return
                self.server_retry.pop(site,None)
                if own and site not in done:done.append(site)
                pending.remove(site)
                errors.pop(site,None)
                save()

            active=[s for s in pending if not self.automatic or s in state.get('retry_maps',pending)]
            if multi:
                for site in ('gamedot','official'):
                    if site in active:await apply(site)
            else:
                results=await asyncio.gather(*(apply(site) for site in active),return_exceptions=True)
                for result in results:
                    if isinstance(result,BaseException):raise result
            if pending:
                state['status']='unregistered'
                saved=' · '.join(MAP_NAMES[s] for s in done)
                state['reason']=(saved+' 완료 · ' if saved else '')+' · '.join(
                    MAP_NAMES[s]+' 대기 ('+errors.get(s,'상태 확인 필요')+')' for s in pending)
                if retryable:
                    count=state.get('retry_count',0)
                    delay=min(300,15*2**min(5,count))
                    delay=max(delay,max(server_wait.values(),default=0))
                    due=time.time()+delay+random.uniform(0,min(5,delay*.1))
                    for failed in retryable:
                        if errors[failed] not in ('지도 OFF','서버 복구 대기','공통 핀 · 원신맵스 확인 대기'):
                            self.server_retry[failed]=due
                    state.update(retry_at=due,retry_count=count+1,retry_maps=sorted(retryable))
                else:state.pop('retry_at',None)
                save()
                return state
            if not ops and not locked:
                for key in ('game_pin','game_preexisting','target','operations','pending_maps'):
                    state.pop(key,None)
                continue
            for key in ('retry_at','retry_count','retry_maps','site_errors','pending_maps'):state.pop(key,None)
            state.update(status='marked',reason=(' · '.join(MAP_NAMES[s] for s in done)+' 저장 확인') if done else '이미 등록된 핀 확인',
                         marked_at=state.get('marked_at') or datetime.now(timezone.utc).isoformat())
            save()
            return state
        raise RuntimeError('이미 마킹되었습니다' if choices[0][0]['id'] in prior else '이미 마킹되었을수 있습니다')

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
            target=state.get('target')
            if (sites and set(sites)<=set(MAP_NAMES) and 'search_basis' in state
                    and kind in ('oculus','chest','mora') and (target is None or 'operations' in state)):
                return await self.register_reward(file,record,write_record,reserved,registered)
            if not sites or not (set(sites)-set(state.get('confirmed_maps',[])))<=set(self.enabled()):
                raise RuntimeError('캡처할 때 선택한 지도가 꺼져 있습니다. 설정을 확인하세요.')
            client=None
            if 'official' in sites and 'official' not in state.get('confirmed_maps',[]):
                self.progress('티바트 공식맵 · 연결 확인 중')
                await self.open()
                client=OfficialMap(self.page,int(location['map']))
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
            state.pop('retry_at',None)
            if 'retcode=-2004' in str(exc):exc=RuntimeError('티바트 공식맵 로그인이 필요합니다.')
            if isinstance(exc,PlaywrightError):exc=RuntimeError('지도 연결 중단 · 로그인 창을 닫고 같은 캡처를 재시도하세요.')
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
        for key in ('retry_at','retry_maps','retry_count','pending_maps','site_errors'):state.pop(key,None)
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
        url=API+action
        if point is None:
            from urllib.parse import urlencode
            url+='?'+urlencode(params)
        return await map_request(self.page,'official',url,params if point is not None else None)

    async def read(self):
        return point_ids(await self.request("mark_map_point_list"))

    async def set_mark(self, point, desired):
        first=getattr(self,'initial_marks',None)
        self.initial_marks=None
        current=first[1] if first and time.monotonic()-first[0]<2 else await self.read()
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
        if outcome.get('retcode')==-2004:
            raise RuntimeError('티바트 공식맵 로그인 필요 · Write could not be confirmed (retcode=-2004)')
        for attempt in range(4):
            try:
                if (point in await self.read()) == desired:
                    return {"changed": True, "confirmed": desired, "reply": outcome}
            except Exception as exc:
                if 'retcode=-2004' in str(exc) or attempt==3:raise
            if attempt<3:await asyncio.sleep((.35,1,2)[attempt])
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
