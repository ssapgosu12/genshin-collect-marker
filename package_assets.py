from pathlib import Path
import importlib.metadata
import shutil
import sys
root=Path(__file__).resolve().parent
target=root/'dist/GenshinCollectMarker'
portable='--portable' in sys.argv
if portable:
    if sys.version_info[:2] != (3,12):
        raise RuntimeError('Build the portable runtime with Python 3.12 on Windows.')
    target=root/'dist/GenshinCollectMarker-portable'
    if target.exists():
        raise RuntimeError('Use an empty output directory to avoid including previous user data.')
    runtime=target/'python'
    runtime.mkdir(parents=True)
    base=Path(sys.base_prefix)
    for name in ['python.exe','pythonw.exe','python312.dll','python3.dll','LICENSE.txt']:
        shutil.copy2(base/name,runtime/name)
    for dll in base.glob('vcruntime*.dll'):
        shutil.copy2(dll,runtime/dll.name)
    for name in ['DLLs','Lib','tcl']:
        shutil.copytree(base/name,runtime/name,ignore=shutil.ignore_patterns(
            '__pycache__','site-packages','test','tests','idlelib','turtledemo','ensurepip'))
    packages=runtime/'Lib/site-packages'
    packages.mkdir()
    for name in ['numpy','opencv-python','Pillow','playwright','pyee','greenlet','typing_extensions','tzdata']:
        distribution=importlib.metadata.distribution(name)
        for entry in distribution.files or []:
            if '..' in entry.parts or entry.is_absolute() or entry.suffix=='.pyc':
                continue
            destination=packages/entry
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(distribution.locate_file(entry),destination)
    # Keep imports local to the shipped runtime, including when another Python is installed.
    (runtime/'python312._pth').write_text('Lib\nDLLs\nLib/site-packages\n..\n',encoding='utf8')
    for name in ['capture_app.py','official_mark.py']:
        shutil.copy2(root/name,target/name)
    (target/'Start Capture.cmd').write_text(
        '@echo off\ncd /d "%~dp0"\n"%~dp0python\\pythonw.exe" -I "%~dp0capture_app.py" --launch %*\n',
        encoding='ascii')
for relative in ['build-work/capture-hdr.exe','upstream-genshin-overlay/build/Release/genshin-overlay.exe','upstream-genshin-overlay/zoombar_template.png']:
    source=root/relative
    if not source.is_file():raise FileNotFoundError(source)
    destination=target/relative;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,destination)
# Only the reviewed application effects are distributed.
allowed={'capture/'+name+'.wav' for name in ('bell','double','pop','shutter','sparkle')}
import json
manifest=json.loads((root/'sounds/manifest.json').read_text(encoding='utf8'))
if set(manifest)!={'capture'} or {v['file'] for v in manifest['capture']}!=allowed:
    raise RuntimeError('Unexpected alert assets')
for name in sorted(allowed|{'manifest.json'}):
    dest=target/'sounds'/name
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(root/'sounds'/name,dest)
for relative in ['upstream-genshin-overlay/build/Release/map_data','THIRD_PARTY_LICENSES']:
    shutil.copytree(root/relative,target/relative,dirs_exist_ok=True,ignore=shutil.ignore_patterns('.playback','map-index.bin.gz','published-index.json'))
for name in ['README.md','LICENSE','THIRD_PARTY_NOTICES.md','reward-links.json','reward-reference.html']:shutil.copy2(root/name,target/name)
templates=root/'map-overlay-templates.npz'
if templates.is_file():shutil.copy2(templates,target/templates.name)
model=(target if portable else target/'_internal')/'minimap_model'
model.mkdir(parents=True,exist_ok=True)
for name in ['maps.json','net.npz','points.npz','underground.npz']+(['hd_predict.py'] if portable else []):
    shutil.copy2(root/'minimap_model'/name,model/name)
shutil.copytree(root/'docs/images',target/'docs/images',dirs_exist_ok=True)
print(target)
