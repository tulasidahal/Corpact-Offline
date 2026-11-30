"""Pure NumPy/SciPy engine. No Django or database dependencies."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from datetime import date, datetime, timezone
import numpy as np
from scipy.signal import lfilter
import time
import hashlib
import json

WINDOWS = (20, 50, 200)
OUTPUTS = ('SMA20', 'SMA50', 'SMA200', 'RSI14', 'above_SMA20', 'SMA50_RSI50_70')
MAX_CENTS = 10**12  # protect int64 prefix sums for bounded input

def parse_day(v, mode):
    if mode == 'epoch':
        return datetime.fromtimestamp(int(v), timezone.utc).date().isoformat()
    if mode == 'iso':
        return date.fromisoformat(str(v)).isoformat()
    raise ValueError('Unknown date mode')

def cents(v):
    try:
        d = Decimal(str(v))
        if not d.is_finite() or d <= 0: return None
        c = int((d * 100).to_integral_value(rounding=ROUND_HALF_EVEN))
        if not 0 < c <= MAX_CENTS: return None
        return c
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        return None

def normalize(rows, mode, cutoff, max_rows):
    """Rows (symbol,date,close), filter by cutoff after UTC date conversion.
    Exclude invalid closes; abort on malformed keys or conflicting duplicates.
    """
    data = {}; stats = dict(source_rows=0, after_cutoff=0, invalid_close=0, duplicate_equal=0)
    for s, d, p in rows:
        stats['source_rows'] += 1
        if stats['source_rows'] > max_rows: raise ValueError('Source row limit exceeded; no snapshot published')
        if not isinstance(s, str) or not s.strip(): raise ValueError('Missing symbol')
        day = parse_day(d, mode)
        if day > cutoff:
            stats['after_cutoff'] += 1; continue
        c = cents(p)
        if c is None:
            stats['invalid_close'] += 1; continue
        bucket = data.setdefault(s, {})
        if day in bucket:
            if bucket[day] != c: raise ValueError(f'Conflicting normalized closes: {s} {day}')
            stats['duplicate_equal'] += 1
        bucket[day] = c
    panel = {s: sorted(b.items()) for s,b in sorted(data.items()) if b}
    stats.update(symbols=len(panel),valid_keys=sum(map(len,panel.values())))
    return panel, stats

def digest(panel):
    return hashlib.sha256(json.dumps(panel,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()

def validate_panel(panel):
    if not isinstance(panel, dict): raise ValueError('Invalid snapshot panel')
    for s, rows in panel.items():
        if not isinstance(s,str) or not s or not rows: raise ValueError('Invalid symbol')
        prev = ''
        for d,c in rows:
            if date.fromisoformat(d).isoformat()!=d or d<=prev or type(c) is not int or not 0<c<=MAX_CENTS: raise ValueError('Invalid snapshot row')
            prev=d
        if len(rows)*MAX_CENTS >= 2**63: raise ValueError('Integer prefix sum safety bound exceeded')

def sma(x,w):
    a=np.full(len(x),np.nan)
    if len(x)>=w:
        c=np.r_[0,np.cumsum(x,dtype=np.int64)]
        a[w-1:]=(c[w:]-c[:-w])/(100*w)
    return a

def rsi(x,w=14):
    a=np.full(len(x),np.nan)
    if len(x)<=w:return a
    d=np.diff(x);g=np.maximum(d,0);l=np.maximum(-d,0)
    G=g[:w].mean();L=l[:w].mean()
    # scipy lfilter on an empty suffix can be version dependent
    gg=np.r_[G,lfilter([1/w],[1,-(w-1)/w],g[w:],zi=[G*(w-1)/w])[0]] if len(g)>w else np.array([G])
    ll=np.r_[L,lfilter([1/w],[1,-(w-1)/w],l[w:],zi=[L*(w-1)/w])[0]] if len(l)>w else np.array([L])
    a[w:]=np.divide(100*gg,gg+ll,out=np.full(len(gg),50.),where=(gg+ll)!=0)
    return a

def screen(x,a,b,r):
    return (np.where(np.isnan(a),np.nan,(x>100*a).astype(float)),
            np.where(np.isnan(b)|np.isnan(r),np.nan,((x>100*b)&(r>=50)&(r<=70)).astype(float)))

def calc(x):
    a=[sma(x,w) for w in WINDOWS]; r=rsi(x)
    return np.column_stack([*a,r,*screen(x,a[0],a[1],r)])

def affected(mask,w):
    if len(mask)<w:return np.array([],dtype=int)
    c=np.r_[0,np.cumsum(mask,dtype=np.int64)]; idx=np.arange(w-1,len(mask))
    return idx[(c[idx+1]-c[idx+1-w])>0]

def ranges(idx):
    if len(idx):
        for a in np.split(idx,np.where(np.diff(idx)>1)[0]+1):yield int(a[0]),int(a[-1])+1

def patch(x,y,cache):
    a=cache.copy(); mask=x!=y
    for k,w in enumerate(WINDOWS):
        for l,h in ranges(affected(mask,w)):
            a[l:h,k]=sma(y[l-w+1:h],w)[w-1:]
    a[:,3]=rsi(y)
    a[:,4],a[:,5]=screen(y,a[:,0],a[:,1],a[:,3])
    return a

def arrays(panel):
    return {s:np.asarray([c for _,c in rows],dtype=np.int64) for s,rows in panel.items()}

def same(a,b):
    return (a==b)|(np.isnan(a)&np.isnan(b))

def replay_intersection(raw,adjusted):
    old={};new={}
    for s in sorted(raw.keys() & adjusted.keys()):
        r=dict(raw[s]);a=dict(adjusted[s]); days=sorted(r.keys() & a.keys())
        if days:
            old[s]=[(d,r[d]) for d in days];new[s]=[(d,a[d]) for d in days]
    return old,new

def benchmark(old,new,reps=5):
    validate_panel(old);validate_panel(new)
    start=time.perf_counter_ns()
    x=arrays(old);y=arrays(new)
    changes=[]; dirty=set(); structural=set(); intervals=0; finite=0
    for s in sorted(old.keys()|new.keys()):
        a=dict(old.get(s,[]));b=dict(new.get(s,[])); common=a.keys()&b.keys()
        revised=sum(a[d]!=b[d] for d in common); added=b.keys()-a.keys(); removed=a.keys()-b.keys()
        if not (revised or added or removed):continue
        dirty.add(s)
        if added or removed: structural.add(s)
        last_day=max(a,default='')
        append=sum(d>last_day for d in added) if a else 0
        change=dict(symbol=s, revised_closes=revised, added_keys=len(added), append_keys=append,
                    historical_insert_keys=len(added)-append if a else 0, removed_keys=len(removed),
                    new_symbol=int(not a), removed_symbol=int(not b), structural_fallback=int(s in structural),
                    first_revised_day=min((d for d in common if a[d]!=b[d]),default=''),
                    last_revised_day=max((d for d in common if a[d]!=b[d]),default=''))
        changes.append(change)
        if s not in structural:
            mask=x[s]!=y[s]
            for w in WINDOWS:
                idx=affected(mask,w);finite+=len(idx);intervals+=sum(1 for _ in ranges(idx))
    plan_ms=(time.perf_counter_ns()-start)/1e6
    t=time.perf_counter_ns(); cache={s:calc(a) for s,a in x.items()}; cache_build_ms=(time.perf_counter_ns()-t)/1e6
    def full():return {s:calc(a) for s,a in y.items()}
    def symbol():
        a=cache.copy()
        for s in sorted(dirty):
            if s in y:a[s]=calc(y[s])
            else:a.pop(s,None)
        return a
    def interval():
        a=cache.copy()
        for s in sorted(dirty):
            if s not in y:a.pop(s,None)
            elif s in structural:a[s]=calc(y[s])
            else:a[s]=patch(x[s],y[s],cache[s])
        return a
    funcs=(full,symbol,interval); names=('full','symbol','interval')
    t=time.perf_counter_ns(); f,b,c=(fn() for fn in funcs)
    def errors(candidate):
        if candidate.keys()!=f.keys() or any(candidate[s].shape!=f[s].shape for s in f):raise AssertionError('Output key or shape mismatch')
        return sum(int(np.count_nonzero(~same(f[s],candidate[s]))) for s in f)
    err=[errors(b),errors(c)]
    if any(err):raise AssertionError(f'Exact output mismatch: {err}')
    # align by dates, not row offset, when structural changes occur
    changed=np.zeros(len(OUTPUTS),dtype=np.int64)
    for s in sorted(dirty & old.keys() & new.keys()):
        oi={d:i for i,(d,_) in enumerate(old[s])};ni={d:i for i,(d,_) in enumerate(new[s])}; common=sorted(oi.keys()&ni.keys())
        if common:changed+=np.count_nonzero(~same(cache[s][[oi[d] for d in common]],f[s][[ni[d] for d in common]]),axis=0)
    validation_ms=(time.perf_counter_ns()-t)/1e6
    samples={n:[] for n in names}
    for k in range(reps):
        for i in [(k+j)%3 for j in range(3)]:
            t=time.perf_counter_ns();out=funcs[i]();samples[names[i]].append((time.perf_counter_ns()-t)/1e6);del out
    med={n:float(np.median(v)) for n,v in samples.items()}
    summary=dict(old_symbols=len(x),new_symbols=len(y),old_rows=sum(map(len,x.values())),new_rows=sum(map(len,y.values())),
                 dirty_symbols=len(dirty),structural_symbols=len(structural),revised_closes=sum(r['revised_closes'] for r in changes),
                 added_keys=sum(r['added_keys'] for r in changes),removed_keys=sum(r['removed_keys'] for r in changes),
                 compared_cells_per_method=sum(a.size for a in f.values()),errors_symbol=err[0],errors_interval=err[1],
                 changed_common_outputs=dict(zip(OUTPUTS,map(int,changed))),cache_array_bytes=sum(a.nbytes for a in cache.values()),
                 finite_window_cells_same_grid=finite,dependency_intervals_same_grid=intervals,
                 plan_ms=plan_ms,cache_build_ms=cache_build_ms,validation_ms=validation_ms,median_ms=med,samples_ms=samples,
                 speedup={n:med['full']/med[n] if med[n]>0 else None for n in names[1:]},
                 full_finite_valid_cells=sum(max(0,len(a)-w+1) for a in y.values() for w in WINDOWS),
                 symbol_finite_valid_cells=sum(max(0,len(y[s])-w+1) for s in dirty if s in y for w in WINDOWS),
                 interval_finite_valid_cells=finite+sum(max(0,len(y[s])-w+1) for s in structural if s in y for w in WINDOWS))
    return summary,changes
