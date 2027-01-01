"""Genshin collection capture: one foreground keypress, one full-screen PNG."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import shutil
import tempfile
import hashlib
import threading
import time
import uuid
import asyncio
import math
from contextlib import nullcontext
from functools import lru_cache
import winsound
import wave
from datetime import datetime
from zoneinfo import ZoneInfo
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from official_mark import connection_event, connection_report

from PIL import Image, ImageChops, ImageEnhance, ImageDraw, ImageTk
# Keep the minimap worker single-threaded before NumPy loads its BLAS runtime.
os.environ.update(OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', OMP_NUM_THREADS='1')
import numpy as np
import cv2
from official_mark import SYNC_SCOPES, sync_maps, reward_for, MAP_NAMES, enabled_maps, chrome_profile_busy
from official_mark import RegistrationSession, OfficialMap, collectible_place, collectible_name, map_place_labels

ROOT = Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
APP_VERSION = '0.2.0-rc32-auth3'
PATCH_NOTES = (
    '2027-01-01 · v0.2.0-rc32-auth3\n• 지도 드라이버 시작 실패 시 전용 Chrome으로 연결합니다. 로그인은 일반 Chrome에서 진행합니다.\n\n'
    '2027-01-01 · v0.2.0-rc32-auth2\n• 설정의 계정 연결에서 이번 실행의 진단 로그를 파일로 저장할 수 있습니다.\n\n'
    '2026-12-31 · v0.2.0-rc32\n• 등록 지도와 탐색 반경을 메인에서 바꿀 수 있습니다.\n• 동기화 비교 결과에서 바로 적용할 항목을 선택할 수 있습니다.\n\n'
    '2026-12-31 · v0.2.0-rc31\n• 최근 등록 위치를 메인에 표시하고 동기화 비교와 적용을 분리했습니다.\n\n'
    '2026-12-30 · v0.2.0-rc30\n'
    '• 지도별 연결 상태와 등록 여부를 한 화면에서 확인하세요.\n'
    '• 시작점과 보상 맞추기, 지도 간 전송을 분리했습니다.\n'
    '• 서버가 혼잡하면 중복 요청을 줄이고 해당 지도만 자동 재시도합니다.\n\n'
    '2026-12-30 · v0.2.0-rc29\n'
    '• 양쪽 지도에 독립적으로 등록하고 서버 오류가 난 지도만 자동 재시도합니다.\n'
    '• 대상과 성공 기록을 유지합니다. 보관하거나 지도를 끄면 자동 등록을 멈춥니다.\n\n'
    '2026-12-30 · v0.2.0-rc28\n'
    '• 원신맵스 HTTP 500 발생 시 조회만 두 번 더 시도합니다. 저장 응답이 끊기면 같은 핀의 상태를 확인합니다.\n\n'
    '2026-12-28 · v0.2.0-rc27\n'
    '• 지도 열기와 로그인을 분리했습니다. 지도 창을 열어 두고도 등록할 수 있습니다.\n'
    '• 앱 전용 Chrome에서 로그인한 뒤 창을 닫으면 지도별로 연결을 확인합니다.\n'
    '• 인증과 핀 조회를 가볍게 처리하고 응답이 끊기면 저장 여부를 다시 확인합니다.\n\n'
    '2026-12-24 · v0.2.0-rc26\n'
    '• 시작점도 인식을 켜면 시작점에서 해당 핀을 따로 등록할 수 있습니다.\n'
    '• 시작점 ↔ 보상 비교로 켜진 지도별 누락 기록을 확인하고 추가하세요.\n\n'
    '2026-12-24 · v0.2.0-rc25\n'
    '• 상자를 연 위치에서 등록하세요. 두 지도 좌표를 함께 사용하거나 우선할 지도를 선택할 수 있습니다.\n'
    '• 확인된 선령·도전 시작점도 함께 기록합니다. 설정에서 끌 수 있습니다.\n'
    '• 같은 도전의 개별 보상은 하나씩 등록하고, 등록 해제 시 기존 수집 기록을 유지합니다.\n\n'
    '2026-12-24 · v0.2.0-rc24\n'
    '• 핀 등록 지도를 켜거나 끄면 바로 저장되며 앱을 다시 열어도 유지됩니다.\n\n'
    '2026-12-24 · v0.2.0-rc23\n'
    '• 미니맵의 지형을 비교해 지상과 지하 중 먼저 확인할 지도를 고릅니다.\n'
    '• 지하에서는 층별 지형을 대조하고, 지상에서는 예상 위치 주변부터 검색 범위를 넓힙니다.\n'
    '• 위치를 확인하지 못하면 기존 검색으로 다시 시도합니다. 저사양 모드는 전체 지도만 사용합니다.\n\n'
    '2026-12-20\n'
    '• 지도 동기화에서 전체 지역을 한 번에 비교하고 변경 내역을 일괄 적용할 수 있습니다.\n'
    '• 로그인용 Chrome이 프로필을 사용 중이면 창을 닫을 때까지 기다린 뒤 두 지도의 연결을 확인합니다.\n'
    '• 원신맵스 로그인은 일반 Chrome에서 진행하고 창을 닫은 뒤 연결을 확인합니다.\n'
    '• 설정에서 지도별 로그인 상태와 단축키 등록 대상을 확인하고 화살표로 기록을 옮길 수 있습니다.\n'
    '• 원본에서 전체 지도·미니맵과 조작 UI를 판별한 뒤, 실패할 때만 축척을 바꿔 최대 3회 찾습니다.\n'
    '• 사진과 설명으로 상자 연결을 보완했습니다. 지도 동기화의 핀 대조표에서 연결·보조·미확정 내역을 확인하세요.\n'
    '• 공식 지도와 게임닷의 상자·신의 눈 수집 기록 비교, 합치기, 선택 덮어쓰기를 추가했습니다.\n'
    '• 남은 수집품에서 공식 지도에 미등록된 상자와 신의 눈이 많은 구역을 확인할 수 있습니다.\n'
    '• 정밀 특징점 색인은 필요할 때 로드하고, 지상 인식 뒤 진단용 반복 매칭을 줄였습니다.\n'
    '• 저사양 모드를 추가했습니다: 전체 지도 전용·지도 인식 스레드 제한·자동 등록 브라우저 정리.\n'
    '• 가까운 미획득 상자가 없으면 주변의 기존 마킹과 이 프로그램의 등록 기록을 확인해 안내합니다.\n'
    '• 알림에 상자 세부 종류와 신의 눈 속성을 표시합니다.\n'
    '• 기타 단축키로 모라상자·음반·전망 포인트·서적·레시피·중요 아이템을 등록합니다.\n'
    '• Ctrl+수집 단축키로 같은 종류의 최근 등록 1개를 해제합니다.\n'
    '• 앱 시작 시 등록용 지도를 미리 준비합니다.\n'
    '• 알림 지도 범위를 직전 버전의 가로·세로 80%로 줄여 확대했습니다.\n'
    '• 완료 알림의 지도 범위를 가로·세로 각각 75%로 줄여 확대했습니다.\n'
    '• 최근 확인된 미니맵 위치와 배율을 재사용하고, 2배 확대 화면의 재검색을 보강했습니다.\n'
    '• 수집 완료 팝업의 유지·페이드 시간을 1.5배로 늘렸습니다.\n'
    '• 마커 위의 수락 대기 말풍선을 본체에 붙은 표시로 함께 처리합니다.\n'
    '• 등록 완료 알림에 공식 지도 위치와 마킹한 수집품을 표시합니다.\n'
    '• 지도 아이콘에 붙은 위·아래 화살표와 지하 표기를 함께 인식합니다.\n'
    '• 미니맵이 보이는 화면에서 왼쪽 세로선을 큰 지도 줌 막대로 오인하는 경우를 줄였습니다.\n'
    '• 원본 위치 인식에 실패하면 표식을 보정한 화면으로 다시 시도합니다.'
)
CAPTURES = ROOT / 'captures'
EXE = ROOT / 'upstream-genshin-overlay/build/Release/genshin-overlay.exe'
HDR_EXE = ROOT / 'build-work/capture-hdr.exe'
RAW_LIMIT = 2_000_000_000
RAW_DAYS = 21
CAPTURE_DELAY = .300
SETTINGS = ROOT/'capture-settings.json'
SOUNDS = ROOT/'sounds'
MAP_OVERLAY_TEMPLATES = ROOT/'map-overlay-templates.npz'
KINDS = {0x30: ('oculus', '신의 눈'), 0xBD: ('chest', '상자'), 0xBB: ('mora', '기타')}
KEY_OPTIONS = {'0':0x30,'-':0xBD,'=':0xBB,**{str(i):0x30+i for i in range(1,10)},
               **{chr(i):i for i in range(65,91)},**{f'F{i}':0x6F+i for i in range(1,13)},
               **{f'Num{i}':0x60+i for i in range(10)}}
KIND_NAMES={'oculus':'신의 눈','chest':'상자','mora':'기타'}
RESULT_RE = re.compile(r'map (\d+), group (\d+), floor (\d+)\)\s+lat ([\d.-]+)\s+lng ([\d.-]+)\s+zoom ([\d.]+)\s+score ([\d.]+)\s+search ([\d.]+) ms')


def capture_delay(settings):
    value=float(settings.get('capture_delay_ms',CAPTURE_DELAY*1000))
    if not math.isfinite(value) or not 0<=value<=5000:
        raise ValueError('캡처 대기시간은 0~5000ms로 입력하세요.')
    return value/1000


def sound_path(clip):
    path=(SOUNDS/clip['file']).resolve()
    if not path.is_relative_to(SOUNDS.resolve()) or not path.is_file():
        raise ValueError('음원 파일을 찾을 수 없습니다.')
    with wave.open(str(path),'rb') as stream:
        if not 0<stream.getnframes()/stream.getframerate()<=5.801:
            raise ValueError('음원은 끝 여유를 포함해 5.8초 이내여야 합니다.')
    return path


def audio_volume(value):
    value=float(value)
    if not math.isfinite(value) or not 0<=value<=100:
        raise ValueError('볼륨은 0~100%로 설정하세요.')
    return value


def clip_volume(settings,clip):
    key='alert_volume' if clip.get('alert') else 'capture_volume'
    return audio_volume(settings.get(key,settings.get('sound_volume',100)))


def scale_wav(source,destination,volume):
    volume=audio_volume(volume)
    with wave.open(str(source),'rb') as stream:
        params=stream.getparams()
        if stream.getsampwidth()!=2: raise ValueError('16비트 PCM 음원만 재생합니다.')
        samples=np.frombuffer(stream.readframes(stream.getnframes()),dtype='<i2').astype(np.float32)
    with wave.open(str(destination),'wb') as stream:
        stream.setparams(params)
        stream.writeframes(np.rint(samples*(volume/100)).astype('<i2').tobytes())


def select_sound(bank,settings,kind):
    if not settings.get('sound_enabled',True): return None
    key={'saved':settings.get('capture_sound','shutter'),'registered':'bell','error':'double'}.get(kind)
    return next((dict(c,alert=kind!='saved') for c in bank.get('capture',[]) if c['id']==key),None)


def tonemap_hdr(data, exposure_percent=60.0, hdr=True, inverse=False, white_nits=None):
    if not math.isfinite(exposure_percent) or not 1<=exposure_percent<=100:
        raise ValueError('HDR 밝기는 1~100%로 입력하세요.')
    if len(data)<148:
        raise ValueError('HDR 프레임이 잘렸습니다.')
    header=np.frombuffer(data[:148],dtype='<u4')
    width,height=int(header[4]),int(header[3])
    if (header[0]!=0x20534444 or header[32]!=10 or header[33]!=3 or header[35]!=1
            or not 0<width<=16384 or not 0<height<=16384 or len(data)!=148+width*height*8):
        raise ValueError('FP16 HDR 프레임 형식이 잘못됐습니다.')
    rgb=np.frombuffer(data,offset=148,dtype='<f2').reshape(height,width,4)[...,:3].astype(np.float32)
    if not np.isfinite(rgb).all():
        raise ValueError('HDR 프레임에 유효하지 않은 픽셀이 있습니다.')
    rgb=np.maximum(rgb,0)
    if hdr and inverse:
        if white_nits is None or not math.isfinite(white_nits) or white_nits<=0:
            raise ValueError('모니터 SDR 기준 흰색을 읽지 못했습니다. 다시 시도하거나 HDR 역보정을 끄세요.')
        rgb *= 80/white_nits
    elif hdr:
        # Exposure is applied before tone mapping, while highlight detail remains.
        rgb *= (80/203)*(exposure_percent/100)
        luminance=rgb@np.array([.2126,.7152,.0722],dtype=np.float32)
        rgb /= 1+luminance[...,None]
    # With HDR disabled, WGC's linear SDR pixels only need sRGB encoding.
    rgb=np.clip(rgb,0,1)
    encoded=rgb**(1/2.2) if hdr and inverse else np.where(rgb<=.0031308,12.92*rgb,1.055*rgb**(1/2.4)-.055)
    return Image.fromarray(np.rint(encoded*255).astype('uint8'))


def capture_hdr(hwnd, exposure_percent=60.0, inverse=True):
    process=subprocess.run([str(HDR_EXE),'-',str(hwnd)],cwd=ROOT,capture_output=True,
                           timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
    details=process.stderr.decode('utf8',errors='replace').strip()
    if process.returncode:
        raise RuntimeError('HDR 캡처 실패: '+details)
    metadata=json.loads(details)
    is_hdr=metadata['output_color_space']==12
    frame=tonemap_hdr(process.stdout,float(exposure_percent),is_hdr,inverse,metadata.get('sdr_white_nits'))
    if frame.size!=(metadata['width'],metadata['height']):
        raise ValueError('캡처 크기와 메타데이터가 일치하지 않습니다.')
    applied=is_hdr and inverse
    metadata.update(method='WGC FP16',hdr_inverse_enabled=inverse,hdr_inverse_applied=applied,
                    tone_mapping='SDR white inverse + gamma 2.2' if applied else ('luminance Reinhard' if is_hdr else 'linear to sRGB'),
                    exposure_percent=None if applied else (exposure_percent if is_hdr else 100))
    return frame,metadata


def notification(kind,text):
    if kind=='saved':
        match=re.search(r'_KST_(oculus|chest|mora)_',text)
        name=KIND_NAMES[match[1]] if match else '수집품'
        return (name+' 캡처됨','위치 인식 대기 중','#245a85',4000)
    if kind=='info' and text.startswith('위치 인식 중:'):
        return ('캡처됨 · 위치 인식 중','아직 지도에 등록되지 않았습니다.','#245a85',0)
    if kind=='located':
        return ('위치 인식됨 · 등록 확인 중',text,'#806015',0)
    if kind=='registered':
        return ('등록 완료',text,'#146441',8000)
    if kind=='unmarking':
        return ('등록 해제 확인 중',text,'#806015',0)
    if kind=='unmarked':
        return ('등록 해제 완료',text,'#245a85',8000)
    if kind=='info' and text.startswith('등록 해제:'):
        return ('등록 해제',text,'#245a85',8000)
    if kind=='info' and text in ('이미 마킹되었습니다','이미 마킹되었을수 있습니다'):
        return (text,'주변 상자의 기존 획득 표시를 확인했습니다.','#806015',8000)
    if kind=='error' and '자동 재시도 대기' in text:
        return ('자동 재시도 예정',text.split(' (')[0],'#805412',7000)
    if kind=='error':
        return ('미등록' if text.startswith('미등록') else '처리 오류',text,'#992f35',12000)
    return None


DISTRIBUTION_MAPS={'티바트':2,'연하궁':7,'층암거연·지하 광갱':9,'지난날의 바다':34,
                   '태고의 신성한 산':36,'공간의 신전':37,'서리달':40}


REGION_NAMES={1:'몬드',2:'리월',3:'이나즈마',4:'수메르',8:'폰타인',11:'나타',13:'노드크라이',16:'스네즈나야'}


def collectible_points(points):
    grouped={p['id']:reward_for(p) for p in points if p['kind']=='chest' and 'id' in p}
    result=[]
    for point in points:
        if point['kind'] not in ('chest','oculus'):continue
        p=dict(point)
        reward=grouped.get(p.get('id')) or {}
        if reward.get('alternate') and not grouped.get(reward['alternate']):reward={}
        info=reward.get('location',{})
        if info.get('no_reward') or reward.get('support'):continue
        if info.get('arrival'):p['x'],p['y']=info['xy']
        if info.get('representative'):p['required_starts']=info['starts']
        if reward.get('moved_from') and grouped.get(reward['moved_from']):p['moved_from']=reward['moved_from']
        group=reward.get('bundle')
        if group and all((grouped.get(i) or {}).get('bundle') is group for i,_ in group['official']):
            ids=sorted(i for i,_ in group['official'])
            count,extra=divmod(len(group['members']),len(ids))
            p['reward_count']=count+int(ids.index(p['id'])<extra)
        result.append(p)
    return result


def remaining_areas(points,marked,map_id):
    # Each point belongs to exactly one preview-sized area, including negative coordinates.
    groups={}
    for point in points:
        complete=point['id'] in marked and all(i in marked for i in point.get('required_starts',[]))
        if point['map']!=map_id or point['kind'] not in ('chest','oculus') or complete or point.get('moved_from') in marked:
            continue
        key=(math.floor(point['x']/480)*480+240,math.floor(point['y']/270)*270+135)
        groups.setdefault(key,[]).append(point)
    return groups


def marked_map_preview(target,location,remaining=None):
    """Render official cached map art around the confirmed collectible coordinate."""
    folder=EXE.parent/'map_data'
    lines=(folder/'manifest.tsv').read_text(encoding='utf8').splitlines()
    grid=next(row.split('\t') for row in lines if row.startswith('grid\t'+str(int(target['map']))+'\t'))
    _,_,columns,rows,size,origin_x,origin_y,relative=grid
    columns,rows,size=int(columns),int(rows),int(size)
    tx,ty=target.get('reward_xy',(target['x'],target['y']))
    center_x=float(tx)+float(origin_x)
    center_y=float(ty)+float(origin_y)
    width,height=800,450
    left,top=math.floor(center_x-width/2),math.floor(center_y-height/2)
    terrain=Image.new('RGB',(width,height),'#233c48')
    loaded=0
    tile_dir=(folder/relative).resolve()
    if not tile_dir.is_relative_to(folder.resolve()):raise ValueError('잘못된 지도 이미지 경로')
    # Use the same prior Teyvat tile coverage as verify_minimap for gaps.
    caches=[(tile_dir,top)]
    previous=(tile_dir.parent/'2_eea752b746ae1f2e0c1988a574f2b7b0').resolve()
    if (tile_dir.name=='2_bd70cde160dbd523926208d9fa8961a1' and previous.is_relative_to(folder.resolve())
            and (float(origin_x),float(origin_y))==(24207,16411) and previous.is_dir()):
        caches.append((previous,top-16411+8915))
    coverage=Image.new('1',terrain.size)
    for directory,origin in caches:
        for ty in range(max(0,origin//size),min(rows-1,(origin+height-1)//size)+1):
            for tx in range(max(0,left//size),min(columns-1,(left+width-1)//size)+1):
                path=directory/f'{tx}_{ty}.webp'
                if not path.is_file() or path.stat().st_size==0:continue
                x,y=tx*size-left,ty*size-origin
                mask=ImageChops.invert(coverage.crop((x,y,x+size,y+size)))
                with Image.open(path) as tile:
                    terrain.paste(tile.convert('RGB'),(x,y),mask)
                coverage.paste(255,(x,y,x+size,y+size))
                loaded+=1
        if not ImageChops.invert(coverage.crop((160,90,640,360))).getbbox():break
    else:
        whole=folder/('whole_'+tile_dir.name+'.png')
        if whole.is_file():
            with Image.open(whole) as small:
                sx,sy=small.width/(columns*size),small.height/(rows*size)
                terrain.paste(small.convert('RGB').transform((width,height),Image.Transform.AFFINE,
                    (sx,0,left*sx,0,sy,top*sy),Image.Resampling.BILINEAR),(0,0),ImageChops.invert(coverage))
                loaded+=1
    if not loaded:raise ValueError('지도 미리보기 이미지가 없습니다.')
    layer_shown=False
    if target.get('underground') and int(location.get('floor',0))>0:
        layer=next((line.split('\t') for line in lines if line.startswith('image\t') and
                    line.split('\t')[1:4]==[str(int(target['map'])),str(int(location['group'])),str(int(location['floor']))]),None)
        if layer is not None:
            path=(folder/layer[6]).resolve()
            if path.is_relative_to(folder.resolve()) and path.is_file():
                with Image.open(path) as image:
                    overlay=image.convert('RGBA')
                    lx,ly=float(layer[4]),float(layer[5])
                    rx,ry=(float(layer[7]),float(layer[8])) if len(layer)>8 else (lx+overlay.width,ly+overlay.height)
                    if rx>lx and ry>ly:
                        overlay=overlay.transform((width,height),Image.Transform.AFFINE,
                            (overlay.width/(rx-lx),0,(left-float(origin_x)-lx)*overlay.width/(rx-lx),
                             0,overlay.height/(ry-ly),(top-float(origin_y)-ly)*overlay.height/(ry-ly)),Image.Resampling.BILINEAR)
                        terrain=Image.blend(terrain,Image.new('RGB',terrain.size,'#17212a'),.45)
                        terrain.paste(overlay,(0,0),overlay)
                        layer_shown=True
    if remaining is not None:
        result=terrain.crop((160,90,640,360)).resize((640,360),Image.Resampling.LANCZOS)
        draw=ImageDraw.Draw(result)
        for point in sorted(remaining,key=lambda p:p['kind']):
            x=round((point['x']-target['x']+240)*640/480)
            y=round((point['y']-target['y']+135)*360/270)
            box=(x-6,y-6,x+6,y+6)
            shape=draw.rectangle if point['kind']=='chest' else draw.ellipse
            shape(box,fill='#ffc046' if point['kind']=='chest' else '#4aeaff',outline='#142334',width=2)
            if point['underground']:draw.line((x-3,y,x+3,y),fill='#142334',width=2)
        return result
    view_width,view_height=width*.60,height*.60
    view_left=center_x-left-view_width/2
    view_top=center_y-top-view_height/2
    result=terrain.resize((320,180),Image.Resampling.LANCZOS,
                          box=(view_left,view_top,view_left+view_width,view_top+view_height))
    draw=ImageDraw.Draw(result)
    x,y=160,90
    draw.ellipse((x-11,y-11,x+11,y+11),fill='#e94f38',outline='white',width=3)
    draw.line((x-4,y,x-1,y+3,x+5,y-4),fill='white',width=2)
    result.info['underground_layer']=layer_shown
    return result


class StatusToast:
    """A reusable click-through, non-activating status window; no game hooks."""
    def __init__(self,parent):
        self.parent=parent
        self.window=tk.Toplevel(parent)
        self.window.title('원신 수집 알림')
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes('-topmost',True)
        self.content=tk.Frame(self.window)
        self.content.pack(side='left',fill='both',expand=True)
        self.preview=tk.Label(self.window,borderwidth=0)
        self.preview_image=None
        self.title=tk.Label(self.content,font=('',16,'bold'),fg='white',anchor='w')
        self.title.pack(fill='x',padx=16,pady=(12,3))
        self.detail=tk.Label(self.content,font=('',11),fg='white',wraplength=420,justify='left',anchor='w')
        self.detail.pack(fill='x',padx=16,pady=(0,12))
        self.u=C.WinDLL('user32',use_last_error=True)
        self.u.GetParent.argtypes=[W.HWND]
        self.u.GetParent.restype=W.HWND
        self.u.GetWindowLongPtrW.argtypes=[W.HWND,C.c_int]
        self.u.GetWindowLongPtrW.restype=C.c_ssize_t
        self.u.SetWindowLongPtrW.argtypes=[W.HWND,C.c_int,C.c_ssize_t]
        self.u.SetWindowLongPtrW.restype=C.c_ssize_t
        self.u.SetWindowPos.argtypes=[W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT]
        self.u.SetLayeredWindowAttributes.argtypes=[W.HWND,W.DWORD,W.BYTE,W.DWORD]
        self.u.GetForegroundWindow.restype=W.HWND
        self.u.MonitorFromWindow.argtypes=[W.HWND,W.DWORD]
        self.u.MonitorFromWindow.restype=W.HANDLE
        self.u.GetMonitorInfoW.argtypes=[W.HANDLE,C.c_void_p]
        self.window.update_idletasks()
        self.hwnd=self.u.GetParent(self.window.winfo_id()) or self.window.winfo_id()
        style=self.u.GetWindowLongPtrW(self.hwnd,-20)
        self.u.SetWindowLongPtrW(self.hwnd,-20,style|0x08000000|0x80|0x20|0x80000)
        self.u.SetLayeredWindowAttributes(self.hwnd,0,242,2)
        self.u.SetWindowLongPtrW(self.hwnd,-8,0)
        self.timer=None

    def show(self,payload,hold_seconds=5.0,fade_seconds=1.0,preview=None):
        title,detail,color,_duration=payload
        if self.timer:
            self.parent.after_cancel(self.timer)
            self.timer=None
        self.window.configure(bg=color)
        self.content.configure(bg=color)
        self.title.configure(text=title,bg=color)
        self.detail.configure(text=detail,bg=color)
        self.preview.pack_forget()
        self.preview_image=None
        if preview is not None:
            self.preview_image=ImageTk.PhotoImage(preview,master=self.window)
            self.preview.configure(image=self.preview_image,bg=color)
            self.preview.pack(side='right',padx=(0,12),pady=12)
        class Info(C.Structure):
            _fields_=[('size',W.DWORD),('monitor',W.RECT),('work',W.RECT),('flags',W.DWORD)]
        info=Info()
        info.size=C.sizeof(info)
        handle=self.u.MonitorFromWindow(self.u.GetForegroundWindow(),2)
        if not self.u.GetMonitorInfoW(handle,C.byref(info)):
            return
        width,height=(660,204) if preview is not None else (460,116)
        self.detail.configure(wraplength=285 if preview is not None else 420)
        x,y=info.monitor.right-width-24,info.monitor.bottom-height-100
        self.window.geometry(f'{width}x{height}+{max(0,x)}+{max(0,y)}')
        self.window.deiconify()
        self.u.SetLayeredWindowAttributes(self.hwnd,0,242,2)
        self.u.SetWindowPos(self.hwnd,W.HWND(-1),x,y,width,height,0x0010|0x0040)
        def fade(start=None):
            start=time.monotonic() if start is None else start
            elapsed=time.monotonic()-start
            if fade_seconds<=0 or elapsed>=fade_seconds:
                self.hide()
                return
            alpha=max(0,round(242*(1-elapsed/fade_seconds)))
            self.u.SetLayeredWindowAttributes(self.hwnd,0,alpha,2)
            self.timer=self.parent.after(30,lambda:fade(start))
        self.timer=self.parent.after(max(0,round(hold_seconds*1000)),fade)

    def hide(self):
        self.window.withdraw()
        self.timer=None


def parse_location(output):
    match = RESULT_RE.search(output)
    if not match:
        raise ValueError('위치를 찾지 못했습니다. 캡처는 보관됩니다.')
    return dict(zip(('map', 'group', 'floor', 'lat', 'lng', 'zoom', 'score', 'search_ms'),
                    [int(v) for v in match.groups()[:3]] + [float(v) for v in match.groups()[3:]]))


def recognize_brightness(input_path, dark_factor=.6, notify=lambda text:None, area=None, single_factor=None, scale_mode=None):
    if not math.isfinite(dark_factor) or not .01<=dark_factor<=1:
        raise ValueError('인식 밝기는 1~100%로 설정하세요.')
    attempts=[]
    factors=[1.0] if dark_factor==1 else [1.0,dark_factor]
    if single_factor is not None:
        if not math.isfinite(single_factor) or not .01<=single_factor<=1:
            raise ValueError('잘못된 인식 밝기입니다.')
        factors=[single_factor]
    for factor in factors:
        path=input_path
        if factor!=1:
            path=input_path.with_name('frame-dark.png')
            with Image.open(input_path) as source:
                ImageEnhance.Brightness(source.convert('RGB')).enhance(factor).save(path,format='PNG',compress_level=1)
            notify(f'원본 인식 실패 · 밝기 {factor*100:g}%로 재시도 중')
        attempt={'brightness_factor':factor,'search_area':area}
        try:
            command=[str(EXE),'--minimap',str(path)]
            if area: command.extend(str(area[key]) for key in ('map','left','top','right','bottom'))
            if area and 'zoom' in area:
                command.extend(str(area[key]) for key in ('group','floor','zoom'))
            if scale_mode:command.append('--scale-'+scale_mode)
            process=subprocess.run(command,cwd=EXE.parent,
                capture_output=True,text=True,encoding='utf8',errors='replace',timeout=120,
                creationflags=subprocess.CREATE_NO_WINDOW)
            attempt.update(exit_code=process.returncode,output=process.stdout,stderr=process.stderr)
            if process.returncode!=0:
                raise RuntimeError('위치 후보를 찾지 못했습니다.')
            location=parse_location(process.stdout)
            attempts.append(attempt)
            return {'status':'located','location':location,'brightness_used':factor,
                    'recognition_attempts':attempts,'exit_code':0,'output':process.stdout,'stderr':process.stderr}
        except (RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
            attempt['error']=str(exc)
            attempts.append(attempt)
    return {'status':'failed','recognition_attempts':attempts,
            'error':'위치 인식 실패 — 밝기별 시도 기록과 캡처를 보관했습니다.'}


def previous_area(file):
    """Only earlier confirmed captures supply a search region, never a result."""
    try: captured=datetime.strptime(file.name[:22],'%Y%m%d_%H%M%S_%f')
    except ValueError: return None
    for other in sorted(file.parent.glob('*_KST_*.json'),reverse=True):
        if other.stem>=file.stem: continue
        try:
            age=(captured-datetime.strptime(other.name[:22],'%Y%m%d_%H%M%S_%f')).total_seconds()
            if age>1800: break
            record=json.loads(other.read_text(encoding='utf8'))
            if record.get('registration',{}).get('status')!='marked': continue
            loc=record['location']; x,y=float(loc['lng']),float(loc['lat'])
            if not math.isfinite(x) or not math.isfinite(y): continue
            area=dict(map=int(loc['map']),left=x-500,top=y-500,right=x+500,bottom=y+500)
            zoom=float(loc.get('zoom',0))
            if math.isfinite(zoom) and .5<=zoom<=5:
                area.update(group=int(loc.get('group',0)),floor=int(loc.get('floor',0)),zoom=zoom)
            return area
        except (ValueError,TypeError,KeyError,OSError): continue
    return None


def big_map_marker(frame):
    """Read the cyan player arrow; never substitute the map's screen center."""
    if isinstance(frame,Path):
        with Image.open(frame) as image:return big_map_marker(image)
    width,height=frame.size
    scale=720/height
    rgb=cv2.resize(np.asarray(frame.convert('RGB')),(round(width*scale),720))
    red,green,blue=cv2.split(rgb)
    mask=((blue>150)&(green>150)&(red<np.minimum(blue,green)*.25)&
          (np.abs(blue.astype(float)-green.astype(float))<30)).astype('uint8')*255
    mask=cv2.erode(mask,np.ones((3,3),np.uint8))
    contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    candidates=[]
    cursor_candidates=[]
    # The gamepad cursor is a white ring around the cyan player arrow.
    # Look for the pair anywhere on the map and keep the arrow as the anchor.
    white=(rgb.min(axis=2)>=212)&((rgb.max(axis=2)-rgb.min(axis=2))<34)
    angles=np.arange(24)*2*np.pi/24
    radii=np.arange(13,23)
    ring_x=np.rint(np.cos(angles[:,None])*radii).astype(int)
    ring_y=np.rint(np.sin(angles[:,None])*radii).astype(int)
    for contour in contours:
        x,y,w,h=cv2.boundingRect(contour)
        area=cv2.contourArea(contour)
        if x<rgb.shape[1]*.15 and y<240:continue
        if not (12<=w<=38 and 12<=h<=38 and 75<=area<=600):continue
        polygon=cv2.approxPolyDP(contour,.06*cv2.arcLength(contour,True),True)
        (cx,cy),_=cv2.minEnclosingCircle(contour)
        point=(cx/scale,cy/scale)
        if 15<=w and 15<=h and 100<=area and len(polygon) in (3,4):candidates.append(point)
        center_x,center_y=round(cx),round(cy)
        if not (len(polygon) in (3,4) and 25<=center_x<rgb.shape[1]-25 and 25<=center_y<695):continue
        if any(np.count_nonzero(white[center_y+dy+ring_y,center_x+dx+ring_x].any(axis=1))>=20
               for dx in (-3,0,3) for dy in (-3,0,3)):
            cursor_candidates.append(point)
    # Reuse the native recognizer's zoom-bar asset to detect maps without a visible player.
    template=cv2.imread(str(ROOT/'upstream-genshin-overlay/zoombar_template.png'),0)
    score=0.0
    if template is not None:
        gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)[216:504,:round(rgb.shape[1]*.15)]
        for factor in (.30,.33,.35,.38,.40):
            small=cv2.resize(template,None,fx=factor,fy=factor)
            if gray.shape[1]>=small.shape[1]:
                score=max(score,float(cv2.minMaxLoc(cv2.matchTemplate(gray,small,cv2.TM_CCOEFF_NORMED))[1]))
    edges=cv2.Canny(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)[180:540,:min(110,rgb.shape[1])],25,70)
    lines=cv2.HoughLinesP(edges,1,np.pi/180,40,minLineLength=90,maxLineGap=8)
    track=lines is not None and any(20<=int(a)<=100 and abs(int(a)-int(c))<=1 and abs(int(b)-int(d))>=90 for a,b,c,d in lines[:,0])
    anchors=cursor_candidates or candidates
    if track and score<.65 and not cursor_candidates:
        # A straight edge in gameplay can look like the zoom track. Require
        # a circular minimap rim with the cyan arrow in its center to veto it.
        if any(minimap_box(frame,ui,require_circle=True) is not None for ui in ('pc','controller')):
            return {'is_map':False,'arrow':None,'arrow_candidates':0,'zoom_bar_score':score}
    return {'is_map':score>=.65 or bool(track) or bool(cursor_candidates),
            'arrow':anchors[0] if len(anchors)==1 else None,
            'arrow_candidates':len(anchors),'zoom_bar_score':score}


@lru_cache(maxsize=2)
def overlay_templates(minimap):
    # These sizes are measured after normalizing the frame height, so both
    # window resolution and changes in the game's map zoom are supported.
    sizes=range(10,37) if minimap else range(8,29)
    if not MAP_OVERLAY_TEMPLATES.is_file():return ()
    templates=[]
    with np.load(MAP_OVERLAY_TEMPLATES,allow_pickle=False) as atlas:
        for name in atlas.files:
            if name.startswith('attach_'):continue
            image=atlas[name]
            height,width=image.shape[:2]
            # A body with a printed attachment can exceed the normal pin's box.
            lengths=range(sizes.start,sizes.stop+(12 if minimap else 9)) if '__' in name else sizes
            for size in lengths:
                scaled=cv2.resize(image,(max(3,round(size*width/max(width,height))),
                                      max(3,round(size*height/max(width,height)))),interpolation=cv2.INTER_AREA)
                color,alpha=scaled[:,:,:3],scaled[:,:,3]
                opaque=alpha>=180
                if np.count_nonzero(opaque)<14:continue
                weight=alpha.astype(np.float32)/255
                gray=cv2.cvtColor(color,cv2.COLOR_RGB2GRAY)
                appearance=np.uint8(gray*weight+104*(1-weight))
                if np.std(appearance)>=14:
                    support=np.uint8(opaque) if np.std(gray[opaque])>=14 else None
                    templates.append((name,gray if support is not None else appearance,support,
                                      opaque,color[opaque].astype(np.float32),np.uint8(alpha>=32)*255))
    return tuple(templates)


@lru_cache(maxsize=1)
def overlay_attachments():
    if not MAP_OVERLAY_TEMPLATES.is_file():return ()
    shapes=[]
    with np.load(MAP_OVERLAY_TEMPLATES,allow_pickle=False) as atlas:
        for name in ('attach_upper','attach_lower','attach_layer_dark','attach_layer_blue'):
            if name not in atlas:continue
            image=atlas[name]
            h,w=image.shape[:2]
            arrow=name in ('attach_upper','attach_lower')
            for size in range(4,29):
                glyph=cv2.resize(image,(max(3,round(size*w/max(w,h))),max(3,round(size*h/max(w,h)))),interpolation=cv2.INTER_AREA)
                color,alpha=glyph[:,:,:3],glyph[:,:,3]
                painted=alpha>=128
                if np.count_nonzero(painted)<7:continue
                pattern=np.uint8(painted)*255 if arrow else cv2.cvtColor(color,cv2.COLOR_RGB2GRAY)
                if np.std(pattern if arrow else pattern[painted])<15:continue
                shapes.append((name,size,pattern,painted,color[painted].astype(np.float32),np.uint8(alpha>=48)*255))
    return tuple(shapes)


def mark_attached_overlays(work,gray,white,mask,x,y,w,h):
    """Find attached glyphs only inside the expected offsets of a matched body."""
    span=max(w,h)
    offsets={
        'attach_upper':(x+w*.31,y-span*.40,x+w*.69,y-span*.04),
        'attach_lower':(x+w*.31,y+h+span*.04,x+w*.69,y+h+span*.40),
        'attach_layer':(x+w*.76,y+h*.55,x+w*1.30,y+h*1.20),
    }
    best={}
    for name,size,pattern,painted,colors,shape in overlay_attachments():
        if not span*.32<=size<=span*.85:continue
        family='attach_layer' if name.startswith('attach_layer') else name
        arrow=family!='attach_layer'
        px,py,qx,qy=offsets[family]
        th,tw=pattern.shape
        left=max(0,math.ceil(px-tw/2));right=min(work.shape[1]-tw,math.floor(qx-tw/2))
        top=max(0,math.ceil(py-th/2));bottom=min(work.shape[0]-th,math.floor(qy-th/2))
        if top>bottom or left>right:continue
        region=(white if arrow else gray)[top:bottom+th,left:right+tw]
        scores=cv2.matchTemplate(region,pattern,cv2.TM_CCOEFF_NORMED,mask=None if arrow else np.uint8(painted))
        scores[~np.isfinite(scores)]=-1
        threshold=max(.80 if arrow else .84,best.get(family,(-1,))[0])
        for dy,dx in zip(*np.where(scores>threshold)):
            score=float(scores[dy,dx]);cx,cy=left+int(dx),top+int(dy)
            if score<=best.get(family,(-1,))[0]:continue
            if not arrow and np.mean(np.abs(work[cy:cy+th,cx:cx+tw][painted]-colors))>25:continue
            best[family]=(score,cx,cy,shape)
    for _,cx,cy,shape in best.values():
        th,tw=shape.shape
        mask[cy:cy+th,cx:cx+tw] |= shape
    attachments=[name.removeprefix('attach_') for name in best]
    # Search the blue text balloon only above an already matched map marker.
    # Its width varies with the UI language, while height follows the marker.
    left=max(0,math.floor(x+w/2-span*4))
    right=min(work.shape[1],math.ceil(x+w/2+span*4))
    top=max(0,math.floor(y-span*1.6))
    bottom=min(work.shape[0],math.floor(y-span*.18))
    area=work[top:bottom,left:right]
    if area.size:
        hsv=cv2.cvtColor(area,cv2.COLOR_RGB2HSV)
        blue=cv2.inRange(hsv,(94,120,155),(114,255,255))
        joined=cv2.morphologyEx(blue,cv2.MORPH_CLOSE,np.ones((3,5),np.uint8))
        contours,_=cv2.findContours(joined,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            bx,by,bw,bh=cv2.boundingRect(contour)
            if not (span*1.2<=bw<=span*8 and span*.25<=bh<=span*1.5 and bw>=bh*2):continue
            if abs(left+bx+bw/2-(x+w/2))>span or y-(top+by+bh)>span*.85:continue
            rectangle=joined[by:by+bh,bx:bx+bw]
            pixels=work[top+by:top+by+bh,left+bx:left+bx+bw]
            text=(pixels.min(axis=2)>=160)&(pixels.max(axis=2)-pixels.min(axis=2)<90)
            if np.mean(rectangle>0)<.68 or np.mean(text)<.012:continue
            mask[top+by:top+by+bh,left+bx:left+bx+bw]=255
            attachments.append('awaiting_acceptance')
            break
    return attachments


def overlay_ring_mask(image):
    hsv=cv2.cvtColor(image,cv2.COLOR_RGB2HSV)
    mask=np.zeros(hsv.shape[:2],np.uint8)
    colors={'yellow':((15,120,150),(38,255,255)), 'blue':((91,100,140),(119,255,255))}
    circles=[]
    height,width=mask.shape
    angles=np.arange(72)*2*np.pi/72
    offsets=np.array([-8,-6,-4,-2,-1,0,1,2,4,6,8])
    red,green,blue=cv2.split(image.astype(np.float32))
    signals={'yellow':np.minimum(red,green*1.25)-blue,'blue':blue-red+.15*(green-red)}
    cosines=np.cos(angles[:,None]);sines=np.sin(angles[:,None])
    for name,(lower,upper) in colors.items():
        chroma=cv2.inRange(hsv,lower,upper)
        edges=cv2.morphologyEx(chroma,cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))
        if cv2.countNonZero(edges)<65:continue
        signal=signals[name]
        found=[]
        for channel,votes in ((chroma,18),(np.uint8(np.clip(signal,0,255)),32)):
            candidates=cv2.HoughCircles(channel,cv2.HOUGH_GRADIENT,1.25,35,param1=90,param2=votes,
                                        minRadius=15,maxRadius=int(min(height,width)*1.25))
            if candidates is not None:found.extend(candidates[0][:40])
        expanded=cv2.dilate(edges,np.ones((5,5),np.uint8))
        accepted=[]
        for x,y,radius in found:
            dx=cosines*(radius+offsets)
            dy=sines*(radius+offsets)
            xx,yy=np.int32(np.rint(x+dx)),np.int32(np.rint(y+dy))
            inside=(xx>=0)&(xx<width)&(yy>=0)&(yy<height)
            visible=inside.all(axis=1)
            if np.count_nonzero(visible)<24:continue
            rows,cols=yy[visible],xx[visible]
            values=signal[rows,cols]
            center=values[:,3:8]
            peak=np.argmax(center,axis=1)+3
            inner,outer=values[:,:3].mean(axis=1),values[:,8:].mean(axis=1)
            on_color=chroma[rows,cols][np.arange(len(peak)),peak]>0
            ridge=(center.max(axis=1)-np.maximum(inner,outer)>=14)&on_color
            edge=(edges[rows,cols][:,3:8]>0).any(axis=1)
            # The two-sided ridge accepts dashes. A continuous blue tint may instead
            # have a one-sided step at its perimeter, especially over the sea.
            solid_blue=name=='blue' and edge.mean()>=.79 and np.mean(inner-outer>=8)>=.52
            if ridge.mean()<.46 and not solid_blue:continue
            if any(math.hypot(x-cx,y-cy)<8 and abs(radius-cr)<8 for cx,cy,cr in accepted):continue
            accepted.append((x,y,radius))
            outline=np.zeros_like(mask)
            cv2.circle(outline,(round(x),round(y)),round(radius),255,7)
            mask |= cv2.bitwise_and(outline,expanded)
            circles.append(name)
    return mask,circles


def normalize_map_overlays(rgb,minimap):
    """Remove matched glyphs and range outlines from a temporary recognition image."""
    height,width=rgb.shape[:2]
    if min(height,width)<32:return rgb,{}
    target_height=208 if minimap else 400
    work=cv2.resize(rgb,(round(width*target_height/height),target_height),interpolation=cv2.INTER_AREA)
    gray=cv2.cvtColor(work,cv2.COLOR_RGB2GRAY)
    mask,ranges=overlay_ring_mask(work)
    hits=[]
    for name,template,support,opaque,colors,shape in overlay_templates(minimap):
        h,w=template.shape
        if h>=gray.shape[0] or w>=gray.shape[1]:continue
        # Very small glyphs provide fewer independent pixels and are easier
        # to confuse with terrain after checking several zoom levels.
        min_score,color_error=(.93,22) if min(h,w)<12 else (.88,28)
        cyan_meeting=name.startswith('InGame_Meeting_Point_Cyan') and '__' not in name and min(h,w)>=12
        if cyan_meeting:min_score,color_error=.85,18
        scores=cv2.matchTemplate(gray,template,cv2.TM_CCOEFF_NORMED,mask=support)
        scores[~np.isfinite(scores)]=-1
        peaks=(scores>=min_score)&(scores==cv2.dilate(scores,np.ones((3,3),np.uint8)))
        yy,xx=np.where(peaks)
        ranked=sorted(zip(yy,xx),key=lambda p:float(scores[p]),reverse=True)[:20]
        for y,x in ranked:
            patch=work[y:y+h,x:x+w][opaque].astype(np.float32)
            if cyan_meeting:
                # The fill is visible in both map states even when compression
                # reduces how closely their inner spiral matches.
                if np.mean((patch[:,2]-patch[:,0]>34)&(patch[:,1]-patch[:,0]>12))<.85:continue
            error=float(np.mean(np.abs(patch-colors)))
            if error<=color_error:
                # Rank overlapping matches with both shape and color evidence.
                # A bare pin can correlate well with the shared body alone.
                hits.append((float(scores[y,x])-error/255,int(x),int(y),name,shape))
    selected=[]
    markers=[]
    variants=[]
    white=np.uint8((work.min(axis=2)>=174)&(work.max(axis=2)-work.min(axis=2)<45))*255
    for score,x,y,name,shape in sorted(hits,key=lambda hit:hit[0],reverse=True):
        h,w=shape.shape
        center=(x+w/2,y+h/2)
        if any(abs(center[0]-cx)<max(w,sw)*.42 and abs(center[1]-cy)<max(h,sh)*.42
               for cx,cy,sw,sh in selected):continue
        selected.append((*center,w,h))
        body,separator,variant=name.partition('__')
        markers.append(body)
        mask[y:y+h,x:x+w] |= shape
        attachments=variant.split('_') if separator else []
        attachments+=mark_attached_overlays(work,gray,white,mask,x,y,w,h)
        attachments=list(dict.fromkeys(attachments))
        if attachments:variants.append({'body':body,'attachments':attachments})
    usable_pixels=mask.size
    if minimap:
        # The native matcher already ignores the HUD outside its terrain ring.
        usable=np.zeros_like(mask)
        middle=(mask.shape[1]//2,mask.shape[0]//2)
        cv2.circle(usable,middle,round(mask.shape[0]*.415),255,cv2.FILLED)
        cv2.circle(usable,middle,round(mask.shape[0]*.14),0,cv2.FILLED)
        mask &= usable
        usable_pixels=cv2.countNonZero(usable)
    mask=cv2.dilate(mask,np.ones((3,3),np.uint8))
    if minimap:mask &= usable
    masked=cv2.countNonZero(mask)
    if not masked or masked>usable_pixels*(.32 if minimap else .10):return rgb,{}
    mask=cv2.resize(mask,(width,height),interpolation=cv2.INTER_NEAREST)
    cleaned=cv2.inpaint(rgb,mask,3,cv2.INPAINT_TELEA)
    return cleaned,{'markers':markers,'ranges':ranges,'marker_variants':variants,'masked_pixels':int(cv2.countNonZero(mask))}


def recognize_big_map(input_path,marker,dark_factor,notify=lambda text:None,low_resource=False):
    point=marker['arrow']
    result={'status':'failed','recognition_mode':'map','map_marker':marker,'recognition_attempts':[]}
    if point is None:
        result['error']='큰 지도에서 플레이어 화살표를 하나로 확인하지 못했습니다. 플레이어 표시가 보이도록 지도를 두세요.'
        return result
    with Image.open(input_path) as source:rgb=np.asarray(source.convert('RGB')).copy()
    x,y=point;radius=max(20,round(rgb.shape[0]*.1))
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    local=gray[max(0,int(y)-radius):min(gray.shape[0],int(y)+radius),max(0,int(x)-radius):min(gray.shape[1],int(x)+radius)]
    low,high=np.percentile(local,(15,85))
    active=gray>=float(np.percentile(local,80))*.7 if high-low>=24 else None

    def variants():
        yield 'active-layer' if active is not None else 'full-map',rgb if active is None else np.where(active[...,None],rgb,0).astype('uint8'),rgb.shape[1]
        # Intermediate widths complement the native 1920/960/480 pyramid.
        yield 'scale-medium',rgb,min(1440,round(rgb.shape[1]*.80))
        cleaned,overlays=normalize_map_overlays(rgb,minimap=False)
        if overlays:result['map_overlays']=overlays
        yield 'scale-wide',cleaned if overlays else rgb,min(720,round(rgb.shape[1]*.55))

    for number,(name,pixels,width) in enumerate(variants(),1):
        scale=width/rgb.shape[1]
        if width<1:break
        if scale!=1:
            pixels=cv2.resize(pixels,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
        # Pixel centres must follow the same transform as the map image.
        px,py=point if scale==1 else tuple((v+.5)*scale-.5 for v in point)
        notify(f'{number}/3 · 전체 지도 · {width}px 폭으로 검색')
        prepared=input_path.with_name('big-map-match.png')
        Image.fromarray(pixels).save(prepared,compress_level=1)
        attempt={'mode':'map','variant':name,'player_pixel':point,'attempt_number':number,
                 'scale_factor':scale,'query_width':width,'query_pixel':[px,py]}
        try:
            command=[str(EXE),'--locate',str(prepared),str(px),str(py)]
            if low_resource:command.append('--low-resource')
            run=subprocess.run(command,cwd=EXE.parent,
                capture_output=True,text=True,encoding='utf8',errors='replace',timeout=120,creationflags=subprocess.CREATE_NO_WINDOW)
            attempt.update(exit_code=run.returncode,output=run.stdout,stderr=run.stderr)
            match=re.search(r'map (\d+), group (\d+), floor (\d+)\)\s+lat ([\d.-]+)\s+lng ([\d.-]+)\s+units/px ([\d.eE+-]+)\s+inliers (\d+)',run.stdout)
            if run.returncode or not match or int(match[7])<20:raise ValueError('큰 지도 지형 매칭 근거가 부족합니다.')
            location=dict(zip(('map','group','floor','lat','lng','units_per_pixel','inliers'),
                [int(match[i]) for i in (1,2,3)]+[float(match[i]) for i in (4,5,6)]+[int(match[7])]))
            location['units_per_pixel']*=scale
            result['recognition_attempts'].append(attempt)
            result.update(status='located',location=location,recognition_ui_used='map',output=run.stdout,exit_code=0)
            return result
        except (ValueError,subprocess.TimeoutExpired) as exc:attempt['error']=str(exc)
        result['recognition_attempts'].append(attempt)
    result['error']='큰 지도 위치 인식 실패 — 캡처와 시도 기록을 보관했습니다.'
    return result


@lru_cache(maxsize=1)
def minimap_engine():
    from minimap_model import hd_predict
    return hd_predict, hd_predict.load()


def verify_minimap(pic, file, trace):
    folder = EXE.parent / 'map_data'
    grid = next(row.split('\t') for row in (folder/'manifest.tsv').read_text(encoding='utf8').splitlines()
                if row.startswith('grid\t2\t'))
    tiles = (folder/grid[-1]).resolve()
    if not tiles.is_relative_to(folder.resolve()) or int(grid[4]) != 256:
        raise ValueError('지원하지 않는 지도 격자')
    origin = tuple(map(int, grid[5:7]))
    engine, model = minimap_engine()
    # Only this known pair of tile versions shares the measured vertical offset.
    previous = None
    if tiles.name == '2_bd70cde160dbd523926208d9fa8961a1' and origin == (24207, 16411):
        previous = (tiles.parent/'2_eea752b746ae1f2e0c1988a574f2b7b0', (24207, 8915))
    return engine.locate_surface(pic, model, tiles, origin, previous,
                                 lambda: previous_area(file), trace=trace)


def recognize_layouts(file,input_path,dark_factor=.6,notify=lambda text:None,input_lock=None,map_only=False):
    notify('0차 · 지도 종류와 조작 UI 확인')
    with input_lock if input_lock is not None else nullcontext():
        recognition_input(file,input_path,'raw')
    if map_only:
        minimap_engine.cache_clear()
    marker=big_map_marker(input_path)
    # Bright water can produce several false cursor candidates. Allow a verified
    # minimap to resolve that ambiguity, but never guess a missing full-map arrow.
    if marker['is_map'] and (map_only or marker.get('arrow') is not None or marker.get('zoom_bar_score',0)>=.65):
        return recognize_big_map(input_path,marker,dark_factor,notify,low_resource=map_only)
    if map_only:
        return {'status':'failed','recognition_mode':'map','map_marker':marker,'recognition_attempts':[],
                'error':'저사양 모드: 전체 지도를 열고 플레이어 표시가 보이도록 캡처하세요.'}

    with Image.open(input_path) as original:frame=original.convert('RGB')
    ratio=frame.height/1080
    defaults={'pc':(64,21,272,229),'controller':(123,51,291,219)}
    fixed=[]
    for ui,(x,y,width) in (('pc',(64,21,208)),('controller',(123,51,168))):
        x,y,width=[round(q*ratio) for q in (x,y,width)]
        cx,cy=x+width//2,y+width//2
        r=max(2,round(6*ratio))
        red,green,blue=cv2.split(np.asarray(frame.crop((cx-r,cy-r,cx+r,cy+r))))
        cyan=(red<.4*np.minimum(green,blue))&(green>110)&(blue>110)
        if np.mean(cyan)>.48:fixed.append(ui)
    trace={}
    if len(fixed)==1 and frame.height>=720:
        ui=fixed[0]
        x,y,width=[round(q*ratio) for q in ((64,21,208) if ui=='pc' else (123,51,168))]
        started=time.perf_counter()
        notify('미니맵 · 지상 및 지하 지형 확인')
        try:
            pic=cv2.cvtColor(np.asarray(frame.crop((x,y,x+width,y+width))),cv2.COLOR_RGB2BGR)
            loc=verify_minimap(pic,file,trace)
        except Exception as exc:
            # Missing assets or a damaged cache must not stop the native search.
            trace={'fallback_error':type(exc).__name__}
            loc=None
        trace['elapsed_ms']=round((time.perf_counter()-started)*1000,2)
        if loc is not None:
            loc['search_ms']=trace['elapsed_ms']
            marker.update(is_map=False,ui=ui,minimap_box=(x,y,x+width,y+width),anchor='player')
            return dict(status='located',location=loc,recognition_mode='minimap',recognition_ui_used=ui,
                        map_marker=marker,minimap_search=trace,brightness_used=1.,exit_code=0,
                        recognition_attempts=[dict(scale_mode='terrain',ui=ui,attempt_number=1,exit_code=0)])
    if marker['is_map']:
        return recognize_big_map(input_path,marker,dark_factor,notify)
    if len(fixed)==1:
        ui=fixed[0]
        box=tuple(round(v*ratio) for v in defaults[ui])
        anchor='player'
    else:
        choices=[]
        for ui,rect in defaults.items():
            expected=tuple(round(v*ratio) for v in rect)
            box=minimap_box(frame,ui,require_circle=True)
            if box:
                choices.append((sum((a-b)**2 for a,b in zip(box,expected)),ui,box))
        if choices:
            _,ui,box=min(choices)
            anchor='rim'
        else:
            ui='pc'
            box=tuple(round(v*ratio) for v in defaults[ui])
            anchor='fallback'
    marker.update(ui=ui,minimap_box=box,anchor=anchor)
    left,top,side=(math.floor(v*ratio+.5) for v in (64,21,208))
    if side<1:raise ValueError('미니맵을 읽기에는 화면이 너무 작습니다.')
    default_pc=tuple(round(v*ratio) for v in defaults['pc'])
    if box!=default_pc:
        mini=frame.crop(box).resize((side,side),Image.Resampling.LANCZOS)
        frame=Image.new('RGB',frame.size)
        frame.paste(mini,(left,top))
        frame.save(input_path,compress_level=1)
    area=previous_area(file)
    attempts=[]
    if trace.get('floor_hint'):
        notify('미니맵 · 지하층 후보 재확인')
        retry=recognize_brightness(input_path,1,area=trace['floor_hint'],scale_mode='base')
        attempts.extend(retry['recognition_attempts'])
        if retry['status']=='located':
            retry.update(recognition_mode='minimap',recognition_ui_used=ui,map_marker=marker,minimap_search=trace)
            return retry
    overlays=None
    path=input_path
    for number,mode,zooms in [(1,'base',None),(2,'double',[2.0,2.25]),(3,'intermediate',[1.5,2.5,3.25])]:
        if number==2:
            mini=np.asarray(frame.crop((left,top,left+side,top+side)))
            cleaned,overlays=normalize_map_overlays(mini,minimap=True)
            if overlays:
                frame.paste(Image.fromarray(cleaned),(left,top))
                path=input_path.with_name('minimap-overlays.png')
                frame.save(path,compress_level=1)
                mode,zooms='standard',[1.0,2.0,2.25,3.0]
        label='기본 지형 검색' if zooms is None else ' · '.join(f'{z:g}배' for z in zooms)
        notify(f'{number}/3 · 미니맵 · '+('키보드' if ui=='pc' else '패드')+' · '+label)
        result=recognize_brightness(path,1,area=area,scale_mode=mode)
        for attempt in result['recognition_attempts']:
            attempt.update(ui=ui,attempt_number=number,scale_mode=mode,zooms=zooms)
            if overlays:attempt['overlays']=overlays
            attempts.append(attempt)
        if result['status']=='located':break
    result.update(recognition_attempts=attempts,recognition_ui_used=ui,recognition_mode='minimap',map_marker=marker,minimap_search=trace)
    if result['status']=='failed':result['error']='미니맵 위치 인식 실패 — 축척별 검색 기록과 캡처를 보관했습니다.'
    return result


def filename(kind):
    stamp = datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y%m%d_%H%M%S_%f')
    return f'{stamp}_KST_{kind}_{uuid.uuid4().hex[:8]}.png'


def atomic_json(path, content):
    temp = path.with_suffix('.json.tmp')
    temp.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding='utf8')
    os.replace(temp, path)


def capture_metadata(file):
    path = file.with_suffix('.json')
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else {'capture':file.name,'status':'pending'}


def binding_map(bindings):
    if set(bindings)!=set(KIND_NAMES) or any(v not in KEY_OPTIONS for v in bindings.values()):
        raise ValueError('지원되는 단일 키를 종류별로 선택하세요.')
    if len(set(bindings.values()))!=3:
        raise ValueError('세 종류에 서로 다른 키를 지정하세요.')
    return {KEY_OPTIONS[key]:(kind,KIND_NAMES[kind]) for kind,key in bindings.items()}


def delete_capture_images(file):
    root=file.parent.resolve()
    paths=[file,root/'archive'/(file.stem+'.overview.jpg'),root/'archive'/(file.stem+'.minimap.png')]
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('캡처 폴더 밖의 파일은 삭제하지 않습니다.')
    # A tombstone retains any assigned ID; deleting a row must not consume a
    # different marker if an old worker entry is encountered after restart.
    record=capture_metadata(file)
    if record.get('queue_state')!='deleted':
        record['queue_state']='deleted'
        atomic_json(file.with_suffix('.json'),record)
    for path in paths:
        path.unlink(missing_ok=True)


def archive_capture(file):
    """Verify both replacements and commit metadata before removing the full PNG."""
    directory = file.parent.resolve()
    if file.is_symlink() or file.resolve().parent != directory:
        raise ValueError('원본 경로가 캡처 폴더 밖입니다.')
    target = directory / 'archive'
    if target.is_symlink():
        raise ValueError('보관 폴더가 외부 경로를 가리킵니다.')
    target.mkdir(exist_ok=True)
    preview = target / (file.stem+'.overview.jpg')
    minimap = target / (file.stem+'.minimap.png')
    if any(p.is_symlink() for p in (preview,minimap,file.with_suffix('.json'))):
        raise ValueError('보관 파일의 심볼릭 링크는 지원하지 않습니다.')
    modified = file.stat().st_mtime
    metadata=capture_metadata(file)
    with Image.open(file) as source:
        source = source.convert('RGB')
        width,height = source.size
        is_map=metadata.get('recognition_mode')=='map' or big_map_marker(source)['is_map']
        if is_map:
            region=source.copy()
            region.thumbnail((1280,720),Image.Resampling.LANCZOS)
            box=(0,0,region.width,region.height)
            stored_size=list(region.size)
        else:
            box = (0,0,min(width,round(height*384/1080)),min(height,round(height*300/1080)))
            if metadata.get('capture_info', {}).get('target') == 'window-client':
                box = (0, 0, min(width, round(height*480/720)), min(height, round(height*216/720)))
            region = source.crop(box)
            stored_size=[width,height]
        small = source.copy()
        small.thumbnail((960,540),Image.Resampling.LANCZOS)
        for dest,image,fmt,options in ((preview,small,'JPEG',{'quality':80,'optimize':True}),
                                       (minimap,region,'PNG',{'compress_level':6})):
            temp = dest.with_suffix(dest.suffix+'.tmp')
            image.save(temp,format=fmt,**options)
            with Image.open(temp) as check:
                check.load()
                if check.size != image.size:
                    raise ValueError('보관 이미지 크기 검증 실패')
                if fmt=='PNG' and ImageChops.difference(check.convert('RGB'),region).getbbox() is not None:
                    raise ValueError('미니맵 픽셀 검증 실패')
            os.replace(temp,dest)
        metadata = capture_metadata(file)
        metadata['archive'] = {'preview':preview.relative_to(directory).as_posix(),
                               'minimap':minimap.relative_to(directory).as_posix(),
                               'source_size':stored_size,'original_size':[width,height],'content':'map' if is_map else 'minimap','region_box':list(box),
                               'region_pixels_sha256':hashlib.sha256(region.tobytes()).hexdigest(),
                               'source_mtime':modified,'archived_at':datetime.now(ZoneInfo('Asia/Seoul')).isoformat()}
        atomic_json(file.with_suffix('.json'),metadata)
        # Reopen final paths, not just their temporary files, before deletion.
        with Image.open(minimap) as check:
            if hashlib.sha256(check.convert('RGB').tobytes()).hexdigest() != metadata['archive']['region_pixels_sha256']:
                raise ValueError('최종 미니맵 검증 실패')
        with Image.open(preview) as check:
            check.load()
    file.unlink()
    return metadata


def maintain_storage(directory=CAPTURES, now=None, limit=RAW_LIMIT):
    now = time.time() if now is None else now
    originals = sorted(directory.glob('*_KST_*.png'),key=lambda p:p.stat().st_mtime)
    total = sum(p.stat().st_size for p in originals)
    converted,errors = [],[]
    for file in originals:
        try:
            metadata = capture_metadata(file)
            if metadata.get('queue_state')=='deleted':
                size=file.stat().st_size
                delete_capture_images(file)
                total-=size
                continue
            finished = metadata.get('status')=='located' and (not metadata.get('register_requested') or metadata.get('registration',{}).get('status')=='marked')
            eligible = metadata.get('queue_state')=='held' or finished or now-file.stat().st_mtime>=RAW_DAYS*86400 or total>limit
            if eligible:
                size=file.stat().st_size
                archive_capture(file)
                total-=size
                converted.append(file.name)
        except Exception as exc:
            errors.append(file.name+': '+str(exc))
    return {'archived':converted,'raw_bytes':total,'errors':errors,'over_limit':total>limit}


def minimap_box(frame, ui_mode, *, require_circle=False):
    # Work at a fixed height so circle and player-arrow sizes are comparable.
    ratio = frame.height / 720
    pad = ui_mode == 'controller'
    default = (123, 51, 291, 219) if pad else (64, 21, 272, 229)
    fallback = tuple(round(v * frame.height / 1080) for v in default)
    region = frame.crop((0, 0, min(frame.width, round(480 * ratio)), min(frame.height, round(216 * ratio))))
    if region.width < 32 or region.height < 32:
        return None if require_circle else fallback
    rgb = cv2.resize(np.asarray(region.convert('RGB')), (round(region.width / ratio), 216))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    radius = 56 if pad else 69.33
    circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, 1, 14, param1=100, param2=32,
                               minRadius=round(radius*.88), maxRadius=round(radius*1.17))
    candidates = []
    for x, y, r in (() if circles is None else circles[0]):
        cx, cy = round(float(x)), round(float(y))
        if min(x-r, y-r) < 0 or x+r >= rgb.shape[1] or y+r >= rgb.shape[0]:
            continue
        red, green, blue = cv2.split(rgb[cy-5:cy+6, cx-5:cx+6])
        if np.count_nonzero((red < .4*np.minimum(green,blue)) & (green > 110) & (blue > 110)) < 10:
            continue
        half = radius if abs(r-radius) < 4 else float(r) * (radius/(radius+2))
        candidates.append(tuple(round(v*ratio) for v in (x-half,y-half,x+half,y+half)))
    if len(candidates) != 1:
        return None if require_circle else fallback
    if max(abs(a-b) for a,b in zip(candidates[0],fallback)) <= 4*ratio:
        return fallback
    return candidates[0]


def recognition_input(file, destination, ui_mode='pc'):
    if file.exists():
        shutil.copyfile(file,destination)
    else:
        metadata = capture_metadata(file)['archive']
        directory = file.parent.resolve()
        region_path = (directory/metadata['minimap']).resolve()
        if not region_path.is_relative_to(directory):
            raise ValueError('잘못된 미니맵 보관 경로')
        width,height = metadata['source_size']
        if not (0<width<=16384 and 0<height<=16384):
            raise ValueError('잘못된 원본 크기')
        with Image.open(region_path) as region:
            region = region.convert('RGB')
            if hashlib.sha256(region.tobytes()).hexdigest()!=metadata['region_pixels_sha256']:
                raise ValueError('미니맵 보관본 손상')
            frame=Image.new('RGB',(width,height))
            frame.paste(region,tuple(metadata['region_box'][:2]))
            frame.save(destination,format='PNG',compress_level=1)
    if ui_mode=='raw':return
    if ui_mode not in ('pc','controller'):
        raise ValueError('알 수 없는 UI 모드')
    with Image.open(destination) as original:
        frame = original.convert('RGB')
    scale = frame.height / 1080
    box = minimap_box(frame, ui_mode)
    default_pc = tuple(round(v*scale) for v in (64,21,272,229))
    if ui_mode == 'pc':
        if box == default_pc:
            return
        marker = big_map_marker(frame)
        # A window edge can resemble the zoom track beside a clearly located minimap.
        if marker['is_map'] and (marker['arrow_candidates'] or marker['zoom_bar_score'] >= .65):
            return
    left, top, side = (math.floor(v*scale+.5) for v in (64,21,208))
    if side < 1:
        raise ValueError('미니맵을 읽기에는 화면이 너무 작습니다.')
    output = Image.new('RGB',frame.size)
    output.paste(frame.crop(box).resize((side,side),Image.Resampling.LANCZOS),(left,top))
    output.save(destination,format='PNG',compress_level=1)


class KeyEdges:
    def __init__(self):
        self.down = set()

    def event(self, key, pressed, allowed, mapping=None, undo=False):
        mapping=KINDS if mapping is None else mapping
        if not pressed:
            self.down.discard(key)
            return None
        repeated = key in self.down
        self.down.add(key)
        if not repeated and allowed and key in mapping:
            return ('undo',mapping[key][0]) if undo else mapping[key][0]
        return None


class Windows:
    def __init__(self):
        self.u = C.WinDLL('user32', use_last_error=True)
        self.k = C.WinDLL('kernel32', use_last_error=True)
        self.u.SetProcessDpiAwarenessContext.argtypes = [C.c_void_p]
        self.u.SetProcessDpiAwarenessContext(C.c_void_p(-4))
        self.u.GetForegroundWindow.restype = W.HWND
        self.u.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
        self.u.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
        self.u.GetAsyncKeyState.argtypes = [C.c_int]
        self.u.GetAsyncKeyState.restype = C.c_short
        self.u.MonitorFromWindow.argtypes = [W.HWND, W.DWORD]
        self.u.MonitorFromWindow.restype = W.HANDLE
        self.u.GetMonitorInfoW.argtypes = [W.HANDLE, C.c_void_p]
        self.u.GetClientRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
        self.u.ClientToScreen.argtypes = [W.HWND, C.POINTER(W.POINT)]
        self.k.CreateMutexW.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
        self.k.CreateMutexW.restype = W.HANDLE
        self.mutex = self.k.CreateMutexW(None, False, 'Local\\GenshinCollectCapture')
        if C.get_last_error() == 183:
            raise RuntimeError('이미 캡처 프로그램이 실행 중입니다.')

    def game(self):
        hwnd = self.u.GetForegroundWindow()
        title, cls = C.create_unicode_buffer(256), C.create_unicode_buffer(128)
        self.u.GetWindowTextW(hwnd, title, len(title))
        self.u.GetClassNameW(hwnd, cls, len(cls))
        return hwnd if cls.value == 'UnityWndClass' and title.value in ('원신', 'Genshin Impact', '原神') else None

    def hook(self, emit, stop, ready, notify, get_bindings=lambda:KINDS):
        # Read only these three key states; do not intercept game input.
        edges = KeyEdges()
        ready.set()
        notify(('info', '준비됨 — 설정된 캡처 키를 사용하세요.'))
        previous=None
        while not stop.is_set():
            hwnd = self.game()
            control=bool(self.u.GetAsyncKeyState(0x11)&0x8000)
            modifiers = any(self.u.GetAsyncKeyState(k) & 0x8000 for k in (0x10,0x12,0x5B,0x5C))
            mapping=get_bindings()
            signature=tuple(sorted(mapping.items()))
            if signature!=previous:
                edges.down={k for k in mapping if self.u.GetAsyncKeyState(k)&0x8000}
                previous=signature
            for key in mapping:
                pressed = bool(self.u.GetAsyncKeyState(key) & 0x8000)
                if pressed and key not in edges.down:
                    notify(('info', f'입력 확인: VK={key}, 원신={bool(hwnd)}, Ctrl={control}, 기타 보조키={modifiers}'))
                kind = edges.event(key, pressed, bool(hwnd) and not modifiers,mapping,undo=control)
                if kind:
                    emit((kind, hwnd, time.monotonic()))
            stop.wait(.01)


def update_map_data(notify):
    """Stage and validate before swapping; recognition uses this same worker."""
    folder=EXE.parent/'map_data'
    backup=EXE.parent/'map_data.previous'
    # Recover a shutdown between the two directory renames.
    if backup.exists() and not folder.exists():
        backup.rename(folder)
    with tempfile.TemporaryDirectory(prefix='map-update-',dir=EXE.parent) as temp:
        stage=Path(temp)/'map_data'
        notify(('map_progress','지도 파일 준비 중…'))
        shutil.copytree(folder,stage)
        with subprocess.Popen([str(EXE),'--update-map',str(stage)],cwd=ROOT,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,
                encoding='utf8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW) as process:
            for line in process.stdout:
                notify(('map_progress','지도 업데이트: '+line.strip()))
            if process.wait()!=0:
                raise RuntimeError('지도 다운로드·검증 실패. 기존 지도를 유지합니다.')
        if not (stage/'manifest.tsv').is_file() or not (stage/'index.bin').is_file():
            raise RuntimeError('새 지도 검증 파일이 없습니다. 기존 지도를 유지합니다.')
        if backup.exists():shutil.rmtree(backup)
        folder.rename(backup)
        try:stage.rename(folder)
        except BaseException:
            backup.rename(folder)
            raise
        shutil.rmtree(backup)


class App:
    def __init__(self):
        self.win = Windows()
        CAPTURES.mkdir(exist_ok=True)
        (ROOT/'inspection').mkdir(exist_ok=True)
        self.ui = tk.Tk()
        self.ui.title(f'원신 수집품 마킹 · v{APP_VERSION}')
        self.ui.minsize(724,1)
        self.ui.resizable(True,False)
        self.messages, self.capture_jobs, self.recognize_jobs = queue.Queue(), queue.Queue(), queue.Queue()
        self.stop = threading.Event()
        self.closing = False
        self.active = set()
        self.retry_due={}
        self.lock = threading.Lock()
        self.storage_lock = threading.Lock()
        self.worker_closed=threading.Event()
        self.shutdown_sent=False
        self.processing=None
        self.map_update_pending=False
        map_folder=EXE.parent/'map_data'
        map_backup=EXE.parent/'map_data.previous'
        if map_backup.exists() and not map_folder.exists():map_backup.rename(map_folder)
        self.settings=json.loads(SETTINGS.read_text(encoding='utf8')) if SETTINGS.exists() else {
            'max_distance':20.0,'bindings':{'oculus':'0','chest':'-','mora':'='}}
        self.settings.setdefault('official_enabled',True)
        self.settings.setdefault('gamedot_enabled',False)
        self.settings.setdefault('search_basis','both')
        self.settings.setdefault('link_starts',True)
        self.settings.setdefault('recognize_starts',False)
        self.map_status={site:tk.StringVar(self.ui,value='확인 전') for site in MAP_NAMES}
        self.login_ready=threading.Event()
        if self.settings.get('onboarding_complete',False):self.login_ready.set()
        self.settings.setdefault('notification_hold',5.0)
        self.settings.setdefault('notification_fade',1.0)
        self.settings.setdefault('hdr_exposure_percent',60.0)
        self.settings.setdefault('hdr_inverse_enabled',True)
        self.settings.setdefault('low_resource_mode',False)
        self.settings.setdefault('sound_enabled',True)
        self.settings.setdefault('sound_volume',100.0)
        self.settings.setdefault('alert_volume',self.settings['sound_volume'])
        self.settings.setdefault('capture_volume',self.settings['sound_volume'])
        self.settings.setdefault('capture_delay_ms',300.0)
        self.settings.setdefault('capture_sound','shutter')
        capture_delay(self.settings)
        manifest=SOUNDS/'manifest.json'
        self.sound_bank=json.loads(manifest.read_text(encoding='utf8')) if manifest.exists() else {}
        self.keymap=binding_map(self.settings['bindings'])
        self.max_distance=float(self.settings['max_distance'])
        if not math.isfinite(self.max_distance) or self.max_distance<=0:
            raise ValueError('설정 파일의 거리 제한이 잘못됐습니다.')
        self.key_text=tk.StringVar()
        self.status=tk.StringVar(value='시작 중…')
        self.toast=StatusToast(self.ui)
        self.distance_text=tk.StringVar(value=f'{self.max_distance:g}')
        self.distance_text.trace_add('write',self.distance_changed)
        style=ttk.Style(self.ui)
        style.theme_use('clam')
        ink='#172f36';muted='#50666b';teal='#066553';bg='#ffffff'
        font=('Malgun Gothic',-15)
        self.ui.configure(bg=bg)
        style.configure('.',font=font,background=bg,foreground=ink)
        style.configure('TButton',padding=(10,5),background=bg,bordercolor='#c5d1d0',lightcolor=bg,darkcolor=bg)
        for name,color,fg,hover in [('Quiet.TButton',bg,ink,'#eff5f3'),('Primary.TButton',teal,bg,'#064e41'),
                                     ('Active.TButton',bg,teal,'#edf6f3'),('Danger.TButton','#a33625',bg,'#812311')]:
            style.configure(name,font=('Malgun Gothic',-15,'bold'),padding=(14,12),width=0,background=color,
                            foreground=fg,relief='flat',borderwidth=0,focuscolor=fg)
            style.map(name,background=[('disabled','#e9efed'),('active',hover)],foreground=[('disabled',muted)])
        style.configure('Treeview',rowheight=44,background=bg,fieldbackground=bg,borderwidth=0)
        style.configure('Treeview.Heading',font=('Malgun Gothic',-14,'bold'),padding=8,foreground=muted,background='#f3f6f6',relief='flat')
        style.map('Treeview',background=[('selected','#d6eee7')],foreground=[('selected','#124d42')])
        style.configure('TNotebook.Tab',padding=(14,12))
        style.configure('TCombobox',padding=(9,13),arrowsize=15)
        style.configure('TNotebook',borderwidth=0)
        style.map('TNotebook.Tab',background=[('selected','#e6f3ef'),('!selected','white')],foreground=[('selected','#066553')])
        style.map('TCombobox',fieldbackground=[('readonly',bg)])
        self.home=ttk.Frame(self.ui,padding=(20,6,20,6))
        self.home.pack(fill='x')
        self.home.columnconfigure(0,weight=1)
        top=ttk.Frame(self.home)
        top.grid(row=0,column=0,sticky='ew')
        self.map_enabled={site:tk.BooleanVar(self.ui,value=self.settings[site+'_enabled']) for site in MAP_NAMES}
        self.map_controls={}
        self.map_feedback={}
        ttk.Label(top,text='등록처',foreground=muted,font=('Malgun Gothic',-14)).pack(side='left',padx=(0,13))
        # Keep a standard keyboard-operable checkbox and use the same tick for both states and the picker.
        self.check_images=[]
        for checked in (False,True):
            icon=Image.new('RGBA',(88,72),(0,0,0,0))
            pen=ImageDraw.Draw(icon)
            pen.rounded_rectangle((1,1,70,70),radius=12,fill=teal if checked else 'white',
                                  outline=teal if checked else muted,width=5)
            if checked:pen.line((15,35,30,50,56,21),fill='white',width=8,joint='curve')
            self.check_images.append(ImageTk.PhotoImage(icon.resize((22,18),Image.Resampling.LANCZOS),master=self.ui))
        style.element_create('Site.indicator','image',self.check_images[0],('selected',self.check_images[1]))
        style.layout('Site.TCheckbutton',[('Checkbutton.padding',{'sticky':'nswe','children':[
            ('Checkbutton.focus',{'sticky':'nswe','children':[
                ('Site.indicator',{'side':'left'}),('Checkbutton.label',{'side':'left'})]})]})])
        style.configure('Site.TCheckbutton',font=('Malgun Gothic',-15,'bold'),padding=(0,12,3,12))
        style.map('Site.TCheckbutton',foreground=[('selected',ink),('!selected',muted)],background=[('active',bg)])
        for site,name in MAP_NAMES.items():
            variable=self.map_enabled[site]
            toggle=ttk.Checkbutton(top,text=name,style='Site.TCheckbutton',variable=variable,
                                   command=lambda s=site:self.change_site(s))
            toggle.pack(side='left')
            self.map_controls[site]=toggle
            feedback=ttk.Label(top,font=('Malgun Gothic',-13))
            feedback.pack(side='left',padx=(2,21))
            self.map_feedback[site]=feedback
        more=ttk.Button(top,text='더보기',style='Quiet.TButton')
        menu=self.map_menu=tk.Menu(more,tearoff=False)
        menu.add_command(label='등록 대기열',command=self.show_history)
        menu.add_command(label='활동 기록',command=lambda:self.show_history(1))
        menu.add_command(label='캡처 폴더',command=lambda:os.startfile(CAPTURES))
        menu.add_separator()
        menu.add_command(label='지도 업데이트',command=self.request_map_update)
        menu.add_command(label='패치노트',command=self.show_patch_notes)
        more.configure(command=lambda:menu.tk_popup(more.winfo_rootx(),more.winfo_rooty()+more.winfo_height()))
        more.pack(side='right')
        ttk.Button(top,text='설정',style='Quiet.TButton',command=self.binding_menu).pack(side='right')
        self.open_button=ttk.Button(top,text='지도 열기',style='Quiet.TButton',command=lambda:self.recognize_jobs.put('view'))
        self.open_button.pack(side='right')
        tk.Frame(self.home,bg='#dfe7e6',height=1).grid(row=1,column=0,sticky='ew')
        self.access=ttk.Frame(self.home)
        self.access.grid(row=2,column=0,sticky='ew',pady=6)
        self.access_message=ttk.Label(self.access,foreground='#714309',wraplength=430)
        self.access_message.pack(side='left')
        self.access_action=ttk.Button(self.access,style='Primary.TButton',command=self.resolve_connection)
        self.access_action.pack(side='right')
        self.recent=ttk.Frame(self.home)
        self.recent.grid(row=3,column=0,sticky='ew',pady=15)
        self.recent.columnconfigure(1,weight=1)
        self.visual=ttk.Label(self.recent)
        self.visual.grid(row=0,column=0,sticky='w',padx=(0,18))
        recent_text=ttk.Frame(self.recent)
        recent_text.grid(row=0,column=1,sticky='ew')
        self.eyebrow=ttk.Label(recent_text,foreground=muted,font=('Malgun Gothic',-13))
        self.eyebrow.pack(anchor='w')
        self.headline=ttk.Label(recent_text,font=('Malgun Gothic',-22,'bold'),wraplength=290,justify='left')
        self.headline.pack(anchor='w',pady=(3,4))
        self.description=ttk.Label(recent_text,font=('Malgun Gothic',-14),foreground=muted,wraplength=310,justify='left')
        self.description.pack(anchor='w')
        self.notice=ttk.Frame(self.home)
        self.notice.grid(row=4,column=0,sticky='ew')
        self.notice_text=ttk.Label(self.notice,foreground='#89440c',font=('Malgun Gothic',-14,'bold'),wraplength=400)
        self.queue_link=ttk.Button(self.notice,style='Quiet.TButton',command=self.show_history)
        self.retry_file=None
        self.retry_one=ttk.Button(self.notice,text='다시 시도',style='Primary.TButton',command=self.retry_single)
        self.latest=None
        self.recent_image=None
        self.rule=tk.Frame(self.home,bg='#dfe7e6',height=1)
        self.rule.grid(row=6,column=0,sticky='ew')
        bottom=ttk.Frame(self.home)
        bottom.grid(row=7,column=0,sticky='ew',pady=(6,0))
        self.key_badges={}
        for kind,title in KIND_NAMES.items():
            key=tk.Label(bottom,bg='#eef2f3',fg=ink,font=('Consolas',-15,'bold'),padx=7,pady=2)
            key.pack(side='left')
            self.key_badges[kind]=key
            ttk.Label(bottom,text=title,font=('Malgun Gothic',-14)).pack(side='left',padx=(6,17))
        ttk.Label(bottom,text='Ctrl + 수집 키로 해제',foreground=muted,font=('Malgun Gothic',-13)).pack(side='left')
        ttk.Label(bottom,text='m',foreground=muted).pack(side='right')
        ttk.Entry(bottom,textvariable=self.distance_text,width=5,justify='center',font=font).pack(side='right',padx=5,ipady=6)
        ttk.Label(bottom,text='반경',foreground=muted,font=('Malgun Gothic',-14)).pack(side='right')
        tools=ttk.Frame(self.home)
        tools.grid(row=8,column=0,sticky='ew',pady=(3,0))
        ttk.Button(tools,text='남은 수집품',style='Quiet.TButton',command=self.show_remaining).pack(side='left')
        ttk.Button(tools,text='지도 간 전송',style='Quiet.TButton',command=lambda:self.show_sync('merge')).pack(side='right')
        ttk.Button(tools,text='시작점 ↔ 보상',style='Quiet.TButton',command=lambda:self.show_sync('starts')).pack(side='right')
        self.history=ttk.Frame(self.ui,padding=(18,10))
        bar=ttk.Frame(self.history)
        bar.pack(fill='x',pady=(0,8))
        ttk.Button(bar,text='←  돌아가기',style='Quiet.TButton',command=self.hide_history).pack(side='left')
        ttk.Button(bar,text='캡처 폴더',style='Quiet.TButton',command=lambda:os.startfile(CAPTURES)).pack(side='right')
        book=self.book=ttk.Notebook(self.history)
        book.pack(fill='both',expand=True)
        queue_frame=ttk.Frame(book,padding=8)
        log_frame=ttk.Frame(book,padding=6)
        book.add(queue_frame,text='등록 대기열')
        book.add(log_frame,text='활동 기록')
        self.log=tk.Text(log_frame,height=5,font=font,relief='flat',wrap='word',padx=10,pady=8,state='disabled')
        self.log.pack(fill='both',expand=True)
        self.queue_view=tk.StringVar(value='대기')
        bar=ttk.Frame(queue_frame)
        bar.pack(fill='x',pady=(0,6))
        view=ttk.Combobox(bar,textvariable=self.queue_view,values=('대기','보관','전체'),state='readonly',width=7)
        view.pack(side='left')
        view.bind('<<ComboboxSelected>>',lambda _:self.refresh_queue())
        self.queue_count=tk.StringVar()
        ttk.Label(bar,textvariable=self.queue_count,foreground=muted).pack(side='left',padx=12)
        controls=self.row_actions=ttk.Frame(queue_frame)
        for action,label in [('retry','선택 재시도'),('held','보관'),('deleted','삭제')]:
            ttk.Button(controls,text=label,style='Quiet.TButton',command=lambda a=action:self.queue_action(a)).pack(side='left')
        ttk.Button(controls,text='미리보기',style='Quiet.TButton',command=self.preview_selected).pack(side='left')
        bulk=self.bulk=ttk.Menubutton(bar,text='목록 전체 작업',padding=(10,11))
        menu=tk.Menu(bulk,tearoff=False)
        for action,label in [('retry','전체 재시도'),('held','전체 보관'),('deleted','전체 삭제')]:
            menu.add_command(label=label,command=lambda a=action:self.queue_action(a,True))
        bulk.configure(menu=menu)
        self.queue_detail=ttk.Label(queue_frame,wraplength=660,foreground=muted,font=('Malgun Gothic',-13))
        self.queue_detail.pack(side='bottom',anchor='w')
        self.queue_tree=ttk.Treeview(queue_frame,columns=('kind','state','reason'),show='tree headings',selectmode='extended',height=3)
        self.queue_tree.heading('#0',text='캡처 시각')
        self.queue_tree.column('#0',width=126,stretch=False,anchor='center')
        for col,title,width in [('kind','수집품',120),('state','상태',96),('reason','처리 내역',275)]:
            self.queue_tree.heading(col,text=title)
            self.queue_tree.column(col,width=width,stretch=col=='reason',anchor='w' if col=='reason' else 'center')
        scroll=ttk.Scrollbar(queue_frame,orient='vertical',command=self.queue_tree.yview)
        self.queue_tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.queue_tree.pack(fill='both',expand=True)
        self.queue_tree.tag_configure('자동 대기',foreground='#814813',background='#fff5e4')
        self.queue_tree.bind('<Double-1>',lambda e:self.preview_selected() if self.queue_tree.identify_row(e.y) else None)
        self.queue_tree.bind('<<TreeviewSelect>>',self.queue_selection)
        self.ui.bind('<Escape>',lambda _:self.hide_history())
        self.update_key_text()
        self.queue_dirty=True
        self.ui.protocol('WM_DELETE_WINDOW', self.close)
        if not self.login_ready.is_set() and enabled_maps(self.settings):self.recognize_jobs.put('setup')
        self.recognize_jobs.put(None)
        self.ui.after(3600000,self.schedule_cleanup)
        # Recover interrupted deletions once, rather than rereading all archive
        # metadata on every capture.
        for metadata_file in CAPTURES.glob('*_KST_*.json'):
            try:
                record=json.loads(metadata_file.read_text(encoding='utf8'))
                if record.get('queue_state')=='deleted':
                    self.recognize_jobs.put(('delete',metadata_file.with_suffix('.png')))
                elif record.get('registration',{}).get('status')!='marked' and record.get('register_requested'):
                    state=record['registration']
                    if state.get('retry_at') and record.get('queue_state')!='held' and not state.get('action'):
                        self.retry_due[metadata_file.with_suffix('.png')]=(state['retry_at'],state['retry_maps'])
                        continue
                    if state.get('pending_maps'):continue
                    record['registration']['max_distance']=self.max_distance
                    atomic_json(metadata_file,record)
            except (ValueError,OSError) as exc:
                self.messages.put(('error',str(exc)))
        # A one-time recovery scan; no periodic directory polling.
        for file in self.pending_files(only_unprocessed=True):
            self.enqueue(file)
        threading.Thread(target=self.capture_worker, daemon=True).start()
        threading.Thread(target=self.recognize_worker, daemon=True).start()
        threading.Thread(target=self.win.hook, args=(self.capture_jobs.put,self.stop,threading.Event(),self.messages.put,lambda:self.keymap),daemon=True).start()
        self.ui.after(100,self.poll)

    def enqueue(self, path):
        with self.lock:
            if path in self.active:
                return
            self.active.add(path)
        self.recognize_jobs.put(path)

    def retry_ready(self):
        # Use the existing UI tick and worker. No network polls while the queue is empty.
        if self.stop.is_set() or not self.recognize_jobs.empty():return
        now=time.time()
        enabled=set(enabled_maps(self.settings))
        with self.lock:
            if self.active:return
            for file,(due,sites) in self.retry_due.items():
                if due<=now and enabled.intersection(sites):
                    self.active.add(file)
                    self.recognize_jobs.put(('retry_map',file))
                    del self.retry_due[file]
                    return

    def capture_worker(self):
        while True:
            kind, hwnd, pressed = self.capture_jobs.get()
            temp = None
            try:
                settings=getattr(self,'settings',{})
                sites=enabled_maps(settings)
                if not sites:raise ValueError('설정에서 등록할 지도를 켜세요.')
                if isinstance(kind,tuple) and kind[0]=='undo':
                    self.recognize_jobs.put(kind)
                    continue
                if kind=='mora':
                    if 'official' not in sites:raise ValueError('기타 수집품은 티바트 공식맵에서만 지원합니다.')
                    sites=['official']
                maximum=self.max_distance
                if maximum is None:
                    raise ValueError('거리 제한에 양수를 입력하세요.')
                with self.storage_lock:
                    report=maintain_storage(CAPTURES)
                    if report['over_limit']:
                        raise RuntimeError('원본 보관 용량 정리에 실패했습니다. 기존 파일을 보존하고 새 캡처를 중지합니다.')
                time.sleep(max(0,capture_delay(self.settings)-(time.monotonic()-pressed)))
                if self.win.game() != hwnd:
                    raise RuntimeError('저장 전에 원신 포커스가 바뀌어 캡처하지 않았습니다. 다시 눌러주세요.')
                frame,capture_info = capture_hdr(hwnd,self.settings['hdr_exposure_percent'],self.settings['hdr_inverse_enabled'])
                file = CAPTURES / filename(kind)
                temp = file.with_suffix('.png.tmp')
                with self.storage_lock:
                    atomic_json(file.with_suffix('.json'),{'capture':file.name,'kind':kind,'status':'pending','capture_info':capture_info,
                        'register_requested':True,'registration':{'status':'pending','max_distance':maximum,'destinations':sites,
                        'search_basis':settings.get('search_basis','both'),'link_starts':settings.get('link_starts',True),
                        'recognize_starts':settings.get('recognize_starts',False)}})
                frame.save(temp, format='PNG', compress_level=6)
                with self.storage_lock:
                    room=RAW_LIMIT-temp.stat().st_size
                    report=maintain_storage(CAPTURES,limit=max(0,room))
                    if room<0 or report['over_limit']:
                        raise RuntimeError('원본 2GB 한도를 확보하지 못했습니다. 보관 오류를 확인하고 다시 눌러주세요.')
                    os.replace(temp,file)
                self.messages.put(('saved',file.name))
                self.enqueue(file)
                self.cleanup()
            except Exception as exc:
                self.messages.put(('error',str(exc)))
            finally:
                if temp is not None and temp.exists():
                    try:
                        temp.unlink()
                    except OSError as exc:
                        self.messages.put(('error','임시 캡처 정리 실패: '+str(exc)))
                self.capture_jobs.task_done()

    def recognize_worker(self):
        loop=asyncio.new_event_loop()
        session=RegistrationSession()
        session.enabled=lambda:enabled_maps(getattr(self,'settings',{}))
        session.progress=lambda text:self.messages.put(('setup_pending',text))
        connected_sites=set()
        def check_sites(sites,visible=False,token=None):
            connection_event('begin',login=visible,official='official' in sites,gamedot='gamedot' in sites)
            manual=visible
            if session.browser is None and chrome_profile_busy():
                for site in sites:self.messages.put(('map_status',(site,'창 닫기 대기')))
                self.messages.put(('setup_pending','앱 전용 Chrome에서 로그인을 마치고 해당 창을 모두 닫으세요. 닫으면 자동 확인합니다.'))
                connection_event('waiting_profile')
                while chrome_profile_busy():
                    if self.stop.wait(.5):
                        session.login_abandoned=True
                        return
                manual=visible=False
            if manual:
                connected_sites.clear()
                def progress(message):
                    self.messages.put(('setup_pending',message))
                    if token is not None:self.messages.put(('sync',(token,None,message)))
                for site in sites:self.messages.put(('map_status',(site,'창 닫기 대기')))
                try:
                    loop.run_until_complete(session.login_in_chrome(sites,self.stop,progress))
                    if self.stop.is_set():session.login_abandoned=True
                    sites=list(dict.fromkeys([*session.enabled(),*sites]))
                except Exception as exc:
                    connection_event('login_error',error=exc)
                    for site in sites:self.messages.put(('map_status',(site,'확인 실패')))
                    raise
            results=[]

            for site in sites:
                if self.stop.is_set():return
                try:
                    self.messages.put(('map_status',(site,'확인 중…')))
                    connected=loop.run_until_complete(session.check_connection(site,False))
                    status='연결됨' if connected else '미연결'
                except Exception as exc:
                    status='미연결' if 'retcode=-2004' in str(exc) else '확인 실패'
                    if '서버 혼잡' in str(exc):status='서버 혼잡'
                    elif 'HTTP 500' in str(exc):status='서버 오류'
                    if status=='확인 실패':
                        detail=str(exc)+' '+str(exc.__cause__ or '')
                        code=re.search(r'HTTP [0-9]{3}|retcode=-?[0-9]{1,8}',detail)
                        if code:status=code.group().replace('retcode=','API ')
                        elif 'TargetClosedError' in detail or type(exc).__name__=='TargetClosedError':status='Chrome 종료'
                        elif 'Timeout' in detail or 'timeout' in detail.lower():status='시간 초과'
                        elif 'ENOTFOUND' in detail or 'EAI_AGAIN' in detail:status='DNS 오류'
                        elif 'certificate' in detail.lower():status='인증서 오류'
                        elif isinstance(exc,FileNotFoundError):status='파일 누락'
                        elif 'launch_persistent_context' in detail or 'Chrome 창' in detail:status='Chrome 오류'
                        elif 'schema' in detail or 'entries' in detail or 'JSONDecodeError' in detail:status='응답 형식 오류'
                        self.messages.put(('info',MAP_NAMES[site]+' 연결 확인 오류 · '+status))
                connection_event('result',site,connected=status=='연결됨',signed_out=status=='미연결')
                self.messages.put(('map_status',(site,status)))
                results.append(MAP_NAMES[site]+' '+status)
                if status=='연결됨':connected_sites.add(site)
                else:connected_sites.discard(site)
            selected=set(session.enabled())
            if selected and selected<=connected_sites and not self.login_ready.is_set():
                self.login_ready.set()
                self.messages.put(('setup_complete','선택한 지도 로그인 확인 완료'))
            elif selected-connected_sites:
                self.login_ready.clear()
            message=' · '.join(results)
            if '미연결' in message:message+=' · 설정에서 미연결 지도에 로그인하세요.'
            elif '서버 혼잡' in message:message+=' · 잠시 후 다시 확인하세요. 재로그인은 필요하지 않습니다.'
            elif '서버 오류' in message:message+=' · HTTP 500 · 잠시 후 연결 상태를 새로고침하세요.'
            elif '확인 실패' in message:message+=' · 네트워크와 Chrome 창을 확인한 뒤 새로고침하세요.'
            self.messages.put(('setup_pending',message))
            return message
        try:
            if self.login_ready.is_set() and session.enabled() and not self.stop.is_set() and not getattr(self,'settings',{}).get('low_resource_mode',False):
                self.messages.put(('info','선택한 지도 등록을 미리 준비하고 있습니다. 캡처는 대기열에 저장됩니다.'))
                try:
                    check_sites(session.enabled())
                    if connected_sites:loop.run_until_complete(session.points(2))
                    if connected_sites:self.messages.put(('info','수집품 목록 준비 완료'))
                except Exception as exc:
                    loop.run_until_complete(session.close())
                    self.messages.put(('info','지도 자동 준비 실패 — 등록할 때 다시 연결합니다: '+str(exc)))
            while True:
                file=self.recognize_jobs.get()
                session.automatic=isinstance(file,tuple) and file[0]=='retry_map'
                if session.automatic:file=file[1]
                try:
                    if isinstance(file,Path):
                        with self.lock:
                            self.processing=file
                    if file is False:
                        break
                    if self.stop.is_set() and getattr(session,'login_abandoned',False):
                        continue
                    if file is None:
                        if getattr(self,'settings',{}).get('low_resource_mode',False):
                            minimap_engine.cache_clear()
                        self.cleanup()
                    elif isinstance(file,tuple) and file[0]=='delete':
                        with self.storage_lock:
                            delete_capture_images(file[1])
                        self.messages.put(('refresh',''))
                    elif isinstance(file,tuple) and file[0]=='undo':
                        loop.run_until_complete(self.undo_latest(file[1],session))
                    elif isinstance(file,tuple) and file[0]=='sync':
                        _,token,spec,mode,selected,cancel=file
                        if cancel.is_set() or self.stop.is_set():
                            self.messages.put(('sync',(token,[],'동기화 취소')))
                        else:
                            try:
                                if mode=='login':
                                    message=check_sites(session.enabled() if spec=='starts' else ['official','gamedot'],True,token)
                                    self.messages.put(('sync',(token,[],message or '로그인 종료')))
                                    continue
                                result=loop.run_until_complete(sync_maps(session,spec,mode,selected,cancel,
                                    lambda text:self.messages.put(('sync',(token,None,text))),self.sync_removed,
                                    lambda mid,server,pid:self.sync_removed(mid,None,(server,pid))))
                                self.messages.put(('sync',(token,*result)))
                            except Exception as exc:
                                self.messages.put(('sync',(token,[],'동기화 중단 · '+str(exc)[:190])))
                    elif isinstance(file,tuple) and file[0]=='remaining':
                        _,token,map_id=file
                        try:
                            if 'official' in session.enabled():
                                loop.run_until_complete(session.open())
                                marked=loop.run_until_complete(OfficialMap(session.page,map_id).read())
                                points=loop.run_until_complete(session.points(map_id))
                            elif 'gamedot' in session.enabled():
                                marked=set()
                                points=loop.run_until_complete(session.points(map_id))
                                points=loop.run_until_complete(session.game_remaining(map_id,points))
                            else:raise RuntimeError('설정에서 지도를 켜세요.')
                            places=map_place_labels(map_id) if map_id==2 else []
                            groups=remaining_areas(collectible_points(points),marked,map_id)
                            names={}
                            if map_id!=2:
                                try:places=map_place_labels(map_id)
                                except Exception:places=[]
                            if places:
                                for x,y in groups:
                                    name=collectible_place(dict(map=map_id,x=x,y=y))
                                    if name=='공식 지도':
                                        near,bounds=min(places,key=lambda row:
                                            (sum(row[1][::2])/2-x)**2+(sum(row[1][1::2])/2-y)**2)
                                        dx,dy=x-sum(bounds[::2])/2,y-sum(bounds[1::2])/2
                                        name=near+' '+('동쪽' if dx>0 else '서쪽') if abs(dx)>abs(dy) else near+' '+('남쪽' if dy>0 else '북쪽')
                                    names[x,y]=name
                            self.messages.put(('remaining',(token,groups,names,None)))
                        except Exception as exc:
                            self.messages.put(('remaining',(token,{}, {},str(exc) or '공식 지도 연결 실패')))
                    elif file=='update_map':
                        try:
                            update_map_data(self.messages.put)
                            session.catalogs.clear()
                            loop.run_until_complete(session.points(2))
                            self.messages.put(('map_done','지도 업데이트 완료 — 위치 인식 지도와 수집품 목록을 갱신했습니다.'))
                        except Exception as exc:
                            self.messages.put(('map_done','지도 업데이트 실패: '+str(exc)))
                    elif file=='view':
                        sites=session.enabled()
                        if not sites:self.messages.put(('info','설정에서 등록할 지도를 켜세요.'))
                        for site in sites:
                            try:loop.run_until_complete(session.open(visible=True,site=site))
                            except Exception as exc:self.messages.put(('info',MAP_NAMES[site]+' 창 열기 실패 · '+type(exc).__name__))
                        if sites:check_sites(sites)
                    elif file=='setup':
                        sites=session.enabled()
                        result=check_sites(sites)
                        missing=[site for site in sites if MAP_NAMES[site]+' 미연결' in (result or '')]
                        if missing and not self.stop.is_set():check_sites(missing,True)
                    elif file=='login':
                        if session.enabled():check_sites(session.enabled(),True)
                        else:self.messages.put(('info','설정에서 등록할 지도를 켜세요.'))
                    elif isinstance(file,tuple) and file[0]=='connections':
                        check_sites(file[1],file[2])
                    else:
                        loop.run_until_complete(self.process_capture(file,session))
                except asyncio.CancelledError:
                    self.messages.put(('info','지도 작업이 중단됐습니다. 캡처 앱은 계속 실행됩니다.'))
                except Exception as exc:
                    self.messages.put(('error','미등록: '+str(exc)))
                finally:
                    if (file is not False and (getattr(self,'settings',{}).get('low_resource_mode',False) or not session.enabled())
                            and not getattr(session,'visible',False)
                            and (getattr(session,'browser',None) is not None or getattr(session,'runtime',None) is not None)):
                        try:loop.run_until_complete(session.close())
                        except Exception as exc:self.messages.put(('info','등록 브라우저 정리 실패: '+str(exc)))
                    if isinstance(file,Path):
                        with self.lock:
                            self.processing=None
                            self.active.discard(file)
                        self.messages.put(('refresh',''))
                    self.recognize_jobs.task_done()
        finally:
            try:
                loop.run_until_complete(session.close())
            finally:
                loop.close()
                self.worker_closed.set()

    def sync_removed(self,map_id,point_id,game_pin=None):
        # A confirmed removal must not keep reserving this collectible for future captures.
        with self.storage_lock:
            for path in CAPTURES.glob('*_KST_*.json'):
                record=json.loads(path.read_text(encoding='utf8'))
                state=record.get('registration',{})
                target=state.get('target') or {}
                if state.get('status')!='marked' or target.get('map')!=map_id:continue
                if game_pin:
                    ref=state.get('game_pin') or {}
                    if (ref.get('pin'),ref.get('point'))!=game_pin:continue
                elif (target['start_pin'][0] if target.get('start_pin') else target.get('id'))!=point_id:continue
                site='gamedot' if game_pin else 'official'
                done=state.setdefault('confirmed_maps',['official'])
                if site not in done:continue
                done.remove(site)
                for op in state.get('operations',[]):
                    if op['site']==site:op['undone']=True
                if done:
                    atomic_json(path,record)
                    continue
                state.update(status='unmarked',action='unmark',reason='지도 동기화로 등록 해제 확인')
                record.update(register_requested=False,queue_state='held')
                atomic_json(path,record)
        self.messages.put(('refresh',''))

    def show_history(self,index=0):
        self.home.pack_forget()
        self.ui.resizable(True,True)
        self.ui.minsize(724,390)
        self.ui.geometry('810x456')
        self.history.pack(fill='both',expand=True)
        if not index:self.queue_view.set('대기')
        self.book.select(index)
        self.refresh_queue()

    def hide_history(self):
        if not self.history.winfo_manager():return
        self.history.pack_forget()
        self.ui.minsize(724,1)
        self.ui.resizable(True,False)
        self.ui.geometry('')
        self.home.pack(fill='x')
        self.render_home()

    def change_site(self,site):
        key=site+'_enabled'
        value=self.map_enabled[site]
        updated=dict(self.settings)
        updated[key]=value.get()
        try:
            atomic_json(SETTINGS,updated)
        except OSError as exc:
            value.set(self.settings[key])
            messagebox.showerror('등록처 저장 실패',str(exc),parent=self.ui)
            return
        self.settings=updated
        self.queue_dirty=True
        if getattr(self,'sync_window',None) and self.sync_window.winfo_exists():self.sync_clear()
        if getattr(self,'remaining_window',None) and self.remaining_window.winfo_exists():
            self.remaining_token=None
            self.remaining_ready=None
            self.remaining_window.destroy()
        if not enabled_maps(updated):self.recognize_jobs.put(None)
        elif value.get():
            self.map_status[site].set('확인 중…')
            self.recognize_jobs.put(('connections',[site],False))
        self.update_key_text()

    def resolve_connection(self):
        sites=enabled_maps(self.settings)
        missing=[s for s in sites if self.map_status[s].get()=='미연결']
        targets=missing or [s for s in sites if self.map_status[s].get()!='연결됨']
        if not targets:return
        for site in targets:self.map_status[site].set('로그인 중' if missing else '확인 중…')
        self.render_home()
        self.recognize_jobs.put(('connections',targets,bool(missing)))

    def retry_single(self):
        file=self.retry_file
        if file is None:return
        if self.max_distance is None:
            self.distance_text.set(f"{self.settings['max_distance']:g}")
            self.notice_text.configure(text='탐색 반경을 확인한 후 다시 시도하세요.')
            return
        self.retry_one.configure(state='disabled')
        try:
            self.act_on_file(file,'retry')
        finally:
            self.queue_dirty=True

    def queue_selection(self,event=None):
        selected=self.queue_tree.selection()
        if selected:
            self.row_actions.pack(side='bottom',before=self.queue_detail,fill='x')
            detail=self.queue_tree.set(selected[0],'reason') if len(selected)==1 else f'{len(selected)}개 선택'
            self.queue_detail.configure(text=self.queue_reasons.get(selected[0],detail) if len(selected)==1 else detail)
        else:
            self.row_actions.pack_forget()
            self.queue_detail.configure(text='')

    def render_home(self):
        sites=enabled_maps(self.settings)
        states={s:self.map_status[s].get() for s in sites}
        for site,label in self.map_feedback.items():
            state=states.get(site,'')
            label.configure(text=state if state not in ('확인 전','미연결','창 닫기 대기','로그인 중') else '',
                            foreground='#066553' if state=='연결됨' else '#824308')
        missing=[MAP_NAMES[s] for s,v in states.items() if v=='미연결']
        busy=any(v in ('로그인 중','창 닫기 대기') for v in states.values())
        unavailable=any(v not in ('연결됨','확인 전','확인 중…','로그인 중','창 닫기 대기','미연결') for v in states.values())
        self.access.grid_remove()
        self.access_action.pack_forget()
        if not sites or missing or busy or unavailable:
            self.access.grid()
            if not sites:msg='등록할 지도를 선택하세요.'
            elif busy:msg='로그인 후 앱이 연 Chrome 창을 닫아 주세요.'
            elif missing:msg=' · '.join(missing)+' 미연결'
            else:msg='지도에 연결할 수 없습니다.'
            self.access_message.configure(text=msg)
            if sites and not busy:
                self.access_action.configure(text='로그인' if missing else '연결 확인')
                self.access_action.pack(side='right')
        self.recent.grid_remove()
        self.open_button.configure(state='normal' if sites and not busy else 'disabled')
        if not self.latest and not self.access.winfo_manager() and not self.notice_text.winfo_manager():
            self.rule.grid_remove()
        else:self.rule.grid()
        if self.latest:
            stamp,record=self.latest
            st=record['registration'];target=st['target']
            title=collectible_name(target)
            if title.startswith('상자(') and title.endswith(')'):
                label=title[3:-1]
                title={'평범':'평범한','정교':'정교한','진귀':'진귀한','화려':'화려한','신묘':'신묘한'}.get(label,label)+' 보물상자'
            if target.get('start_pin'):title+=' 시작점'
            region=st.get('place') or REGION_NAMES.get(target.get('area_id'),'')
            layer='지하' if target.get('underground') else '지상'
            detail='  ·  '.join(filter(None,[region,layer,f"약 {target['distance']:.1f}m" if 'distance' in target else '']))
            saved=[MAP_NAMES[s] for s in MAP_NAMES if s in st.get('confirmed_maps',['official'])]
            if saved:detail+='\n'+' · '.join(saved)+' 저장됨'
            elif st.get('status')=='marked':detail+='\n기존 표시 확인'
            if self.recent_image:
                self.visual.configure(image=self.recent_image)
                self.visual.grid()
            else:self.visual.grid_remove()
            self.recent.grid()
            self.eyebrow.configure(text='최근 등록    '+stamp)
            self.headline.configure(text=title)
            self.description.configure(text=detail)

    def show_sync(self,direction=None):
        if getattr(self,'sync_window',None) and self.sync_window.winfo_exists():
            self.sync_window.lift()
            if direction:self.sync_direction(direction)
            return
        win=self.sync_window=tk.Toplevel(self.ui)
        win.title('수집 기록 동기화')
        win.configure(bg='white')
        win.minsize(740,1)
        win.resizable(True,False)
        content=ttk.Frame(win,padding=(20,6,20,12))
        content.pack(fill='both',expand=True)
        nav=ttk.Frame(content)
        nav.pack(fill='x')
        def open_reference():
            try:os.startfile(ROOT/'reward-reference.html')
            except OSError as exc:messagebox.showerror('핀 대조표',str(exc),parent=win)
        ttk.Button(nav,text='핀 대조표',style='Quiet.TButton',command=open_reference).pack(side='right')
        tabs=[]
        for label,which in [('시작점 ↔ 보상','starts'),('지도 간 전송','merge')]:
            item=ttk.Frame(nav)
            item.pack(side='left',padx=(0,10))
            tab=ttk.Button(item,text=label,style='Quiet.TButton',command=lambda v=which:choose_direction(v))
            tab.pack()
            line=tk.Frame(item,height=2)
            line.pack(fill='x')
            tabs.append((tab,line))
        tk.Frame(content,bg='#dfe7e6',height=1).pack(fill='x')
        form=ttk.Frame(content)
        form.pack(fill='x',pady=(13,4))
        scope=ttk.Combobox(form,state='readonly',width=23)
        scope.pack(side='left')
        mode=ttk.Combobox(form,values=['양쪽 합치기','공식맵 → 원신맵스 덮어쓰기','원신맵스 → 공식맵 덮어쓰기'],state='readonly',width=29)
        mode.current(0)
        source=ttk.Label(form,foreground='#50666b')
        compare=ttk.Button(form,text='비교',style='Primary.TButton',width=8,command=lambda:submit(current_mode()))
        compare.pack(side='right')
        cancel=ttk.Button(form,text='중단',style='Quiet.TButton',command=lambda:self.sync_cancel.set())
        status=ttk.Label(content,wraplength=680)
        results=ttk.Frame(content)
        panel=ttk.Frame(results)
        panel.pack(fill='both',expand=True,pady=(10,0))
        tree=ttk.Treeview(panel,columns=('scope','site','change','coords'),show='tree headings',height=5,selectmode='none')
        tree.heading('#0',text='선택')
        tree.column('#0',width=55,stretch=False,anchor='center')
        for key,label,width in zip(tree['columns'],('지역','등록처','변경 내용','공식 핀 위치'),(147,110,198,129)):
            tree.heading(key,text=label,anchor='w')
            tree.column(key,width=width,anchor='w')
        tree.tag_configure('remove',foreground='#972e21',background='#fff1ee')
        tree.tag_configure('picked',foreground='#104c40',background='#edf7f3')
        scroll=ttk.Scrollbar(panel,command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        footer=ttk.Frame(results)
        footer.pack(side='bottom',fill='x',pady=(8,0))
        info=ttk.Label(footer,font=('Malgun Gothic',-14,'bold'))
        self.sync_token=object()
        self.sync_cancel=threading.Event()
        records=[]
        picked=set()
        untouched=False
        starts_mode=False
        running=False
        selection_sites=()
        def count(r):return len(r.get('game_ids' if r['to_game'] else 'official_ids',[None]))
        def current_mode():return 'starts' if starts_mode else ('merge','official','gamedot')[mode.current()]
        def show_status(text='',color='#50666b'):
            if text:
                status.configure(text=text,foreground=color)
                status.pack(after=form,anchor='w',pady=(4,5))
            else:status.pack_forget()
        def change(r):
            if not starts_mode:
                return r['name']+(' 추가' if r['desired'] else ' 해제')+(f" {count(r)}개" if count(r)>1 else '')
            if r['name']=='시작점 보완':return f'시작점 {count(r)}개 추가'
            return '보상 1개 추가' if count(r)==1 else f'보상 1 · 시작점 {count(r)-1} 추가'
        def paint(i):
            row=records[i]
            tree.item(str(i),image=self.check_images[int(i in picked)],tags=('remove' if not row['desired'] else 'picked' if i in picked else 'normal',))
        def totals():
            if untouched:
                all_button.pack_forget()
                n=sum(map(count,records))
                official=sum(count(r) for r in records if not r['to_game'])
                amounts=[f'{name} {v:,}개' for name,v in [('공식맵',official),('원신맵스',n-official)] if v]
                info.configure(text='   ·   '.join(amounts),foreground='#50666b')
                apply.configure(text=f'모두 추가 ({n:,}개)',state='normal',style='Primary.TButton')
                return
            all_button.pack(side='left')
            add=sum(count(records[i]) for i in picked if records[i]['desired'])
            remove=sum(count(records[i]) for i in picked if not records[i]['desired'])
            all_button.configure(text='선택 해제' if len(picked)==len(records) else '전체 선택')
            info.configure(text=f'추가 {add:,}개   ·   해제 {remove:,}개' if picked else '선택한 항목 없음',
                           foreground='#972e21' if remove else '#20363e')
            apply.configure(text=f'선택 적용 ({add+remove:,}개)' if picked else '적용',state='normal' if picked else 'disabled',
                            style='Danger.TButton' if remove else 'Primary.TButton')
        def select_all():
            nonlocal untouched
            if running:return
            untouched=False
            if len(picked)==len(records):picked.clear()
            else:picked.update(range(len(records)))
            for i in range(len(records)):paint(i)
            totals()
        def toggle(event):
            nonlocal untouched
            if running:return 'break'
            key=tree.focus() if event.keysym=='space' else tree.identify_row(event.y)
            if key:
                if event.keysym!='space' and tree.identify_column(event.x)=='#4':
                    details(event)
                    return 'break'
                tree.focus(key)
                tree.focus_set()
                untouched=False
                i=int(key)
                picked.symmetric_difference_update({i})
                paint(i)
                totals()
                return 'break'
        def details(event):
            if running:return
            key=tree.focus() if event.keysym=='Return' else tree.identify_row(event.y)
            if not key:return
            r=records[int(key)]
            ids=', '.join(str(v) for v in r.get('official_ids',[r['official']]))
            pins='\n'.join(f'{server} / {pid}' for server,pid in r.get('game_ids',[(r['pin'],r['point'])]))
            mid=SYNC_SCOPES[r['scope']][0][0]
            target=dict(map=mid,x=r['x'],y=r['y'])
            if getattr(win,'pin_window',None) and win.pin_window.winfo_exists():win.pin_window.destroy()
            detail=win.pin_window=tk.Toplevel(win)
            detail.title(r['scope']+' · 공식 핀 위치')
            detail.configure(bg='white')
            try:
                pic=marked_map_preview(target,{})
                detail.photo=ImageTk.PhotoImage(pic,master=detail)
                ttk.Label(detail,image=detail.photo).pack(padx=14,pady=12)
            except (OSError,ValueError,KeyError,StopIteration):
                ttk.Label(detail,text='이 구역의 지도 이미지가 없습니다.').pack(padx=14,pady=12)
            ttk.Label(detail,text=f"{change(r)}   ·   {r['x']:.0f}, {r['y']:.0f}",font=('Malgun Gothic',-15,'bold')).pack(anchor='w',padx=14)
            caption=' · '.join(filter(None,[r['scope'],f'공식 핀 {ids}',r.get('basis')]))
            ttk.Label(detail,text=caption,wraplength=335,
                      font=('Malgun Gothic',-13),foreground='#50666b').pack(anchor='w',padx=14,pady=8)
            controls=ttk.Frame(detail)
            controls.pack(fill='x',padx=12)
            ttk.Button(controls,text='핀 ID',style='Quiet.TButton',command=lambda:messagebox.showinfo('대응 핀 ID',f"공식맵 {ids}\n원신맵스 {pins}",parent=detail)).pack(side='left')
            ttk.Button(controls,text='닫기',command=detail.destroy,style='Quiet.TButton').pack(side='right')
            detail.bind('<Escape>',lambda _:detail.destroy())
            detail.transient(win)
            detail.update_idletasks()
            x=win.winfo_rootx()+win.winfo_width()+10
            if x+detail.winfo_width()>win.winfo_screenwidth():
                x=max(0,win.winfo_rootx()-detail.winfo_width()-10)
            detail.geometry(f'+{x}+{max(0,min(win.winfo_rooty(),win.winfo_screenheight()-detail.winfo_height()-90))}')
        tree.bind('<Button-1>',toggle)
        tree.bind('<space>',toggle)
        tree.bind('<Motion>',lambda e:tree.configure(cursor='hand2' if tree.identify_row(e.y) else ''))
        tree.bind('<Button-3>',details)
        tree.bind('<Return>',details)
        def clear(event=None):
            if running:return
            if getattr(win,'pin_window',None) and win.pin_window.winfo_exists():win.pin_window.destroy()
            records.clear()
            picked.clear()
            tree.delete(*tree.get_children())
            results.pack_forget()
            win.resizable(True,False)
            win.minsize(740,1)
            win.geometry('')
            needs=enabled_maps(self.settings) if starts_mode else list(MAP_NAMES)
            source.configure(text=' · '.join(MAP_NAMES[k] for k in needs))
            compare.configure(text='비교',style='Primary.TButton',command=lambda:submit(current_mode()))
            show_status()
            if not needs:
                compare.configure(text='등록처 설정',command=self.binding_menu)
                show_status('등록할 지도가 꺼져 있습니다.')
            elif any(self.map_status[k].get()=='미연결' for k in needs):
                compare.configure(text='로그인',command=lambda:submit('login'))
                show_status(' · '.join(MAP_NAMES[k] for k in needs if self.map_status[k].get()=='미연결')+' 로그인 필요')
            elif not starts_mode and mode.current():
                dest='원신맵스' if mode.current()==1 else '공식맵'
                show_status(dest+'에만 있는 수집 표시가 해제될 수 있습니다.','#972e21')
        def submit(action,selected=None):
            nonlocal running,selection_sites
            if running:return
            selection_sites=tuple(enabled_maps(self.settings))
            if starts_mode and not selection_sites:
                clear()
                return
            running=True
            if getattr(win,'pin_window',None) and win.pin_window.winfo_exists():win.pin_window.destroy()
            for control in [scope,mode,compare,*[b for b,_ in tabs]]:control.configure(state='disabled')
            apply.configure(state='disabled')
            all_button.configure(state='disabled')
            compare.pack_forget()
            if action!='login':cancel.pack(side='right')
            show_status('로그인 후 전용 Chrome을 닫아 주세요.' if action=='login' else '저장 중…' if selected else '비교 중…')
            self.recognize_jobs.put(('sync',self.sync_token,'starts' if starts_mode and action=='login' else scope.get(),action,selected,self.sync_cancel))
        def ready(rows,message):
            nonlocal running,untouched
            if rows is None:
                show_status(message)
                return
            running=False
            self.sync_cancel.clear()
            all_button.configure(state='normal')
            for control in (scope,mode):control.configure(state='readonly')
            for control in [compare,*[b for b,_ in tabs]]:control.configure(state='normal')
            cancel.pack_forget()
            compare.pack(side='right')
            clear()
            if not rows:
                if message.startswith('적용 완료'):show_status(message,'#066553')
                elif message.endswith('변경 0행') or ('누락 0행' in message and '보류 0건' in message):
                    show_status('두 기록이 일치합니다.','#066553')
                else:
                    if '로그인' in message or '미연결' in message:compare.configure(text='로그인',command=lambda:submit('login'))
                    show_status(message)
                return
            if starts_mode and selection_sites!=tuple(enabled_maps(self.settings)):
                show_status('등록처가 바뀌었습니다. 다시 비교하세요.')
                return
            records.extend(rows)
            compare.configure(text='다시 비교',style='Quiet.TButton')
            if starts_mode and '보류 ' in message and not message.endswith('보류 0건'):
                show_status('연결이 모호해 제외한 항목 '+message.rsplit('보류 ',1)[-1])
            untouched=all(r['desired'] for r in rows)
            if not untouched:
                destination='원신맵스' if mode.current()==1 else '공식맵'
                show_status(f"{destination}에서 해제될 수 있는 표시 {sum(count(r) for r in rows if not r['desired']):,}개",'#972e21')
            if len(rows)>7:scroll.pack(side='right',fill='y')
            else:scroll.pack_forget()
            tree.configure(height=min(len(rows),7))
            tree.pack(fill='both',expand=True)
            for i,r in enumerate(rows):
                tree.insert('','end',iid=str(i),values=(r['scope'],'원신맵스' if r['to_game'] else '공식맵',
                            change(r),f"#{r['official']}  보기"))
                paint(i)
            totals()
            results.pack(fill='both',expand=True)
            win.resizable(True,True)
            win.minsize(740,280)
            win.update_idletasks()
            # Keep the apply button reachable when the compact window was near the screen edge.
            work=W.RECT()
            if C.windll.user32.SystemParametersInfoW(48,0,C.byref(work),0):
                x,y=win.winfo_x(),win.winfo_y()
                if work.left<=x<work.right and work.top<=y<work.bottom and y+win.winfo_height()+42>work.bottom:
                    win.geometry(f'+{x}+{max(work.top,work.bottom-win.winfo_height()-42)}')
        def confirm():
            if running or not records or not (picked or untouched):return
            if starts_mode and selection_sites!=tuple(enabled_maps(self.settings)):
                clear()
                show_status('등록처가 바뀌었습니다. 다시 비교하세요.')
                return
            selected=records.copy() if untouched else [records[i] for i in sorted(picked)]
            lines=[scope.get(),'시작점 ↔ 보상' if starts_mode else mode.get(),'']
            for side,name in ((False,'티바트 공식맵'),(True,'원신맵스')):
                rows=[r for r in selected if r['to_game']==side]
                if rows:
                    add=sum(count(r) for r in rows if r['desired'])
                    lines.append(f'{name}   추가 {add}개   해제 {sum(map(count,rows))-add}개')
            if any(not r['desired'] for r in selected):lines.append('기존 수집 표시가 해제됩니다.')
            lines.append('\n계정에 저장할까요?')
            if messagebox.askyesno('변경 적용','\n'.join(lines),parent=win,default='no'):submit(current_mode(),selected)
        def close():
            self.sync_cancel.set()
            self.sync_token=None
            self.sync_ready=None
            win.destroy()
        def choose_direction(direction):
            nonlocal starts_mode
            if running:return
            if nav.winfo_ismapped() and current_mode()==direction and scope.get():return
            starts_mode=direction=='starts'
            for i,(tab,line) in enumerate(tabs):
                active=i==int(not starts_mode)
                tab.configure(style='Active.TButton' if active else 'Quiet.TButton')
                line.configure(bg='#066553' if active else 'white')
            mode.pack_forget()
            source.pack_forget()
            scope.configure(values=[v for v in SYNC_SCOPES if v.endswith('상자')] if starts_mode else list(SYNC_SCOPES))
            scope.current(0)
            mode.current(0 if starts_mode else ('merge','official','gamedot').index(direction))
            (source if starts_mode else mode).pack(side='left',padx=14)
            clear()
        self.sync_direction=choose_direction
        self.sync_ready=ready
        self.sync_clear=clear
        self.sync_refresh=lambda:clear() if not running and not records else None
        win.protocol('WM_DELETE_WINDOW',close)
        for control in (scope,mode):control.bind('<<ComboboxSelected>>',clear)
        all_button=ttk.Button(footer,text='전체 선택',style='Quiet.TButton',command=select_all)
        all_button.pack(side='left')
        apply=ttk.Button(footer,text='적용',style='Primary.TButton',command=confirm)
        apply.pack(side='right')
        info.pack(side='right',padx=20)
        choose_direction(direction or 'starts')

    def show_remaining(self):
        if getattr(self,'remaining_window',None) and self.remaining_window.winfo_exists():
            self.remaining_window.lift()
            return
        win=self.remaining_window=tk.Toplevel(self.ui)
        win.minsize(920,480)
        game_only=enabled_maps(self.settings)==['gamedot']
        win.title('남은 수집품 · '+('원신맵스 대응 핀 기준' if game_only else '티바트 공식맵 기준'))
        bar=ttk.Frame(win,padding=10)
        bar.pack(fill='x')
        def selector(values,width):
            box=ttk.Combobox(bar,values=values,state='readonly',width=width)
            box.current(0)
            box.pack(side='left',padx=4)
            return box
        world=selector(list(DISTRIBUTION_MAPS),20)
        kind=selector(['상자 + 신의 눈','상자','신의 눈'],15)
        layer=selector(['지상 + 지하','지상','지하'],12)
        region=selector(['지도 전체'],24)

        refresh=ttk.Button(bar,text='새로고침')
        refresh.pack(side='right')
        status=ttk.Label(win,padding=(12,4),wraplength=900)
        status.pack(anchor='w')
        body=ttk.Frame(win,padding=10)
        body.pack(fill='both',expand=True)
        tree=ttk.Treeview(body,columns=('area','count'),show='headings',height=11,selectmode='browse')
        tree.heading('area',text='많이 남은 구역')
        tree.heading('count',text='개수')
        tree.column('area',width=190)
        tree.column('count',width=55,anchor='center')
        scroll=ttk.Scrollbar(body,command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side='left',fill='both',expand=True)
        scroll.pack(side='left',fill='y')
        preview=ttk.Label(body,anchor='center')
        preview.pack(side='left',padx=(12,0))
        detail=ttk.Label(win,padding=(12,3))
        detail.pack(anchor='w')
        ttk.Label(win,text='노란 네모  상자     하늘색 원  신의 눈     가운데 선  지하   ·   지하 위치는 지상 지도에 표시합니다.',padding=(12,6)).pack(anchor='w')
        ttk.Label(win,text='원신맵스에서 대조 가능한 미등록 핀만 표시합니다. 부분 완료 묶음은 제외합니다.' if game_only else '티바트 공식맵 미등록 기준입니다. 게임에서 획득해도 공식맵에 표시하지 않으면 남아 있습니다.',padding=(12,6)).pack(anchor='w')
        picker=ttk.Frame(win)
        picker.pack(anchor='w',padx=12)
        choices=ttk.Combobox(picker,state='readonly',width=75)
        choices.pack(side='left',pady=4)
        groups,names,rows={}, {}, []
        regions=[None]
        boxes=[]
        def highlight(event):
            i=choices.current()
            if not tree.selection() or i<0:return
            if not hasattr(preview,'base'):return
            image=preview.base.copy()
            if i:
                p=boxes[i-1]
                (x,y),_=rows[int(tree.selection()[0])]
                u=(p['x']-x+240)*640/480
                v=(p['y']-y+135)*360/270
                draw=ImageDraw.Draw(image)
                for radius,color in [(15,'white'),(13,'#d12e36')]:
                    draw.ellipse((u-radius,v-radius,u+radius,v+radius),outline=color,width=3)
            preview.image=ImageTk.PhotoImage(image,master=win)
            preview.configure(image=preview.image)
        choices.bind('<<ComboboxSelected>>',highlight)
        def select(event=None):
            selected=tree.selection()
            if not selected:return
            (x,y),items=rows[int(selected[0])]
            boxes[:]=items
            chests=sum(p.get('reward_count',1) for p in items if p['kind']=='chest')
            choices.configure(values=['구역 전체 보기']+[
                f"{i}. {collectible_name(p)} · {'지하' if p['underground'] else '지상'} ({p['x']:.0f}, {p['y']:.0f})"
                for i,p in enumerate(items,1)])
            choices.current(0)
            if hasattr(preview,'base'):del preview.base
            eyes=sum(p['kind']=='oculus' for p in items)
            detail.configure(text=f'{world.get()}  ·  상자 {chests}개   신의 눈 {eyes}개   지하 핀 {sum(p["underground"] for p in items)}개')
            try:
                image=marked_map_preview(dict(map=DISTRIBUTION_MAPS[world.get()],x=x,y=y),{},items)
                preview.base=image
                preview.image=ImageTk.PhotoImage(image,master=win)
                preview.configure(image=preview.image,text='')
            except Exception:
                preview.configure(image='',text='지도 이미지를 불러오지 못했습니다. 지도 업데이트를 확인하세요.')
        def rank(event=None,keep=None):
            tree.delete(*tree.get_children())
            preview.configure(image='',text='')
            detail.configure(text='')
            choices.set('')
            choices.configure(values=[])
            rows.clear()
            k,l=kind.current(),layer.current()
            totals={code:0 for code in regions}
            selected=max(0,region.current())
            for key,items in groups.items():
                matches=[p for p in items if (not k or p['kind']==('chest' if k==1 else 'oculus'))
                         and (not l or p['underground']==(l==2))]
                for p in matches:
                    totals[None]+=p.get('reward_count',1)
                    if len(regions)>1:totals[p.get('area_id') or 0]+=p.get('reward_count',1)
                if selected:matches=[p for p in matches if (p.get('area_id') or 0)==regions[selected]]
                if matches:rows.append((key,matches))
            region.configure(values=[f"{REGION_NAMES.get(code,'기타 지역') if code else ('지도 전체' if code is None else '미분류')} · {totals[code]:,}개" for code in regions])
            region.current(selected)
            rows.sort(key=lambda row:(-sum(p.get('reward_count',1) for p in row[1]),row[0]))
            for i,(key,items) in enumerate(rows):
                name=names.get(key,'공식 지도')
                if name=='공식 지도':name=str(key)
                tree.insert('','end',iid=str(i),values=(f'{i+1}. {name}',sum(p.get('reward_count',1) for p in items)))
            status.configure(text=f'미등록 수집품 {totals[regions[selected]]:,}개  ·  {len(rows):,}개 구역')
            if rows:
                index=next((i for i,(key,_) in enumerate(rows) if key==keep),0)
                tree.selection_set(str(index))
                tree.see(str(index))
        def ready(data,places,error):
            if DISTRIBUTION_MAPS[world.get()]==2:
                regions.extend(sorted({p.get('area_id') or 0 for items in data.values() for p in items}))
            groups.update(data)
            names.update(places)
            refresh.configure(state='normal')
            for box in (world,kind,layer,region):box.configure(state='readonly')
            if error:status.configure(text='조회 실패 · 지도 로그인과 연결을 확인하세요. '+error[:120])
            else:rank()
        def load(event=None):
            regions[:]=[None]
            region.current(0)
            groups.clear()
            names.clear()
            rank()
            status.configure(text='선택한 지도 마킹 내역을 확인하고 있습니다…')
            refresh.configure(state='disabled')
            for box in (world,kind,layer,region):box.configure(state='disabled')
            self.remaining_token=object()
            self.recognize_jobs.put(('remaining',self.remaining_token,DISTRIBUTION_MAPS[world.get()]))
        def close():
            self.remaining_token=None
            self.remaining_ready=None
            win.destroy()
        self.remaining_ready=ready
        win.protocol('WM_DELETE_WINDOW',close)
        tree.bind('<<TreeviewSelect>>',select)
        world.bind('<<ComboboxSelected>>',load)
        for box in (kind,layer,region):box.bind('<<ComboboxSelected>>',rank)
        refresh.configure(command=load)
        load()

    def show_patch_notes(self):
        messagebox.showinfo(f'패치노트 · v{APP_VERSION}',PATCH_NOTES,parent=self.ui)

    def request_map_update(self):
        if self.map_update_pending or self.closing:return
        self.map_update_pending=True
        self.map_menu.entryconfigure('지도 업데이트',state='disabled')
        self.status.set('지도 업데이트 대기 중 — 캡처는 저장되며 업데이트 후 인식합니다.')
        self.notice_text.configure(text='지도 업데이트 대기 중…')
        self.notice_text.pack(side='left')
        self.recognize_jobs.put('update_map')

    def read_event(self,file):
        with self.storage_lock:
            return capture_metadata(file)

    def write_event(self,file,updates):
        with self.storage_lock:
            record=capture_metadata(file)
            record.update(updates)
            atomic_json(file.with_suffix('.json'),record)

    def shared_start(self,file,target,op):
        with self.storage_lock:
            for path in CAPTURES.glob('*_KST_*.json'):
                if path==file.with_suffix('.json'):continue
                state=json.loads(path.read_text(encoding='utf8')).get('registration',{})
                other=state.get('target') or {}
                if other.get('map')!=target['map'] or not other.get('link_starts') or other.get('start_pin'):continue
                if op['site'] not in state.get('confirmed_maps',[]):continue
                info=(reward_for(other) or {}).get('location',{})
                if op['site']=='official' and op['id'] in info.get('starts',[]):return True
                if op['site']=='gamedot' and any([op['pin'],op['point']]==r[:2] for r in info.get('game_starts',[])):return True
        return False

    def reserved_points(self,file,map_id,marked_only=False):
        reserved=set()
        with self.storage_lock:
            for other in CAPTURES.glob('*_KST_*.json'):
                if other==file.with_suffix('.json'):
                    continue
                record=json.loads(other.read_text(encoding='utf8'))
                target=record.get('registration',{}).get('target')
                state=record.get('registration',{})
                sites=state.get('confirmed_maps') if state.get('status')=='marked' else state.get('destinations')
                if sites is None:sites=['official']
                if not set(sites).intersection(enabled_maps(getattr(self,'settings',{}))):continue
                undone=state.get('status')=='unmarked'
                if marked_only and record.get('registration',{}).get('status')!='marked':continue
                if target and target['map']==map_id and not undone:
                    reserved.add(target['id'])
        return reserved

    async def undo_latest(self,kind,session):
        candidates=[]
        with self.lock:
            for path in CAPTURES.glob('*_KST_*.json'):
                record=self.read_event(path.with_suffix('.png'))
                state=record.get('registration',{})
                eligible=state.get('status')=='marked' or (state.get('action')=='unmark' and state.get('status')!='unmarked')
                eligible=eligible or bool(state.get('confirmed_maps'))
                partial={op['site'] for op in state.get('operations',[]) if op.get('done') and not op.get('undone')}
                eligible=eligible or bool(partial)
                if record.get('kind')!=kind or not eligible or not state.get('target'):continue
                if not (partial|set(state.get('confirmed_maps',['official']))) & set(enabled_maps(getattr(self,'settings',{}))):continue
                if record.get('queue_state') in ('held','deleted'):continue
                completed=path.stat().st_mtime
                if state.get('marked_at'):
                    try:completed=datetime.fromisoformat(state['marked_at']).timestamp()
                    except (ValueError,TypeError):pass
                candidates.append((completed,path.name,path.with_suffix('.png')))
            if not candidates:
                self.messages.put(('info','등록 해제: '+KIND_NAMES[kind]+'의 최근 등록이 없습니다.'))
                return
            file=max(candidates)[2]
            self.processing=file
        try:
            self.messages.put(('unmarking',KIND_NAMES[kind]+'의 최근 등록을 확인하고 있습니다.'))
            state=await session.unregister(file,self.read_event,self.write_event,self.shared_start)
            if state.get('status')=='unmarked':
                self.messages.put(('unmarked',collectible_name(state['target'])+f' · 핀 {state["target"]["id"]}'))
            else:self.messages.put(('error',state.get('reason','등록 해제 확인 실패')))
        finally:
            with self.lock:self.processing=None
            self.messages.put(('refresh',''))

    async def process_capture(self,file,session):
        record=self.read_event(file)
        if record.get('queue_state') in ('held','deleted') or record.get('registration',{}).get('status')=='marked':
            return
        previous=record.get('registration',{})
        if getattr(session,'automatic',False) is True and (previous.get('action') or not previous.get('retry_at')
                or previous['retry_at']>time.time() or record.get('status')!='located'):
            return
        if previous.get('action')=='unmark':
            state=await session.unregister(file,self.read_event,self.write_event,self.shared_start)
            if state.get('status')=='unmarked':
                self.messages.put(('unmarked',collectible_name(state['target'])+f' · 핀 {state["target"]["id"]}'))
            else:self.messages.put(('error',state.get('reason','등록 해제 확인 실패')))
            self.cleanup()
            return
        if record.get('status')!='located':
            started=time.monotonic()
            result={'capture':file.name,'status':'failed','llm_calls':0,'recognition_version':APP_VERSION}
            self.messages.put(('info','위치 인식 중: '+file.name))
            try:
                work=CAPTURES/'.work'
                work.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=work) as temp_dir:
                    input_path=Path(temp_dir)/'frame.png'
                    options={'input_lock':self.storage_lock}
                    if getattr(self,'settings',{}).get('low_resource_mode',False):options['map_only']=True
                    result.update(recognize_layouts(file,input_path,notify=lambda text:self.messages.put(('info','위치 인식 중: '+text)),**options))
                if result['status']=='failed':
                    self.messages.put(('error','미등록: '+file.name+': '+result['error']))
            except Exception as exc:
                result['error']=str(exc)
                self.messages.put(('error','미등록: '+file.name+': '+str(exc)))
            finally:
                result['elapsed_seconds']=round(time.monotonic()-started,3)
                try:
                    with self.storage_lock:
                        existing=capture_metadata(file)
                        existing.pop('error',None)
                        existing.pop('location',None)
                        existing.pop('minimap_search',None)
                        existing.update(result)
                        atomic_json(file.with_suffix('.json'),existing)
                except Exception as exc:
                    self.messages.put(('error','인식 결과 저장 실패: '+str(exc)))
                    return
        record=self.read_event(file)
        if record.get('status')=='located' and record.get('register_requested'):
            automatic=getattr(session,'automatic',False) is True
            if not automatic:self.messages.put(('located','선택한 지도에 저장됐는지 확인하고 있습니다.'))
            began=time.monotonic()
            state=await session.register(file,self.read_event,self.write_event,self.reserved_points,
                registered=lambda file,map_id:self.reserved_points(file,map_id,marked_only=True))
            self.messages.put(('info',f"좌표 확인 후 등록 처리 {time.monotonic()-began:.2f}초 · {state.get('status','')}"))
            if hasattr(self,'retry_due'):
                with self.lock:
                    self.retry_due.pop(file,None)
                    if state.get('retry_at') and state['status']=='unregistered':
                        self.retry_due[file]=(state['retry_at'],state['retry_maps'])
            for site in state.get('confirmed_maps',[]):
                if site not in previous.get('confirmed_maps',[]):self.messages.put(('map_status',(site,'연결됨')))
            for site,label in MAP_NAMES.items():
                if label+' 로그인' in state.get('reason',''):
                    self.messages.put(('map_status',(site,'미연결')))
                    self.login_ready.clear()
                elif label+' 서버 혼잡' in state.get('reason',''):
                    self.messages.put(('map_status',(site,'서버 혼잡')))
                elif label+' 서버 오류' in state.get('reason',''):
                    self.messages.put(('map_status',(site,'서버 오류')))
                elif label+' 응답 확인 실패' in state.get('reason',''):
                    self.messages.put(('map_status',(site,'확인 실패')))
            if state['status']=='marked':
                if hasattr(self,'login_ready') and not self.login_ready.is_set() and set(enabled_maps(getattr(self,'settings',{})))<=set(state.get('confirmed_maps',[])):
                    self.login_ready.set()
                    self.messages.put(('setup_complete','선택한 지도에 등록을 확인했습니다.'))
                target=state['target']
                plane='지하' if target['underground'] else '지상'
                preview=None
                try:
                    preview=await asyncio.to_thread(marked_map_preview,target,record['location'])
                except Exception:
                    pass
                place='공식 지도'
                try:
                    place=await asyncio.wait_for(asyncio.to_thread(collectible_place,target),timeout=2)
                except Exception:
                    pass
                text=f'{collectible_name(target)} · 약 {target["distance"]:.1f}m\n{place} · {plane}'
                if state.get('confirmed_maps') and 'gamedot' in state['confirmed_maps']:
                    text+='\n'+' · '.join(MAP_NAMES[site] for site in state['confirmed_maps'])
                if target.get('start_pin'):text='시작점 · '+text
                linked=sum(bool(op.get('start')) for op in state.get('operations',[]))
                if linked:text+=f' · 시작점 {linked}개'
                if state.get('estimate'):text+=' · 배치 추정'
                if state.get('notice'):text+='\n'+state['notice']
                if preview is not None and target['underground'] and not preview.info.get('underground_layer'):
                    text+='\n지상 지도 기준 위치'
                self.messages.put(('registered',{'text':text,'preview':preview}))
            else:
                reason=state.get('reason','저장 확인 실패')
                if state.get('retry_at'):
                    self.messages.put(('info' if automatic else 'error',reason+' · 자동 재시도 대기'))
                elif reason in ('이미 마킹되었습니다','이미 마킹되었을수 있습니다'):
                    self.messages.put(('info',reason))
                elif any(o.get('done') for o in state.get('operations',[])):
                    ops=state['operations']
                    self.messages.put(('error',f"일부 등록 {sum(bool(o.get('done')) for o in ops)}/{len(ops)} · "+reason))
                elif state.get('confirmed_maps'):self.messages.put(('error','일부 등록: '+reason))
                else:self.messages.put(('error','미등록: '+reason))
        self.cleanup()

    def pending_files(self, only_unprocessed=False):
        files={p.with_suffix('.png') for p in CAPTURES.glob('*_KST_*.json')}|set(CAPTURES.glob('*_KST_*.png'))
        for file in sorted(files):
            try:
                record=capture_metadata(file)
                if record.get('queue_state') in ('held','deleted'):
                    continue
                status=record.get('status','pending')
                registration=record.get('registration',{})
                if registration.get('action')=='unmark':
                    wanted=registration.get('status')!='unmarked'
                elif record.get('register_requested'):
                    wanted=registration.get('status')!='marked'
                    if only_unprocessed:
                        if registration.get('retry_at') or (registration.get('pending_maps') and registration.get('status')=='unregistered'):continue
                        wanted=wanted and (status=='pending' or (status=='located' and (registration.get('status') in ('pending','sending') or bool(registration.get('target')))))
                else:
                    wanted=status=='pending' if only_unprocessed else status!='located'
            except (ValueError,OSError):
                wanted=True
            if wanted:
                yield file

    def retry(self):
        for file in self.pending_files():
            self.enqueue(file)

    def update_key_text(self):
        text='     '.join(f'{self.settings["bindings"][k]}  {name}' for k,name in KIND_NAMES.items())+'\nCtrl+각 단축키: 최근 등록 해제'
        if self.settings.get('low_resource_mode',False):text+='\n저사양 모드: 전체 지도에서만 인식'
        sites=enabled_maps(self.settings)
        if sites!=['official']:text+='\n등록 지도 · '+(' + '.join(MAP_NAMES[k] for k in sites) or '모두 OFF')
        self.key_text.set(text)
        for kind,badge in getattr(self,'key_badges',{}).items():badge.configure(text=self.settings['bindings'][kind])
        if hasattr(self,'map_feedback'):self.render_home()

    def binding_menu(self):
        if getattr(self,'binding_window',None) and self.binding_window.winfo_exists():
            self.binding_window.lift()
            return
        dialog=self.binding_window=tk.Toplevel(self.ui)
        dialog.title('키·알림·인식 설정')
        dialog.configure(bg='white')
        dialog.transient(self.ui)
        panel=ttk.LabelFrame(dialog,text='계정 연결',padding=10)
        panel.grid(row=0,column=2,rowspan=15,sticky='new',padx=14,pady=8)
        def check(sites,visible=False):
            if any(v.get() in ('로그인 중','창 닫기 대기','확인 중…') for v in self.map_status.values()):return
            for site in sites:self.map_status[site].set('로그인 중' if visible else '확인 중…')
            connection_event('queued',login=visible,official='official' in sites,gamedot='gamedot' in sites)
            self.recognize_jobs.put(('connections',list(sites),visible))
        def save_choice(key,value,display):
            updated=dict(self.settings)
            updated[key]=value.get()
            try:
                atomic_json(SETTINGS,updated)
            except OSError as exc:
                value.set(self.settings[key])
                display()
                messagebox.showerror('지도 설정 저장 실패',str(exc),parent=dialog)
                return
            self.settings=updated
            display()
            self.update_key_text()
        def map_row(site,row):
            line=ttk.Frame(panel)
            line.grid(row=row,column=0,sticky='ew',pady=4)
            ttk.Label(line,text=MAP_NAMES[site],width=15).pack(side='left')
            ttk.Label(line,textvariable=self.map_status[site],width=10).pack(side='left')
            ttk.Button(line,text='로그인',style='Quiet.TButton',width=7,command=lambda:check([site],True)).pack(side='left')
        map_row('gamedot',0)
        map_row('official',2)
        ttk.Separator(panel).grid(row=3,column=0,sticky='ew',pady=10)
        ttk.Label(panel,text='로그인 후 전용 Chrome 창을 닫으세요.').grid(row=4,column=0,sticky='w')
        def export_log():
            target=filedialog.asksaveasfilename(parent=dialog,title='이번 실행의 연결 진단 로그 저장',
                initialfile=time.strftime('map-login-%Y%m%d-%H%M%S.txt'),defaultextension='.txt',
                filetypes=[('텍스트 파일','*.txt')])
            if not target:return
            try:
                Path(target).write_text(connection_report(APP_VERSION),encoding='utf8')
            except OSError:
                messagebox.showerror('저장 실패','쓰기 가능한 다른 폴더를 선택하세요.',parent=dialog)
                return
            messagebox.showinfo('진단 로그 저장 완료','이번 실행의 연결 기록을 저장했습니다. 자동으로 전송되지 않습니다.',parent=dialog)
        actions=ttk.Frame(panel)
        actions.grid(row=5,column=0,pady=(12,0))
        ttk.Button(actions,text='연결 상태 새로고침',style='Quiet.TButton',command=lambda:check(MAP_NAMES)).pack(side='left')
        ttk.Button(actions,text='진단 로그 저장',style='Quiet.TButton',command=export_log).pack(side='left',padx=(6,0))
        options=ttk.LabelFrame(panel,text='상자 위치 탐색 · 즉시 저장',padding=8)
        options.grid(row=6,column=0,sticky='ew',pady=4)
        basis=tk.StringVar(dialog,value=self.settings['search_basis'])
        starts=tk.BooleanVar(dialog,value=self.settings['link_starts'])
        for n,(code,label) in enumerate([('both','양쪽 활용'),('official','공식맵 우선'),('gamedot','맵스 우선')]):
            ttk.Radiobutton(options,text=label,value=code,variable=basis,
                command=lambda:save_choice('search_basis',basis,lambda:None)).grid(row=0,column=n,padx=3)
        ttk.Checkbutton(options,text='보상에 연결된 시작점 함께 마킹',variable=starts,
            command=lambda:save_choice('link_starts',starts,explain)).grid(row=1,column=0,columnspan=3,sticky='w',pady=5)
        recognize=tk.BooleanVar(dialog,value=self.settings['recognize_starts'])
        hint=tk.StringVar(dialog)
        def explain():
            hint.set('시작점은 별도 등록해야 합니다.' if not starts.get() else '')
        ttk.Checkbutton(options,text='시작점도 인식',variable=recognize,
            command=lambda:save_choice('recognize_starts',recognize,explain)).grid(row=2,column=0,columnspan=3,sticky='w')
        explain()
        ttk.Label(options,textvariable=hint).grid(row=3,column=0,columnspan=3,sticky='w')

        check(MAP_NAMES)
        ttk.Label(dialog,text='보조키 없는 단일 키 · 입력은 게임에도 전달됩니다.').grid(row=0,column=0,columnspan=2,padx=12,pady=8)
        choices={}
        for row,(kind,name) in enumerate(KIND_NAMES.items(),1):
            ttk.Label(dialog,text=name).grid(row=row,column=0,padx=12,pady=4)
            choices[kind]=tk.StringVar(value=self.settings['bindings'][kind])
            ttk.Combobox(dialog,textvariable=choices[kind],values=list(KEY_OPTIONS),state='readonly').grid(row=row,column=1,padx=12)
        hold=tk.StringVar(value=f'{self.settings["notification_hold"]:g}')
        fade=tk.StringVar(value=f'{self.settings["notification_fade"]:g}')
        ttk.Label(dialog,text='알림 표시 시간(초)').grid(row=4,column=0,padx=12,pady=4)
        ttk.Entry(dialog,textvariable=hold).grid(row=4,column=1,padx=12)
        ttk.Label(dialog,text='페이드 시간(초, 0=바로 닫기)').grid(row=5,column=0,padx=12,pady=4)
        ttk.Entry(dialog,textvariable=fade).grid(row=5,column=1,padx=12)
        exposure=tk.StringVar(value=f'{self.settings["hdr_exposure_percent"]:g}')
        ttk.Label(dialog,text='HDR 캡처 밝기(%, 낮을수록 어둡게)').grid(row=8,column=0,padx=12,pady=4)
        exposure_entry=ttk.Entry(dialog,textvariable=exposure)
        exposure_entry.grid(row=8,column=1,padx=12)
        inverse=tk.BooleanVar(value=self.settings['hdr_inverse_enabled'])
        def toggle_inverse():
            exposure_entry.configure(state='disabled' if inverse.get() else 'normal')
        ttk.Checkbutton(dialog,text='HDR 역보정 (기본 켜짐)',variable=inverse,command=toggle_inverse).grid(row=9,column=0,columnspan=2,padx=12,pady=4)
        toggle_inverse()
        ttk.Label(dialog,text='역보정을 끄면 캡처 밝기를 직접 조절할 수 있습니다.').grid(row=10,column=0,columnspan=2,padx=12,pady=4)
        low_resource=tk.BooleanVar(value=self.settings.get('low_resource_mode',False))
        ttk.Checkbutton(dialog,text='저사양 모드',variable=low_resource).grid(row=11,column=0,columnspan=2,padx=12,pady=4)
        ttk.Label(dialog,text='전체 지도만 인식하고 작업 후 브라우저를 닫습니다.',wraplength=420).grid(row=12,column=0,columnspan=2,padx=12,pady=4)
        def apply():
            values={k:v.get() for k,v in choices.items()}
            try:
                mapping=binding_map(values)
                hold_value,fade_value=float(hold.get()),float(fade.get())
                if not math.isfinite(hold_value) or hold_value<=0 or not math.isfinite(fade_value) or fade_value<0:
                    raise ValueError('표시 시간은 양수, 페이드 시간은 0 이상으로 입력하세요.')
                exposure_value=float(exposure.get())
                if not math.isfinite(exposure_value) or not 1<=exposure_value<=100:
                    raise ValueError('HDR 밝기는 1~100%로 입력하세요.')
                new=dict(self.settings,bindings=values,notification_hold=hold_value,notification_fade=fade_value,
                         hdr_exposure_percent=exposure_value,hdr_inverse_enabled=inverse.get(),
                         low_resource_mode=low_resource.get())
                atomic_json(SETTINGS,new)
                release_background=new['low_resource_mode'] and not self.settings.get('low_resource_mode',False)
                self.settings=new
                if release_background:self.recognize_jobs.put(None)
                self.keymap=mapping
                self.update_key_text()
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror('키 설정',str(exc),parent=dialog)
        ttk.Button(dialog,text='저장',style='Primary.TButton',width=10,command=apply).grid(row=13,column=0,columnspan=2,pady=8)
        ttk.Button(dialog,text='소리·캡처 대기시간 설정',style='Quiet.TButton',command=self.sound_menu).grid(row=14,column=0,columnspan=2,pady=4)

    def play_clip(self,clip,volume=None):
        try:
            value=clip_volume(self.settings,clip) if volume is None else audio_volume(volume)
            winsound.PlaySound(None,0)
            if value==0:return
            path=sound_path(clip)
            if value!=100:
                cache=SOUNDS/'.playback';cache.mkdir(exist_ok=True)
                self._audio_slot=1-getattr(self,'_audio_slot',0)
                target=cache/f'volume-{self._audio_slot}.wav'
                scale_wav(path,target,value);path=target
            winsound.PlaySound(str(path),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
        except (OSError,ValueError,RuntimeError,wave.Error) as exc:
            self.messages.put(('info','소리 재생 실패: '+str(exc)))

    def sound_menu(self):
        dialog=tk.Toplevel(self.ui)
        dialog.title('소리·캡처 대기시간 설정')
        dialog.transient(self.ui)
        master=tk.BooleanVar(value=self.settings['sound_enabled'])
        alert_volume=tk.DoubleVar(value=self.settings.get('alert_volume',self.settings.get('sound_volume',100)))
        capture_volume=tk.DoubleVar(value=self.settings.get('capture_volume',self.settings.get('sound_volume',100)))
        delay=tk.StringVar(value=f'{self.settings["capture_delay_ms"]:g}')
        ttk.Checkbutton(dialog,text='소리 켜기 (캡처·성공·실패)',variable=master).grid(row=0,column=0,columnspan=3,sticky='w',padx=12,pady=8)
        ttk.Label(dialog,text='키 입력 후 캡처 대기시간 (ms, 기본 300)').grid(row=1,column=0,columnspan=2,padx=12)
        ttk.Entry(dialog,textvariable=delay,width=9).grid(row=1,column=2,padx=12)
        ttk.Label(dialog,text='패드 → 키보드 UI 전환을 기다립니다. 1000ms = 1초').grid(row=2,column=0,columnspan=3,pady=6)
        volume_frame=ttk.Frame(dialog);volume_frame.grid(row=3,column=0,columnspan=3,sticky='ew',padx=12)
        for row,(label,variable) in enumerate([('등록 알림 볼륨',alert_volume),('캡처 알림 볼륨',capture_volume)]):
            ttk.Label(volume_frame,text=label).grid(row=row,column=0,sticky='w')
            ttk.Scale(volume_frame,from_=0,to=100,variable=variable,length=240).grid(row=row,column=1,padx=8)
            ttk.Spinbox(volume_frame,from_=0,to=100,textvariable=variable,width=6).grid(row=row,column=2)
            ttk.Label(volume_frame,text='%').grid(row=row,column=3)
        capture=tk.StringVar(value=self.settings['capture_sound'])
        frame=ttk.LabelFrame(dialog,text='캡처 알림 선택')
        frame.grid(row=4,column=0,columnspan=3,sticky='ew',padx=12,pady=8)
        for i,clip in enumerate(self.sound_bank.get('capture',[])):
            ttk.Radiobutton(frame,text=clip['name'],variable=capture,value=clip['id']).grid(row=i,column=0,sticky='w',padx=8)
            ttk.Button(frame,text='듣기',command=lambda c=clip:self.play_clip(c,capture_volume.get())).grid(row=i,column=1,padx=8)
        alerts=ttk.LabelFrame(dialog,text='등록 알림',padding=8)
        alerts.grid(row=5,column=0,columnspan=3,padx=12,pady=8,sticky='ew')
        for kind,title in [('registered','등록 완료 · 맑은 종'),('error','등록 실패 · 두 번 확인')]:
            clip=select_sound(self.sound_bank,{'sound_enabled':True},kind)
            ttk.Button(alerts,text=title,command=lambda c=clip:self.play_clip(c,alert_volume.get())).pack(side='left',padx=4)
        def save_sound():
            try:
                updated=dict(self.settings,sound_enabled=master.get(),alert_volume=audio_volume(alert_volume.get()),capture_volume=audio_volume(capture_volume.get()),capture_delay_ms=float(delay.get()),
                    capture_sound=capture.get())
                capture_delay(updated)
                if updated['capture_sound'] not in {c['id'] for c in self.sound_bank.get('capture',[])}:
                    raise ValueError('캡처 효과음을 선택하세요.')
                atomic_json(SETTINGS,updated);self.settings=updated
                winsound.PlaySound(None,0)
                dialog.destroy()
            except (ValueError,OSError) as exc:messagebox.showerror('소리 설정',str(exc),parent=dialog)
        ttk.Button(dialog,text='저장',command=save_sound).grid(row=7,column=0,columnspan=3,pady=12)

    def queue_records(self):
        latest=None
        files={p.with_suffix('.png') for p in CAPTURES.glob('*_KST_*.json')}|set(CAPTURES.glob('*_KST_*.png'))
        for file in sorted(files):
            try:
                record=self.read_event(file)
                state=record.get('queue_state','active')
                reg=record.get('registration',{})
                if state not in ('deleted','held') and not reg.get('action') and reg.get('target') and (reg.get('status')=='marked' or reg.get('confirmed_maps')):
                    try:when=datetime.fromisoformat(reg['marked_at']).timestamp()
                    except (KeyError,ValueError,TypeError):
                        when=datetime.strptime(file.name[:15],'%Y%m%d_%H%M%S').timestamp()
                    key=(when,file.name)
                    if not latest or key>latest[0]:latest=(key,record)
                if state=='deleted' or record.get('registration',{}).get('status')=='marked':
                    continue
                pending=record.get('status')!='located' or record.get('register_requested') or record.get('registration',{}).get('action')=='unmark'
                if pending or state=='held':
                    yield file,record
            except Exception as exc:
                yield file,{'status':'failed','error':'메타데이터 오류: '+str(exc)}

        if hasattr(self,'home'):
            self.latest=None
            if latest:
                key,record=latest
                stamp=datetime.fromtimestamp(key[0]).strftime('%m.%d   %H:%M')
                self.latest=stamp,record
                if getattr(self,'preview_key',None)!=key:
                    self.preview_key=key
                    self.recent_image=None
                    try:
                        image=marked_map_preview(record['registration']['target'],record['location'])
                        self.recent_image=ImageTk.PhotoImage(image.resize((192,108),Image.Resampling.LANCZOS),master=self.ui)
                    except (OSError,ValueError,KeyError,StopIteration):pass
            self.render_home()

    def refresh_queue(self):
        self.queue_reasons={}
        selected=set(self.queue_tree.selection())
        active=[]
        self.queue_tree.delete(*self.queue_tree.get_children())
        for file,record in self.queue_records():
            held=record.get('queue_state')=='held'
            if not held:active.append((file,record))
            if self.queue_view.get()=='대기' and held or self.queue_view.get()=='보관' and not held:
                continue
            state='보관' if held else ('미인식' if record.get('status')=='failed' else '미등록')
            with self.lock:
                if file in self.active:
                    state='처리 중' if file==self.processing else '처리 대기'
            registration=record.get('registration',{})
            reason=registration.get('reason') or record.get('error','')
            if not held and state=='미등록' and registration.get('retry_at'):
                due=datetime.fromtimestamp(registration['retry_at']).strftime('%H:%M:%S')
                reason=f'{due} 재시도 · '+reason
                state='자동 대기' if set(registration['retry_maps']).intersection(enabled_maps(self.settings)) else '지도 OFF'

            target=record.get('registration',{}).get('target')
            name=collectible_name(target) if target else KIND_NAMES.get(record.get('kind'),'—')
            self.queue_reasons[file.name]=reason
            if state in ('자동 대기','지도 OFF'):
                reason=' · '.join(MAP_NAMES[s] for s in registration['retry_maps'])+('  '+due+' 재시도' if state=='자동 대기' else '  등록 꺼짐')
            elif len(reason)>18:reason=reason[:17]+'…'
            stamp=file.stem
            if re.match(r'^\d{8}_\d{6}',stamp):stamp=f'{stamp[4:6]}/{stamp[6:8]}  {stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}'
            self.queue_tree.insert('', 'end',iid=file.name,text=stamp,values=(name,state,reason),tags=(state,))
            if file.name in selected:
                self.queue_tree.selection_add(file.name)

        size=len(self.queue_tree.get_children())
        self.queue_count.set(f'{size}건' if size else '표시할 항목이 없습니다.')

        self.queue_selection()
        if size:self.bulk.pack(side='right')
        else:self.bulk.pack_forget()
        self.retry_file=None
        self.retry_one.pack_forget()
        if active:
            file,record=active[-1]
            last=record.get('registration',{})
            pending=last.get('retry_maps',[])
            item=KIND_NAMES.get(record.get('kind'),'수집품')
            if file in self.active:msg='처리 중…'
            elif last.get('status')=='pending' and record.get('status')=='pending':msg='위치 확인 중…'
            elif pending and last.get('retry_at'):
                sites=' · '.join(MAP_NAMES[s] for s in pending)
                due=datetime.fromtimestamp(last['retry_at']).strftime('%H:%M:%S')
                msg=f'{sites}   {due} 자동 재시도' if set(pending)&set(enabled_maps(self.settings)) else sites+' 등록 꺼짐'
            elif record.get('status')=='failed':msg=f'{item} · 위치 미인식'
            elif last.get('status')=='sending':msg='지도에 저장 중…'
            else:msg='등록 대기 중'
            self.rule.grid()
            self.notice_text.configure(text=msg)
            self.notice_text.pack(side='left')
            self.queue_link.configure(text=f'대기열 {len(active)}건')
            self.queue_link.pack(side='right')
            if (len(active)==1 and file not in self.active and not last.get('retry_at') and
                    (record.get('status')=='failed' or last.get('status')=='unregistered') and
                    not last.get('action') and '로그인' not in last.get('reason','')):
                self.retry_file=file
                self.retry_one.configure(state='normal')
                self.retry_one.pack(side='right',padx=(0,6))
                if record.get('status')!='failed':self.notice_text.configure(text=f'{item} · 등록 실패')
        else:
            self.notice_text.pack_forget()
            self.queue_link.pack_forget()

    def act_on_file(self,file,action):
        with self.lock:
            if file==self.processing:
                return False
            with self.storage_lock:
                record=capture_metadata(file)
                if record.get('queue_state')=='deleted' or record.get('registration',{}).get('status')=='marked':
                    return False
                if hasattr(self,'retry_due'):self.retry_due.pop(file,None)
                if action=='retry':
                    record['queue_state']='active'
                    if record.get('status')=='failed':
                        record['recognition_ui']='auto'
                    registration=record.get('registration')
                    if registration is not None:
                        registration['max_distance']=self.max_distance
                    atomic_json(file.with_suffix('.json'),record)
                else:
                    record['queue_state']=action
                    atomic_json(file.with_suffix('.json'),record)
        if action=='retry':
            self.enqueue(file)
        elif action=='deleted':
            self.recognize_jobs.put(('delete',file))
        else:
            self.recognize_jobs.put(None)
        return True

    def queue_action(self,action,all_items=False):
        names=self.queue_tree.get_children() if all_items else self.queue_tree.selection()
        if not names:
            self.status.set('목록에서 처리할 항목을 선택하세요.')
            return
        if action=='retry' and self.max_distance is None:
            messagebox.showerror('거리 제한','양수 거리 제한을 입력하세요.')
            return
        if action=='deleted' and not messagebox.askyesno('큐 항목 삭제',f'{len(names)}개 항목의 캡처·보관 이미지를 삭제합니다.\n공식 지도는 변경하지 않습니다. 삭제할까요?'):
            return
        done=0
        for name in names:
            try:
                done+=self.act_on_file(CAPTURES/name,action)
            except Exception as exc:
                self.messages.put(('error',str(exc)))
        self.status.set(f'{done}/{len(names)}개 요청 처리. 현재 인식·등록 중인 항목은 완료 후 조작할 수 있습니다.')
        self.refresh_queue()

    def preview_selected(self):
        selection=self.queue_tree.selection()
        if selection:
            file=CAPTURES/selection[0]
            record=self.read_event(file)
            path=(CAPTURES/record['archive']['preview']) if record.get('archive') else file
            if path.resolve().is_relative_to(CAPTURES.resolve()) and path.exists():
                os.startfile(path)

    def distance_changed(self,*args):
        try:
            value=float(self.distance_text.get())
            self.max_distance=value if math.isfinite(value) and value>0 else None
            if self.max_distance is not None:
                self.settings['max_distance']=self.max_distance
                atomic_json(SETTINGS,self.settings)
        except ValueError:
            self.max_distance=None

    def cleanup(self):
        with self.storage_lock:
            report=maintain_storage(CAPTURES)
        if report['archived']:
            self.messages.put(('info',f'원본 {len(report["archived"])}장 축소 보관 완료'))
        for error in report['errors']:
            self.messages.put(('error','원본 보존: '+error))

    def schedule_cleanup(self):
        if not self.closing:
            self.recognize_jobs.put(None)
            self.ui.after(3600000,self.schedule_cleanup)

    def poll(self):
        self.retry_ready()
        while not self.messages.empty():
            kind,text=self.messages.get()
            if kind=='map_status':
                site,status=text
                self.map_status[site].set(status)
                self.render_home()
                if getattr(self,'sync_window',None) and self.sync_window.winfo_exists():self.sync_refresh()
                continue
            if kind=='sync':
                token,rows,message=text
                if token is getattr(self,'sync_token',None):self.sync_ready(rows,message)
                continue
            if kind=='remaining':
                token,*data=text
                if token is getattr(self,'remaining_token',None):self.remaining_ready(*data)
                continue
            preview=None
            if kind=='registered' and isinstance(text,dict):
                preview=text.get('preview')
                text=text['text']
            if kind in ('map_progress','map_done'):
                self.notice_text.configure(text=text)
                self.notice_text.pack(side='left')
                self.status.set(text)
                if kind=='map_done':
                    self.map_update_pending=False
                    self.map_menu.entryconfigure('지도 업데이트',state='normal')
            if kind=='setup_complete':
                self.settings['onboarding_complete']=True
                atomic_json(SETTINGS,self.settings)
                self.status.set(text)
                kind='info'
            elif kind=='setup_pending':
                self.status.set(text)
                kind='info'
            elif text.startswith('준비됨') and not self.login_ready.is_set():
                text='지도 로그인 후 단축키를 사용하세요.'
            if kind in ('refresh','saved','registered','unmarked','error'):self.queue_dirty=True
            if kind=='registered' and preview is not None:
                self.preview_key=None
            if kind=='refresh':
                continue
            payload=notification(kind,text)
            if payload:
                duration_scale=1.5 if kind=='registered' else 1.0
                self.toast.show(payload,self.settings['notification_hold']*duration_scale,
                                self.settings['notification_fade']*duration_scale,preview=preview)
            clip=select_sound(self.sound_bank,self.settings,kind) if kind!='error' or text.startswith('미등록') else None
            if clip:self.play_clip(clip)
            if payload or self.status.get()=='시작 중…':
                self.status.set((payload[0]+': '+payload[1]) if payload else text)
            self.log.configure(state='normal')
            self.log.insert('end',f'{datetime.now().strftime("%H:%M:%S")} {text}\n')
            self.log.see('end')
            self.log.configure(state='disabled')
            with (ROOT/'inspection/capture-runtime.log').open('a',encoding='utf8') as log:
                log.write(f'{datetime.now().isoformat()} {kind}: {text}\n')
        if self.queue_dirty:
            self.refresh_queue()
            self.queue_dirty=False
        if self.closing and not self.capture_jobs.unfinished_tasks and not self.recognize_jobs.unfinished_tasks:
            if not self.shutdown_sent:
                self.shutdown_sent=True
                self.recognize_jobs.put(False)
            elif self.worker_closed.is_set():
                self.ui.destroy()
                return
        self.ui.after(100,self.poll)

    def close(self):
        if getattr(self,'sync_cancel',None):self.sync_cancel.set()
        self.stop.set()
        self.closing=True
        self.status.set('대기 중인 캡처와 인식을 마친 뒤 종료합니다.')
        self.notice_text.configure(text=self.status.get())
        self.notice_text.pack(side='left')

    def run(self):
        self.ui.mainloop()


def distribution_self_test():
    """Offline components plus an anonymous browser; no game input or account writes."""
    from official_mark import async_playwright
    report={'components':{},'ok':False}
    try:
        tk_root=tk.Tk();tk_root.withdraw();tk_root.update();tk_root.destroy()
        report['components']['tk']=True
        from official_mark import reward_links
        report['components']['minimap_model']=bool(minimap_engine()[1])
        report['components']['reward_links']=len(reward_links())
        report['components']['reference']=(ROOT/'reward-reference.html').is_file()
        report['components']['timezone']=datetime.now(ZoneInfo('Asia/Seoul')).utcoffset().total_seconds()==32400
        bank=json.loads((SOUNDS/'manifest.json').read_text(encoding='utf8'))
        clips=bank['capture']
        for clip in clips:sound_path(clip)
        report['components']['audio_files']=len(clips)
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            frame=Path(temporary)/'blank.png';Image.new('RGB',(256,144)).save(frame)
            probe=subprocess.run([str(EXE),'--locate',str(frame)],cwd=EXE.parent,capture_output=True,timeout=120,creationflags=subprocess.CREATE_NO_WINDOW)
            report['components']['locator']=probe.returncode==2
            probe=subprocess.run([str(HDR_EXE)],capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
            report['components']['hdr_binary']=probe.returncode==1
            async def browser_probe():
                async with async_playwright() as runtime:
                    browser=await runtime.chromium.launch_persistent_context(str(Path(temporary)/'browser'),channel='chrome',headless=True)
                    value=await browser.pages[0].evaluate('6*7')
                    await browser.close()
                    return value==42
            report['components']['browser']=asyncio.run(browser_probe())
        report['ok']=all(report['components'].values())
    except Exception as exc:report['error']=str(exc)
    atomic_json(ROOT/'self-test.json',report)
    return 0 if report['ok'] else 1


if __name__=='__main__':
    if '--self-test' in sys.argv:sys.exit(distribution_self_test())
    try:
        if '--launch' in sys.argv and not C.windll.shell32.IsUserAnAdmin():
            launch = C.windll.shell32.ShellExecuteW
            launch.argtypes = [W.HWND, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_int]
            launch.restype = C.c_ssize_t
            result = launch(None, 'runas', sys.executable,
                            subprocess.list2cmdline(['-I', str(ROOT/'capture_app.py')]), str(ROOT), 1)
            if result <= 32:
                raise RuntimeError('관리자 권한 실행이 취소되었거나 실패했습니다. 시작 파일을 다시 실행하세요.')
            sys.exit(0)
        App().run()
    except Exception as exc:
        messagebox.showerror('원신 수집품 캡처',str(exc))
