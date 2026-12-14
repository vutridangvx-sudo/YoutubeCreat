"""Render a cut-only local draft. Requires FFmpeg, reviewed assets, no extra layers."""
import argparse, json, subprocess, tempfile
from pathlib import Path
from validate_job import validate


def run(args): subprocess.run(['ffmpeg','-hide_banner','-v','error','-nostdin','-y',*args],check=True)
def render(root,out):
    root=Path(root).resolve(); out=Path(out).resolve()
    errors=validate(root)
    if errors: raise ValueError('BLOCKED:\n'+'\n'.join(errors))
    read=lambda n:json.loads((root/n).read_text(encoding='utf-8-sig'))
    tl=read('timeline.json'); assets={a['id']:a for a in read('assets.json')['assets']}
    if tl.get('extra_asset_ids'): raise ValueError('Extra layers declared; use full renderer, not cut-only preview')
    if out.exists(): raise ValueError('Output exists; use a new version path')
    if out.suffix.lower()!='.mp4': raise ValueError('Output must be .mp4')
    out.parent.mkdir(parents=True,exist_ok=True)
    w,h,f=tl['width'],tl['height'],tl['fps']; scale=f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={f},format=yuv420p'
    with tempfile.TemporaryDirectory(prefix='rvd-') as td:
        tmp=Path(td); files=[]
        for i,s in enumerate(tl['shots']):
            a=assets[s['asset_id']]; src=root/a['path']; d=s['end_s']-s['start_s']; dest=tmp/f'{i:05d}.mp4'
            frames=round(s['end_s']*f)-round(s['start_s']*f)
            if frames<=0: raise ValueError(f"Shot {s['shot_id']} shorter than one output frame")
            base=['-loop','1','-i',str(src)] if a['kind']=='image' else ['-ss',str(s['source_in_s']),'-i',str(src)]
            run([*base,'-frames:v',str(frames),'-an','-vf',scale+',tpad=stop_mode=clone:stop_duration=0.1','-c:v','libx264','-preset','fast','-crf','20','-threads','2',str(dest)])
            files.append(dest.name)
        listing=tmp/'list.txt'; listing.write_text(''.join(f"file '{n}'\n" for n in files),encoding='utf-8')
        vo=root/assets[tl['narration_asset_id']]['path']; intermediate=tmp/'preview.mp4'
        run(['-f','concat','-safe','1','-i',str(listing),'-i',str(vo),'-map','0:v:0','-map','1:a:0','-c:v','copy','-af','apad','-t',str(tl['duration_s']),'-c:a','aac','-b:a','160k','-movflags','+faststart',str(intermediate)])
        # Copy only after complete encode; do not overwrite a concurrently created output.
        with out.open('xb') as dst, intermediate.open('rb') as src:
            import shutil; shutil.copyfileobj(src,dst)
    print(f'DRAFT_ONLY: {out}; visual/audio review still required')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('job_dir',type=Path); p.add_argument('output',type=Path); a=p.parse_args(); render(a.job_dir,a.output)
