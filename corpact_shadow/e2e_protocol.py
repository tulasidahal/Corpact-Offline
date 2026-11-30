"""Local workload preparation and exact validation; reuse frozen kernels."""
from pathlib import Path
import gzip
import hashlib
import json
import os
import time
import numpy as np
from . import v3
from .engine import digest, validate_panel, same
from .e2e_checksums import fingerprints, dirty_symbols, assert_map_equal


def now():
    return time.perf_counter_ns()


def ms(t):
    return (now()-t)/1e6


def replacement_histories(raw, adjusted):
    """Keep the complete adjusted key grid. Only shared dates use raw closes.

    Raw-only keys are not introduced; adjusted-only keys remain unchanged.
    This makes current source reads exactly comparable to the local old state.
    No historical adjustment event or actual old database version is inferred.
    """
    result = {}
    for s, rows in adjusted.items():
        r = dict(raw.get(s, []))
        old = [(d, r.get(d, c)) for d,c in rows]
        if old != [tuple(x) for x in rows]:
            result[s] = old
    return result


def make_old(current, replacement, selected):
    old = current.copy()
    for s in selected:
        old[s] = replacement[s]
    return old


def local_snapshot(panel, metadata):
    return dict(metadata, panel=panel, sha256=digest(panel))


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, allow_nan=False), encoding='utf-8')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def persist(path, panel, prepared, cache, checksums, mode, metadata, sync=False):
    """Both paths use the frozen monolithic gzip/NPZ format.
    Only SELECTIVE (and its setup) additionally writes the checksum map.

    Atomic directory rename; default is buffered local write (not fsync).
    Optional fsync applies symmetrically to both paths and parent directory.
    Timing includes digest, compression, write, integrity sidecar and rename.
    """
    path = Path(path)
    pending = path.with_name('.pending_'+path.name)
    pending.mkdir(mode=0o700)
    snap = local_snapshot(panel, metadata)
    with gzip.open(pending/'snapshot.json.gz','wt',encoding='utf-8') as f:
        json.dump(snap,f,separators=(',',':'))
    v3.save_cache(pending/'indicator_cache.npz', snap['sha256'], prepared, cache)
    if checksums is not None:
        body = dict(mode=mode,panel_sha256=snap['sha256'],map=checksums)
        raw = json.dumps(body,sort_keys=True,separators=(',',':')).encode()
        (pending/'checksums.json').write_bytes(raw)
        (pending/'checksums.json.sha256').write_text(hashlib.sha256(raw).hexdigest()+'\n')
    if sync:
        for f in pending.iterdir():
            with f.open('rb') as fd: os.fsync(fd.fileno())
        fd=os.open(pending,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
    os.rename(pending,path)
    if sync:
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
    return sum(f.stat().st_size for f in path.iterdir())


def load_previous(path, mode):
    """Load the actual previous local files on every SELECTIVE repetition."""
    path=Path(path)
    with gzip.open(path/'snapshot.json.gz','rt',encoding='utf-8') as f: snap=json.load(f)
    panel=snap['panel'];validate_panel(panel)
    if digest(panel)!=snap['sha256']: raise ValueError('Snapshot integrity failure')
    raw=(path/'checksums.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=(path/'checksums.json.sha256').read_text().strip():
        raise ValueError('Checksum map integrity failure')
    body=json.loads(raw)
    if body['mode']!=mode or body['panel_sha256']!=snap['sha256']:
        raise ValueError('Checksum map version binding mismatch')
    p=v3.prepare(panel)
    cache=v3.load_cache(path/'indicator_cache.npz',snap['sha256'],p)
    if cache is None: raise ValueError('Required previous local cache is missing or incompatible')
    return panel,p,cache,{s:tuple(v) for s,v in body['map'].items()}


def selective_repair(old_p,new_p,cache,dirty):
    """Plan only fetched/removed symbols; unchanged cached arrays are shared.

    Use the existing apply(interval) append branch, and apply(symbol) for
    revisions/structural changes. No maintenance kernel is rewritten.
    """
    old_dirty={s:old_p[s] for s in dirty if s in old_p}
    new_dirty={s:new_p[s] for s in dirty if s in new_p}
    jobs,_=v3.plan(old_dirty,new_dirty)
    if set(jobs)!=set(dirty): raise AssertionError('Checksum dirty set does not match fetched content changes')
    append_jobs={s:j for s,j in jobs.items() if j[0]=='append'}
    other_jobs={s:j for s,j in jobs.items() if j[0]!='append'}
    result=cache
    if other_jobs: result,_=v3.apply(old_p,new_p,result,other_jobs,'symbol')
    if append_jobs: result,_=v3.apply(old_p,new_p,result,append_jobs,'interval')
    return result,len(append_jobs),sum(j[0]=='structural' for j in jobs.values())


def exact_check(full_p, full_cache, selective_p, selective_cache):
    """Exact key/date/cents, output and terminal RSI state equality."""
    if not (full_p.keys()==selective_p.keys()==full_cache.keys()==selective_cache.keys()):
        raise AssertionError('Exact symbol key mismatch')
    cells=states=0
    for s in full_p:
        if any(not np.array_equal(a,b) for a,b in zip(full_p[s],selective_p[s])):
            raise AssertionError(f'Exact date/close mismatch: {s}')
        for i,(a,b) in enumerate(zip(full_cache[s],selective_cache[s])):
            if a.shape!=b.shape or a.dtype!=b.dtype or not np.all(same(a,b)):
                raise AssertionError(f'Exact {"output" if i==0 else "RSI state"} mismatch: {s}')
            if i==0: cells+=a.size
            else: states+=a.size
    return cells,states


STAGES = ('cache_load_ms','checksum_query_ms','checksum_compare_ms','read_ms',
          'normalize_ms','prepare_ms','plan_repair_ms','checksum_map_build_ms',
          'persist_ms','overhead_ms','total_ms')
COUNTS = ('rows_read','select_queries','checksum_queries','checksum_input_rows',
          'checksum_result_rows','valid_keys_fetched','detected_dirty','append_symbols',
          'structural_fallback_symbols','artifact_bytes')


def path_run(method, source, scope, cutoff, mode, prior, dest, sync, metadata):
    """Time full path, including local load where applicable and persistence.

    Research-only full-oracle checks are run AFTER both timed paths. They do
    not feed the dirty decision or contribute to the maintenance total.
    """
    a={k:0. for k in STAGES};a.update({k:0 for k in COUNTS})
    start=now()
    if method=='SELECTIVE':
        t=now();old,old_p,cache,old_map=load_previous(prior,mode);a['cache_load_ms']=ms(t)
        with source.readonly():
            current_map,h=source.checksums('adjusted',scope,cutoff,mode)
            a.update({k:h[k] for k in ('checksum_query_ms','checksum_queries','checksum_input_rows','checksum_result_rows')})
            t=now();dirty=dirty_symbols(old_map,current_map)
            # Removed symbols need no history query; current map has no key.
            fetch=[s for s in dirty if s in current_map]
            a['checksum_compare_ms']=h['checksum_decode_ms']+ms(t)
            fetched,r=source.timed_read('adjusted',fetch,cutoff)
        a['detected_dirty']=len(dirty)
        # Check that the histories actually fetched agree with SQL fingerprints.
        t=now();assert_map_equal({s:current_map[s] for s in fetch},fingerprints(fetched,mode),'Partial fetch')
        a['checksum_compare_ms']+=ms(t)
        t=now();panel=old.copy();prepared=old_p.copy()
        for s in dirty: panel.pop(s,None);prepared.pop(s,None)
        panel.update(fetched);prepared.update(v3.prepare(fetched));a['prepare_ms']=ms(t)
        t=now();out,app,fall=selective_repair(old_p,prepared,cache,dirty);a['plan_repair_ms']=ms(t)
        a['append_symbols']=app;a['structural_fallback_symbols']=fall
    else:
        with source.readonly(): panel,r=source.timed_read('adjusted',scope,cutoff)
        t=now();prepared=v3.prepare(panel);a['prepare_ms']=ms(t)
        t=now();out=v3.build(prepared);a['plan_repair_ms']=ms(t)
        # Keep the legacy full-rebuild baseline unchanged: no checksum map.
        # The research oracle checks the full panel against the setup map.
        current_map=None
        dirty=None
    a.update(read_ms=r['read_ms'],normalize_ms=r['normalize_ms'],rows_read=r['rows_read'],
             select_queries=r['select_queries'],valid_keys_fetched=r['valid_keys'])
    t=now();a['artifact_bytes']=persist(dest,panel,prepared,out,current_map,mode,metadata,sync);a['persist_ms']=ms(t)
    a['total_ms']=ms(start)
    a['overhead_ms']=max(0.,a['total_ms']-sum(a[k] for k in STAGES if k not in ('overhead_ms','total_ms')))
    return a,prepared,out,current_map,dirty

