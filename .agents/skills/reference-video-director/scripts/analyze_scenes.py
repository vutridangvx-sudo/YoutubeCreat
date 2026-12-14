"""Local, permitted video scene candidates and visual samples; no semantic inference."""
import argparse, json, re, shutil, subprocess
from pathlib import Path


def analyze(src, out, threshold=.3, max_shots=150):
    if not src.is_file(): raise ValueError('Local video file required')
    if out.exists() and any(out.iterdir()): raise ValueError('Choose an empty output directory')
    for binary in ('ffmpeg','ffprobe'):
        if not shutil.which(binary): raise ValueError(f'{binary} missing from PATH')
    out.mkdir(parents=True, exist_ok=True)
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(src)],text=True))
    dur=float(info['format']['duration'])
    if dur<=0 or not any(s.get('codec_type')=='video' for s in info['streams']): raise ValueError('Expected a finite video')
    proc=subprocess.run(['ffmpeg','-hide_banner','-nostdin','-i',str(src),'-an','-vf',f"select='gt(scene,{threshold})',showinfo",'-f','null','-'],capture_output=True,text=True,check=True)
    cuts=sorted({round(float(x),3) for x in re.findall(r'pts_time:([0-9]+(?:\.[0-9]+)?)',proc.stderr) if 0.02<float(x)<dur-.02})
    bounds=[0.0]+cuts+[round(dur,3)]
    shots=[{'id':f'R{i+1:04d}','start_s':a,'end_s':b,'duration_s':round(b-a,3),'samples':[]} for i,(a,b) in enumerate(zip(bounds,bounds[1:]))]
    n=len(shots); chosen=range(n) if n<=max_shots else sorted({round(i*(n-1)/(max_shots-1)) for i in range(max_shots)})
    for i in chosen:
        s=shots[i]; a=s['start_s']; b=s['end_s']
        for suffix, frac in [('start',.1),('mid',.5),('end',.9)]:
            t=a+(b-a)*frac; name=f"{s['id']}-{suffix}.jpg"
            subprocess.run(['ffmpeg','-v','error','-nostdin','-ss',f'{t:.4f}','-i',str(src),'-frames:v','1','-vf','scale=640:-2','-q:v','3',str(out/name)],check=True)
            if (out/name).is_file(): s['samples'].append({'timestamp_s':round(t,4),'path':name})
    result={'status':'CANDIDATE_ONLY','source_file':src.name,'duration_s':dur,'scene_threshold':threshold,'detected_shots':n,'sampled_shots':sum(bool(s['samples']) for s in shots),'shots':shots,'warning':'Visual review required; cuts and stills are not semantic evidence on their own.'}
    (out/'scene-index.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('video',type=Path); p.add_argument('output_dir',type=Path); p.add_argument('--threshold',type=float,default=.3); p.add_argument('--max-shots',type=int,default=150); a=p.parse_args()
    if not 0<a.threshold<1 or a.max_shots<2: p.error('threshold must be in (0,1); max-shots >=2')
    r=analyze(a.video.resolve(),a.output_dir.resolve(),a.threshold,a.max_shots); print(f"CANDIDATE_ONLY: {r['detected_shots']} cuts/segments, {r['sampled_shots']} sampled; review required")

if __name__=='__main__': main()
