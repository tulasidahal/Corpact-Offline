"""Verify captured deterministic results against a completed offline replay."""
import argparse, csv, gzip, hashlib, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def js(p):return json.loads(p.read_text(encoding='utf-8'))
def pick(x,ks):return {k:x[k] for k in ks}
def csvrows(p):
    with p.open(encoding='utf-8',newline='') as f:
        r=csv.DictReader(f);return list(r.fieldnames or []),list(r)
def require(ok,msg):
    if not ok:raise ValueError(msg)
def compare(label,a,b):
    require(a==b,'DIFFER '+label)
    print('MATCH',label)
def verify_receipts(inp,refs,receipts,out):
    completion=js(receipts/'COMPLETE.json'); original=js(receipts/'result_hashes.json');m=js(receipts/'reference_manifest.json')
    require(sha(receipts/'result_hashes.json')==completion['result_hashes_sha256'],'Original result receipt mismatch')
    require(sha(inp/'manifest.json')==completion['inputs_manifest_sha256']==m['input_manifest_sha256'],'Input manifest mismatch')
    receipt=js(out/'OFFLINE_REPLAY.json'); manifest=verify_inputs(inp)
    require(receipt['status']=='all_source_calls_replayed' and receipt['input_manifest_sha256']==m['input_manifest_sha256'] and receipt['source_calls']==len(manifest['events']),'Incomplete or wrong replay receipt')
    require(set(m['files'])=={p.relative_to(refs).as_posix() for p in refs.rglob('*') if p.is_file()},'Reference file set differs')
    for rel,info in m['files'].items():
        require(sha(refs/rel)==info['sha256'],'Reference hash mismatch: '+rel)
        require(info['original_path'] in original,'Missing original provenance: '+rel)
        if info['kind']=='unchanged':require(info['sha256']==original[info['original_path']],'Original hash mismatch: '+rel)
    dirs=[p for p in out.iterdir() if p.is_dir()]
    require(len(dirs)==1 and not dirs[0].name.startswith('.'),'Expected exactly one completed run directory')
    return dirs[0]

from corpact_shadow.artifact_capture import verify_inputs
benchkeys='engine old_symbols new_symbols old_rows new_rows dirty_symbols structural_symbols append_only_symbols structural_fallback_symbols revised_closes added_keys removed_keys compared_cells_per_method errors_symbol errors_interval errors_adaptive rsi_state_errors changed_common_outputs cache_array_bytes cache_origin finite_window_cells_same_grid dependency_intervals_same_grid append_finite_cells full_finite_valid_cells symbol_finite_valid_cells interval_finite_valid_cells adaptive_choice timing_scope'.split()
sparsekeys='status mode cutoff scope requested_symbols snapshot_sha256 matched_keys raw_only_valid_keys adjusted_only_valid_keys engine_version outputs'.split()
sourcekeys='source_rows after_cutoff invalid_close duplicate_equal symbols valid_keys model date_mode select_queries missing_requested_symbols'.split()
e2ekeys='status cutoff scope eligible_differing_symbols hash_mode reps seeds fsync row_cap batch_cap batch_size timeout_ms_hint artifacts_retained validation total_scope'.split()
casekeys='workload seed kind expected_dirty prior_cutoff previous_rows target_rows'.split()
def sparse_summary(s):
 return dict(**pick(s,sparsekeys),raw=pick(s['raw'],sourcekeys),adjusted=pick(s['adjusted'],sourcekeys),benchmark=pick(s['benchmark'],benchkeys),sparse_benchmarks=[pick(x,benchkeys+['requested_affected','selected_symbols','seed']) for x in s['sparse_benchmarks']])
def e2e_metadata(s):
 return dict(**pick(s,e2ekeys),cases=[pick(x,casekeys) for x in s['cases']],raw_setup=pick(s['raw_setup'],['rows_read','select_queries','valid_keys']),adjusted_setup=pick(s['adjusted_setup'],['rows_read','select_queries','valid_keys']))

def selected_csv(ref,actual,keys):
    aheader,a=csvrows(ref);bheader,b=csvrows(actual)
    require(set(keys)<=set(aheader) and set(keys)<=set(bheader),'Missing columns '+ref.name)
    compare(ref.name+' selected fields',[pick(r,keys) for r in a],[pick(r,keys) for r in b])

def sparse(ref,run):
    compare('changes.csv',csvrows(ref/'changes.csv'),csvrows(run/'changes.csv'))
    selected_csv(ref/'sparse.csv',run/'sparse.csv',['affected','universe','revised','method','repetition','errors'])
    compare('summary.json (benchmark, sparse cases, source counts)',js(ref/'summary.json'),sparse_summary(js(run/'summary.json')))
    def snapshot(p):
        with gzip.open(p,'rt',encoding='utf-8') as f:x=json.load(f)
        return pick(x,['schema','kind','scope','cutoff','sha256','panel'])
    compare('snapshot panels',snapshot(ref/'snapshot.json.gz'),snapshot(run/'snapshot.json.gz'))
    import numpy as np
    a=ref/'indicator_cache.npz';b=run/'indicator_cache.npz'
    for p in (a,b):require(sha(p)==Path(str(p)+'.sha256').read_text().strip(),'Cache sidecar checksum mismatch')
    with np.load(a,allow_pickle=False) as x,np.load(b,allow_pickle=False) as y:
        compare('cache array keys',sorted(x.files),sorted(y.files))
        xm=json.loads(str(x['meta']));ym=json.loads(str(y['meta']))
        # Version strings describe the local numerical environment, not the cache values.
        for m in (xm,ym):m.pop('numpy');m.pop('scipy')
        compare('cache structural metadata',xm,ym)
        total=0;differences=0;max_abs=0.;nonfinite=0
        for k in x.files:
            if k=='meta':continue
            v,w=x[k],y[k];require(v.dtype==w.dtype and v.shape==w.shape,'Cache shape/dtype mismatch '+k)
            eq=(v==w)|(np.isnan(v)&np.isnan(w));total+=v.size
            if not np.all(eq):
                differences+=int((~eq).sum());d=np.abs(v[~eq]-w[~eq]);nonfinite+=int((~np.isfinite(d)).sum());finite=d[np.isfinite(d)]
                if finite.size:max_abs=max(max_abs,float(finite.max()))
        print('CACHE COMPARISON',json.dumps(dict(cells=total,differing_cells=differences,maximum_absolute_difference=max_abs,nonfinite_mismatches=nonfinite)))
        require(differences==0,'Indicator array values differ; no tolerance is applied')
    print('MATCH indicator cache arrays (NaNs equal, version strings excluded)')

def e2e(ref,run):
    compare('metadata.json (workload design, dirty symbols and source counts)',js(ref/'metadata.json'),e2e_metadata(js(run/'metadata.json')))
    cols,rows=csvrows(ref/'samples.csv')
    keys=[k for k in cols if not (k.endswith('_ms') or k.endswith('_artifact_bytes') or k=='total_speedup')]
    selected_csv(ref/'samples.csv',run/'samples.csv',keys)
    compare('samples.json selected fields',[pick(x,keys) for x in js(ref/'samples.json')],[pick(x,keys) for x in js(run/'samples.json')])
    require(all(x['errors']=='0' for x in rows),'Nonzero reference verification errors')
    pkeys=['table','repetition','cache_condition','checksum_input_rows','checksum_result_rows','checksum_queries']
    selected_csv(ref/'checksum_probes.csv',run/'checksum_probes.csv',pkeys)
    compare('checksum_probes.json selected fields',[pick(x,pkeys) for x in js(ref/'checksum_probes.json')],[pick(x,pkeys) for x in js(run/'checksum_probes.json')])
    header,_=csvrows(ref/'summary.csv');skeys=[k for k in header if k in ('workload','seed','kind','affected','universe','repetitions') or any(k==f'{x}_{stat}' for x in keys if x.startswith(('full_','selective_')) for stat in ('median','min','max'))]
    selected_csv(ref/'summary.csv',run/'summary.csv',skeys)
    compare('summary.json selected fields',[pick(x,skeys) for x in js(ref/'summary.json')],[pick(x,skeys) for x in js(run/'summary.json')])
    header,_=csvrows(ref/'paper_summary.csv');selected_csv(ref/'paper_summary.csv',run/'paper_summary.csv',[k for k in header if k in skeys])
    selected_csv(ref/'seed_summary.csv',run/'seed_summary.csv',['affected','seeds'])
    compare('ASSUMPTIONS.txt',(ref/'ASSUMPTIONS.txt').read_text(),(run/'ASSUMPTIONS.txt').read_text())
    print('NOTE: recorded SQL checksum results are replayed and validated against Python fingerprints; live SQL performance is not re-executed.')

def verify(out,experiment):
    if experiment is None:
        digest=js(out/'OFFLINE_REPLAY.json')['input_manifest_sha256']
        matches=[x for x in ('sparse','e2e') if sha(ROOT/'inputs'/x/'manifest.json')==digest]
        require(len(matches)==1,'Cannot identify capture from replay receipt');experiment=matches[0]
    inp=ROOT/'inputs'/experiment;refs=ROOT/'reference_outputs'/experiment
    run=verify_receipts(inp,refs,ROOT/'verification'/experiment,out)
    {'sparse':sparse,'e2e':e2e}[experiment](refs,run)
    print('PASS: selected captured server results reproduced; production timing and historical paper parity are not tested.')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--replayed',type=Path,required=True);p.add_argument('--experiment',choices=['sparse','e2e']);o=p.parse_args()
    try:verify(o.replayed.resolve(),o.experiment)
    except (ValueError,KeyError,OSError,AssertionError) as e:sys.exit('FAIL: '+str(e))
