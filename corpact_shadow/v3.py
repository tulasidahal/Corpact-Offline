"""V3: exact vectorized planning and append maintenance; no source access."""
import time, hashlib, json
from pathlib import Path
import numpy as np
import scipy
from scipy.signal import lfilter
from .engine import WINDOWS, OUTPUTS, calc, sma, rsi, screen, same, affected, ranges, validate_panel

VERSION='3.0'

def ms(t): return (time.perf_counter_ns()-t)/1e6

def prepare(panel):
    validate_panel(panel)
    return {s:(np.array([d for d,_ in rows],dtype='S10'),np.array([c for _,c in rows],dtype=np.int64)) for s,rows in panel.items()}

def fingerprint(pair):
    d,x=pair
    return hashlib.sha256(d.tobytes()+x.astype('<i8',copy=False).tobytes()).hexdigest()

def state(x,w=14):
    if len(x)<=w:return np.array([np.nan,np.nan])
    d=np.diff(x);g=np.maximum(d,0);l=np.maximum(-d,0);q=(w-1)/w
    out=[]
    for v in (g,l):
        z=v[:w].mean()*(w-1)/w
        if len(v)>w: _,zf=lfilter([1/w],[1,-q],v[w:],zi=[z]);z=zf[0]
        out.append(z)
    return np.array(out)

def build(p):return {s:(calc(x),state(x)) for s,(_,x) in p.items()}

def append(x,y,cached):
    a,z=cached;n=len(x);m=len(y);out=np.full((m,len(OUTPUTS)),np.nan);out[:n]=a
    for k,w in enumerate(WINDOWS):
        start=max(0,n-w+1);tail=sma(y[start:],w);out[n:,k]=tail[n-start:]
    if n<=14:
        out[n:,3]=rsi(y)[n:];newz=state(y)
    else:
        d=np.diff(y[n-1:]);q=13/14
        gg,zg=lfilter([1/14],[1,-q],np.maximum(d,0),zi=[z[0]])
        ll,zl=lfilter([1/14],[1,-q],np.maximum(-d,0),zi=[z[1]])
        out[n:,3]=np.divide(100*gg,gg+ll,out=np.full(len(gg),50.),where=(gg+ll)!=0)
        newz=np.array([zg[0],zl[0]])
    out[n:,4],out[n:,5]=screen(y[n:],out[n:,0],out[n:,1],out[n:,3]);return out,newz

def plan(old,new):
    jobs={}; changes=[]
    for s in sorted(old.keys()|new.keys()):
        d,x=old.get(s,(np.empty(0,dtype='S10'),np.empty(0,dtype=np.int64)))
        e,y=new.get(s,(np.empty(0,dtype='S10'),np.empty(0,dtype=np.int64)))
        n,m=len(x),len(y);grid=np.array_equal(d,e)
        if grid:
            idx=np.flatnonzero(x!=y)
            if not len(idx):continue
            kind='revision';oi=ni=idx;added=removed=app=0
        elif n and m>n and np.array_equal(d,e[:n]) and np.array_equal(x,y[:n]):
            kind='append';oi=ni=np.empty(0,dtype=int);added=app=m-n;removed=0
        else:
            kind='structural';_,i,j=np.intersect1d(d,e,assume_unique=True,return_indices=True)
            diff=x[i]!=y[j];oi=i[diff];ni=j[diff];added=m-len(j);removed=n-len(i)
            app=int(np.count_nonzero(e>d[-1])) if n else 0
        jobs[s]=(kind,ni)
        changes.append(dict(symbol=s,revised_closes=len(ni),added_keys=added,append_keys=app,historical_insert_keys=added-app if n else 0,removed_keys=removed,new_symbol=int(not n),removed_symbol=int(not m),structural_fallback=int(kind=='structural'),first_revised_day=e[ni[0]].decode() if len(ni) else '',last_revised_day=e[ni[-1]].decode() if len(ni) else ''))
    return jobs,changes

def repair(x,y,cache,idx):
    a=cache[0].copy();mask=np.zeros(len(y),dtype=bool);mask[idx]=True
    for k,w in enumerate(WINDOWS):
        for l,h in ranges(affected(mask,w)):a[l:h,k]=sma(y[l-w+1:h],w)[w-1:]
    a[:,3]=rsi(y);a[:,4],a[:,5]=screen(y,a[:,0],a[:,1],a[:,3]);return a,state(y)

def apply(old,new,cache,jobs,method):
    # Conservative heuristic, not fitted to results: append fast path, dense full,
    # sparse symbol repair. Interval path remains an independently measured candidate.
    if method=='adaptive' and len(jobs)>=.8*len(new) and not any(k=='append' for k,_ in jobs.values()):return build(new),'full'
    a=cache.copy();chosen=set()
    for s,(kind,idx) in jobs.items():
        if s not in new:a.pop(s,None);chosen.add('delete');continue
        y=new[s][1]
        if kind=='append' and method!='symbol':a[s]=append(old[s][1],y,cache[s]);chosen.add('append')
        elif kind=='revision' and method=='interval':a[s]=repair(old[s][1],y,cache[s],idx);chosen.add('interval')
        else:a[s]=(calc(y),state(y));chosen.add('symbol')
    return a,'+'.join(sorted(chosen)) or 'no-op'

def save_cache(path,panel_digest,p,cache):
    # NPZ without pickle, checksum + version binding; keep in private local directory.
    keys=sorted(p);arrays={}
    for i,s in enumerate(keys):arrays[f'a{i}'],arrays[f'z{i}']=cache[s]
    meta=dict(schema=1,engine=VERSION,panel_sha256=panel_digest,numpy=np.__version__,scipy=scipy.__version__,symbols=keys,fingerprints=[fingerprint(p[s]) for s in keys])
    arrays['meta']=np.array(json.dumps(meta));np.savez_compressed(path,**arrays)
    Path(str(path)+'.sha256').write_text(hashlib.sha256(Path(path).read_bytes()).hexdigest()+'\n')

def load_cache(path,panel_digest,p):
    path=Path(path)
    if not path.exists() or not Path(str(path)+'.sha256').exists():return None
    if hashlib.sha256(path.read_bytes()).hexdigest()!=Path(str(path)+'.sha256').read_text().strip():raise ValueError('Local cache checksum mismatch')
    with np.load(path,allow_pickle=False) as f:
        m=json.loads(str(f['meta']));keys=sorted(p)
        if (m['schema'],m['engine'],m['panel_sha256'],m['numpy'],m['scipy'],m['symbols'])!=(1,VERSION,panel_digest,np.__version__,scipy.__version__,keys):return None
        if m['fingerprints']!=[fingerprint(p[s]) for s in keys]:raise ValueError('Cache source fingerprint mismatch')
        a={s:(f[f'a{i}'],f[f'z{i}']) for i,s in enumerate(keys)}
    for s,(v,z) in a.items():
        if v.shape!=(len(p[s][1]),len(OUTPUTS)) or z.shape!=(2,) or v.dtype!=np.float64 or z.dtype!=np.float64:raise ValueError('Invalid local cache shape/dtype')
    return a

def benchmark_prepared(old,new,reps=5,cache=None):
    t=time.perf_counter_ns();cache_origin='persistent' if cache is not None else 'rebuilt';cache=build(old) if cache is None else cache;cache_ms=ms(t)
    methods=('full','symbol','interval','adaptive');samples={k:[] for k in methods};kernels={k:[] for k in methods};plans={k:[] for k in methods};choices={}
    for r in range(reps):
        for j in range(4):
            k=methods[(r+j)%4];t=time.perf_counter_ns()
            if k=='full':a=build(new);pm=0.;km=ms(t);choice='full'
            else:
                jobs,changes=plan(old,new);pm=ms(t);u=time.perf_counter_ns();a,choice=apply(old,new,cache,jobs,k);km=ms(u)
            samples[k].append(ms(t));kernels[k].append(km);plans[k].append(pm);choices[k]=choice;del a
    t=time.perf_counter_ns();jobs,changes=plan(old,new);ref=build(new);errors={};state_errors={};outputs={}
    for k in methods[1:]:
        candidate,_=apply(old,new,cache,jobs,k)
        if candidate.keys()!=ref.keys():raise AssertionError('Key mismatch')
        errors[k]=sum(int(np.count_nonzero(~same(ref[s][0],candidate[s][0]))) for s in ref)
        state_errors[k]=sum(int(np.count_nonzero(~same(ref[s][1],candidate[s][1]))) for s in ref)
        if errors[k] or state_errors[k]:raise AssertionError(f'{k}: exact output/state mismatch {errors[k]}/{state_errors[k]}')
    changed=np.zeros(len(OUTPUTS),dtype=np.int64);finite=intervals=append_finite=0
    for s,(kind,idx) in jobs.items():
        if s not in old or s not in new:continue
        d,x=old[s];e,y=new[s]
        if kind=='revision':
            changed+=np.count_nonzero(~same(cache[s][0],ref[s][0]),axis=0);mask=x!=y
            for w in WINDOWS:
                ix=affected(mask,w);finite+=len(ix);intervals+=sum(1 for _ in ranges(ix))
        elif kind=='append':
            changed+=np.count_nonzero(~same(cache[s][0],ref[s][0][:len(x)]),axis=0)
            append_finite+=sum(max(0,len(y)-w+1)-max(0,len(x)-w+1) for w in WINDOWS)
        else:
            _,i,j=np.intersect1d(d,e,assume_unique=True,return_indices=True);changed+=np.count_nonzero(~same(cache[s][0][i],ref[s][0][j]),axis=0)
    valid=lambda p,s:sum(max(0,len(p[s][1])-w+1) for w in WINDOWS)
    med=lambda d:{k:float(np.median(v)) for k,v in d.items()}
    total=med(samples);kernel=med(kernels);planning=med(plans)
    summary=dict(engine=VERSION,old_symbols=len(old),new_symbols=len(new),old_rows=sum(len(x) for _,x in old.values()),new_rows=sum(len(x) for _,x in new.values()),dirty_symbols=len(jobs),structural_symbols=sum(k!='revision' for k,_ in jobs.values()),append_only_symbols=sum(k=='append' for k,_ in jobs.values()),structural_fallback_symbols=sum(k=='structural' for k,_ in jobs.values()),revised_closes=sum(c['revised_closes'] for c in changes),added_keys=sum(c['added_keys'] for c in changes),removed_keys=sum(c['removed_keys'] for c in changes),compared_cells_per_method=sum(a.size for a,z in ref.values()),errors_symbol=errors['symbol'],errors_interval=errors['interval'],errors_adaptive=errors['adaptive'],rsi_state_errors=state_errors,changed_common_outputs=dict(zip(OUTPUTS,map(int,changed))),cache_array_bytes=sum(a.nbytes+z.nbytes for a,z in cache.values()),cache_origin=cache_origin,cache_build_ms=cache_ms,validation_ms=ms(t),finite_window_cells_same_grid=finite,dependency_intervals_same_grid=intervals,append_finite_cells=append_finite,full_finite_valid_cells=sum(valid(new,s) for s in new),symbol_finite_valid_cells=sum(valid(new,s) for s in jobs if s in new),interval_finite_valid_cells=finite+append_finite+sum(valid(new,s) for s,(k,_) in jobs.items() if k=='structural' and s in new),median_ms=kernel,samples_ms=kernels,planning_median_ms=planning,planning_samples_ms=plans,maintenance_median_ms=total,maintenance_samples_ms=samples,speedup={k:kernel['full']/kernel[k] for k in methods[1:]},maintenance_speedup={k:total['full']/total[k] for k in methods[1:]},adaptive_choice=choices['adaptive'],timing_scope='In-memory maintenance includes fresh planning plus computation (full baseline has no planner); excludes input preparation, cache loading/build, source extraction, verification, serialization. State generation included in every method.')
    return summary,changes,candidate  # last validated candidate is adaptive

def benchmark(old,new,reps=5):
    t=time.perf_counter_ns();a=prepare(old);b=prepare(new);prep=ms(t);summary,changes,_=benchmark_prepared(a,b,reps);summary['input_prepare_ms']=prep;return summary,changes

def sparse(old,new,reps=5,seed=42):
    a=prepare(old);b=prepare(new);jobs,_=plan(a,b)
    if any(k!='revision' for k,_ in jobs.values()):raise ValueError('Sparse requires matched-key replay')
    dirty=sorted(jobs);rng=np.random.default_rng(seed);order=list(rng.permutation(dirty));cache=build(a);out=[]
    for n in sorted(set([0,len(order)]+[i for i in (1,2,5,10,20,50,100) if i<=len(order)])):
        chosen=order[:n];target=a.copy();target.update({s:b[s] for s in chosen});z,_,_=benchmark_prepared(a,target,reps,cache);z.update(requested_affected=n,selected_symbols=chosen,seed=seed,cache_origin='shared_in_memory');out.append(z)
    return out
