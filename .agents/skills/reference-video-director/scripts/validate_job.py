"""Validate job files, declared rights/evidence, timing and actual local media; not legal or visual certification."""
import argparse, hashlib, json, math, re, subprocess
from datetime import date
from pathlib import Path


def number(x): return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
def sha256(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()
def probe(path):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)],text=True,stderr=subprocess.PIPE))
def media_duration(info): return float(info['format']['duration'])


def validate(root):
    root=Path(root).resolve(); errors=[]
    def require(condition,msg):
        if not condition: errors.append(msg)
        return condition
    def load(name):
        try:
            obj=json.loads((root/name).read_text(encoding='utf-8-sig'))
            if not isinstance(obj,dict): raise ValueError('expected object')
            return obj
        except Exception as e: errors.append(f'{name}: {e}'); return {}
    def file(rel,label):
        if not isinstance(rel,str) or not rel or Path(rel).is_absolute() or ':' in rel: errors.append(f'{label}: invalid relative path'); return None
        p=(root/rel).resolve()
        if root not in p.parents or not p.is_file(): errors.append(f'{label}: missing or outside job root: {rel}'); return None
        return p
    def rows(obj,key):
        v=obj.get(key)
        if not isinstance(v,list) or not all(isinstance(x,dict) for x in v): errors.append(f'{key}: expected object list'); return []
        return v
    def index(items,key,label):
        result={}
        for x in items:
            i=x.get(key)
            if not isinstance(i,str) or not i or i in result: errors.append(f'{label}: missing or duplicate ID {i}'); continue
            result[i]=x
        return result
    def nonempty(x): return isinstance(x,str) and bool(x.strip())
    def interval(a,b): return number(a) and number(b) and 0<=a<b
    manifest=load('assets.json'); plan=load('shot-list.json'); tl=load('timeline.json')
    assets=index(rows(manifest,'assets'),'id','assets'); planned=index(rows(plan,'shots'),'id','shot-list'); shots=rows(tl,'shots'); actual=index(shots,'shot_id','timeline')
    require(bool(assets),'No assets'); require(bool(shots),'No timeline shots'); require(set(planned)==set(actual),'Shot-list and timeline IDs differ')
    fps=tl.get('fps'); duration=tl.get('duration_s')
    if not require(number(fps) and 1<=fps<=120,'Invalid fps'): fps=30
    tol=1/fps+1e-6
    if not require(number(duration) and duration>0,'Invalid duration_s'): duration=0
    for k in ('width','height'):
        v=tl.get(k); require(isinstance(v,int) and not isinstance(v,bool) and 2<=v<=8192 and v%2==0,f'Invalid {k}')
    measured={}
    for aid,a in assets.items():
        label=f'asset {aid}'; kind=a.get('kind'); p=file(a.get('path'),label)
        require(kind in ('video','image','audio','font','data','graphic','other'),f'{label}: invalid kind')
        for k in ('creator','source_url'): require(nonempty(a.get(k)),f'{label}: missing {k}')
        h=a.get('sha256'); require(isinstance(h,str) and bool(re.fullmatch('[a-f0-9]{64}',h)),f'{label}: invalid sha256')
        if p: require(sha256(p)==h,f'{label}: file hash mismatch')
        rights=a.get('rights'); rights=rights if isinstance(rights,dict) else {}
        require(rights.get('status')=='PASS',f'{label}: rights not PASS')
        for k in ('commercial','adaptation','download','distribution'): require(rights.get(k) is True,f'{label}: missing rights {k}')
        for k in ('license','license_url','checked_at'): require(nonempty(rights.get(k)),f'{label}: missing rights {k}')
        require(rights.get('third_party_clearance') in ('cleared','not_applicable'),f'{label}: third party rights unclear')
        file(rights.get('evidence_path'),f'{label} rights evidence')
        try:
            checked=date.fromisoformat(rights.get('checked_at','')); require(checked<=date.today(),f'{label}: rights checked in future')
            if rights.get('expires_at'): require(date.fromisoformat(rights['expires_at'])>=date.today(),f'{label}: rights expired')
        except (ValueError,TypeError): errors.append(f'{label}: invalid rights dates')
        require(isinstance(rights.get('attribution_required'),bool),f'{label}: missing attribution flag')
        if rights.get('attribution_required') is True: require(nonempty(rights.get('credit')),f'{label}: missing required credit')
        deps=a.get('depends_on',[])
        require(isinstance(deps,list) and all(isinstance(d,str) and d in assets and d!=aid for d in deps),f'{label}: invalid dependencies')
        if p and kind in ('video','image','audio'):
            try:
                inf=probe(p); target='audio' if kind=='audio' else 'video'; require(any(s.get('codec_type')==target for s in inf['streams']),f'{label}: missing {target} stream')
                if kind in ('audio','video'):
                    measured[aid]=media_duration(inf); require(number(measured[aid]) and measured[aid]>0,f'{label}: bad media duration')
                    if kind=='video':
                        d=a.get('duration_s'); require(number(d) and abs(d-measured[aid])<=max(.1,tol),f'{label}: declared duration differs from file')
            except Exception as e: errors.append(f'{label}: probe failed: {e}')
        if kind=='video':
            vr=a.get('viewed_ranges'); d=measured.get(aid,0)
            require(isinstance(vr,list) and bool(vr) and all(isinstance(r,list) and len(r)==2 and interval(*r) and r[1]<=d+tol for r in vr),f'{label}: invalid viewed_ranges')
    # Dependency cycles make provenance ambiguous.
    def visit(aid,stack,done):
        if aid in stack: errors.append(f'asset dependency cycle: {aid}'); return
        if aid in done: return
        deps=assets[aid].get('depends_on',[])
        if isinstance(deps,list):
            for d in deps:
                if isinstance(d,str) and d in assets: visit(d,stack|{aid},done)
        done.add(aid)
    done=set()
    for aid in assets: visit(aid,set(),done)
    vo=tl.get('narration_asset_id'); require(isinstance(vo,str) and vo in assets and assets[vo].get('kind')=='audio','Missing narration audio')
    if isinstance(vo,str) and vo in measured: require(abs(measured[vo]-duration)<=max(.1,tol),'Narration duration mismatch')
    extras=tl.get('extra_asset_ids',[]); require(isinstance(extras,list) and all(isinstance(d,str) and d in assets for d in extras),'Invalid extra assets')
    prev=0
    for s in shots:
        sid=s.get('shot_id'); lab=f'shot {sid}'; a=s.get('start_s'); b=s.get('end_s'); aid=s.get('asset_id')
        if not require(interval(a,b),f'{lab}: invalid interval'): continue
        require(abs(a-prev)<=tol,f'{lab}: timeline gap/overlap or wrong order'); prev=b
        p=planned.get(sid,{}) if isinstance(sid,str) else {}
        require(number(p.get('start_s')) and number(p.get('end_s')) and abs(p['start_s']-a)<=tol and abs(p['end_s']-b)<=tol,f'{lab}: plan timing mismatch')
        for k in ('narration','visual_job','subject','action','context','fallback'): require(nonempty(p.get(k)),f'{lab}: missing plan {k}')
        require(p.get('visual_mode') in ('evidence','illustrative','original_graphic'),f'{lab}: invalid visual mode')
        score=s.get('semantic_score'); require(number(score) and 80<=score<=100,f'{lab}: semantic score below 80 or invalid')
        require(s.get('reviewed_visual') is True and nonempty(s.get('visual_evidence')),f'{lab}: visual review missing')
        if not require(isinstance(aid,str) and aid in assets,f'{lab}: unknown asset'): continue
        asset=assets[aid]; kind=asset.get('kind'); require(kind in ('video','image'),f'{lab}: full-frame media must be rendered video/image')
        if kind=='video':
            i=s.get('source_in_s'); o=s.get('source_out_s')
            if not require(interval(i,o),f'{lab}: invalid source interval'): continue
            require(abs((o-i)-(b-a))<=tol,f'{lab}: source length mismatch'); require(o<=measured.get(aid,0)+tol,f'{lab}: source out of bounds')
            vr=asset.get('viewed_ranges',[])
            require(isinstance(vr,list) and any(isinstance(r,list) and len(r)==2 and interval(*r) and r[0]<=i+tol and r[1]>=o-tol for r in vr),f'{lab}: selected segment not reviewed')
    require(abs(prev-duration)<=tol,'Timeline does not reach duration')
    return errors


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('job_dir',type=Path); args=p.parse_args(); errors=validate(args.job_dir)
    if errors:
        print('BLOCKED:\n- '+'\n- '.join(errors)); raise SystemExit(1)
    print('STRUCTURE_PASS: local files, declared evidence and timing checked; visual/legal review still required.')
if __name__=='__main__': main()
