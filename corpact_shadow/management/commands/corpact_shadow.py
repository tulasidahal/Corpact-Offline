"""Parameterized SQL SELECT reads; results are written exclusively to a local directory."""
import csv
import gzip
import json
import os
import platform
import shutil
import tempfile
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, no_translations
import django
import numpy as np
import scipy
from corpact_shadow.sources import Sources
from corpact_shadow.universe import symbol, discover
from corpact_shadow.engine import digest, validate_panel, replay_intersection, OUTPUTS
from corpact_shadow import v3

class Command(BaseCommand):
    help = 'Read-only corporate-action shadow snapshot and exact-recompute audit'
    requires_system_checks = []
    requires_migrations_checks = False

    def add_arguments(self, p):
        p.add_argument('--check', action='store_true')
        p.add_argument('--date', help='Inclusive cutoff YYYY-MM-DD, required except --check')
        scope=p.add_mutually_exclusive_group()
        scope.add_argument('--symbols', nargs='+', help='Explicit symbol scope')
        scope.add_argument('--all-symbols', action='store_true', help='Application equity universe, excludes mutual funds/debentures')
        modes=p.add_mutually_exclusive_group()
        modes.add_argument('--previous', type=Path, help='Earlier observed snapshot.json.gz')
        modes.add_argument('--replay', action='store_true', help='Raw-to-adjusted matched-key replacement, NOT a live event')
        cfg=getattr(settings,'CORPACT_SHADOW',{})
        p.add_argument('--database', default=cfg.get('mysql_alias','corpact_readonly'))
        p.add_argument('--output', type=Path, default=Path(cfg.get('state_dir','corpact_shadow_outputs')))
        p.add_argument('--sparse', action='store_true', help='Full-universe sparse replacement sweep; requires --replay')
        p.add_argument('--reps', type=int, default=5)
        p.add_argument('--max-rows', type=int, default=cfg.get('max_total_rows',1500000))

    @no_translations
    def handle(self,*args,**o):
        try:self.run_audit(o)
        except Exception as e:raise CommandError(str(e)) from e

    def run_audit(self,o):
        cfg=getattr(settings,'CORPACT_SHADOW',{})
        if o['sparse'] and not (o['replay'] and o['all_symbols']):raise ValueError('--sparse requires --replay --all-symbols')
        alias=o['database']; approved=cfg.get('allowed_mysql_aliases',(cfg.get('mysql_alias','corpact_readonly'),))
        if alias not in approved: raise ValueError('Database alias not approved')
        if not 1<=o['reps']<=50 or not 1<=o['max_rows']<=5000000: raise ValueError('Invalid repetition or row limit')
        cap=int(cfg.get('max_universe_symbols',1000))
        if not 1<=cap<=10000: raise ValueError('Invalid max_universe_symbols')
        configured=cfg.get('symbols',[])
        explicit=o['symbols'] or (configured if not o['all_symbols'] else [])
        if explicit:
            if not isinstance(explicit,(list,tuple,set)): raise ValueError('symbols must be a list')
            scope=sorted(set(symbol(s) for s in explicit));basis='explicit_or_configured'
        else:
            scope=discover(cap);basis='current_SECTOR_SYMBOL_DATA_excluding_mutual_funds_debentures'
        if len(scope)>cap: raise ValueError('Universe cap exceeded')
        source=Sources(cfg,alias,o['max_rows']);config=source.metadata()
        if o['check']:
            result=source.preflight();result.update(status='select_preflight_ok',universe_basis=basis,requested_symbols=len(scope))
            self.stdout.write(json.dumps(result,indent=2));return
        if not o['date']:raise ValueError('--date YYYY-MM-DD is required')
        cutoff=date.fromisoformat(o['date']).isoformat()
        if cutoff!=o['date']:raise ValueError('Use YYYY-MM-DD')
        started=datetime.now(timezone.utc).isoformat();t=time.perf_counter_ns()
        previous=None;old=None
        if o['previous']:
            with gzip.open(o['previous'],'rt',encoding='utf-8') as f:previous=json.load(f)
            if previous['schema']!=1 or previous['kind']!='observed_adjusted' or previous['scope']!=scope or previous['database_alias']!=alias or previous['source']!=config['adjusted'] or previous['cutoff']>cutoff:raise ValueError('Incompatible previous snapshot: scope, model, date mode and cutoff must match or advance')
            old=previous['panel'];validate_panel(old)
            if digest(old)!=previous['sha256']:raise ValueError('Previous snapshot checksum mismatch')
        with source.readonly():
            adj,adj_stats=source.read('adjusted',scope,cutoff)
            if o['replay']: raw,stats=source.read('raw',scope,cutoff)
        if not adj:raise ValueError('No valid adjusted rows; refusing to publish an empty snapshot')
        if explicit and set(scope)-set(adj) and not previous:raise ValueError('Requested symbols missing from adjusted source: '+','.join(sorted(set(scope)-set(adj))))
        captured=datetime.now(timezone.utc).isoformat()
        snap=dict(schema=1,kind='observed_adjusted',scope=scope,database_alias=alias,source=config['adjusted'],cutoff=cutoff,captured_at_utc=captured,sha256=digest(adj),panel=adj)
        summary=dict(status='capture_complete',mode='capture',cutoff=cutoff,scope=scope,database_alias=alias,started_at_utc=started,captured_at_utc=captured,adjusted=adj_stats,snapshot_sha256=snap['sha256'],models=config,outputs=OUTPUTS,versions={'python':platform.python_version(),'django':django.get_version(),'numpy':np.__version__,'scipy':scipy.__version__,'platform':platform.platform()},universe_basis=basis,requested_symbols=len(scope),source_consistency='Bounded SELECTs within a repeatable-read, read-only transaction; consistent for transactional InnoDB tables. Capture after upstream jobs finish.')
        changes=[]
        if o['replay']:
            old,new=replay_intersection(raw,adj)
            if not old:raise ValueError('No matched valid raw/adjusted keys')
            summary.update(mode='raw_adjusted_replay',status='replay_verified',raw=stats,matched_keys=sum(map(len,old.values())),raw_only_valid_keys=stats['valid_keys']-sum(map(len,old.values())),adjusted_only_valid_keys=adj_stats['valid_keys']-sum(map(len,new.values())))
        elif previous:
            new=adj;summary.update(mode='observed_snapshot_comparison',status='observed_comparison_verified',previous_sha256=previous['sha256'],previous_cutoff=previous['cutoff'],previous_captured_at_utc=previous['captured_at_utc'])
        summary['engine_version']=v3.VERSION
        if old is not None:
            p=time.perf_counter_ns();a=v3.prepare(old);b=v3.prepare(new);prep=v3.ms(p)
            p=time.perf_counter_ns();cached=v3.load_cache(o['previous'].parent/'indicator_cache.npz',previous['sha256'],a) if previous else None;load_ms=v3.ms(p)
            summary['benchmark'],changes,validated=v3.benchmark_prepared(a,b,o['reps'],cached)
            summary['benchmark'].update(input_prepare_ms=prep,cache_load_ms=load_ms)
            if o['sparse']:summary['sparse_benchmarks']=v3.sparse(old,new,o['reps'])
        p=time.perf_counter_ns();adj_p=v3.prepare(adj)
        # Replay targets matched keys, not the complete adjusted snapshot.
        current_cache=validated if previous else v3.build(adj_p)
        summary['snapshot_cache_prepare_ms']=v3.ms(p)
        summary['elapsed_before_local_output_ms']=(time.perf_counter_ns()-t)/1e6
        root=o['output'].expanduser().resolve();root.mkdir(parents=True,exist_ok=True,mode=0o700)
        tag=cutoff+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'_'+uuid.uuid4().hex[:8]
        tmp=Path(tempfile.mkdtemp(prefix='.pending_',dir=root));dest=root/tag
        try:
            local_start=time.perf_counter_ns()
            with gzip.open(tmp/'snapshot.json.gz','wt',encoding='utf-8') as f:json.dump(snap,f,separators=(',',':'))
            summary['local_snapshot_write_ms']=v3.ms(local_start)
            p=time.perf_counter_ns();v3.save_cache(tmp/'indicator_cache.npz',snap['sha256'],adj_p,current_cache)
            summary['local_cache_write_ms']=v3.ms(p);summary['local_cache_compressed_bytes']=(tmp/'indicator_cache.npz').stat().st_size
            summary['local_snapshot_compressed_bytes']=(tmp/'snapshot.json.gz').stat().st_size
            if old is not None:
                fields=['symbol','revised_closes','added_keys','append_keys','historical_insert_keys','removed_keys','new_symbol','removed_symbol','structural_fallback','first_revised_day','last_revised_day']
                with (tmp/'changes.csv').open('w',newline='',encoding='utf-8') as f:
                    w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(changes)
                with (tmp/'timings.csv').open('w',newline='',encoding='utf-8') as f:
                    w=csv.writer(f);w.writerow(['method','repetition','compute_ms','planning_ms','maintenance_ms'])
                    z=summary['benchmark']
                    for m,samples in z['samples_ms'].items():
                        for i,v in enumerate(samples):w.writerow([m,i+1,v,z['planning_samples_ms'][m][i],z['maintenance_samples_ms'][m][i]])
                if o['sparse']:
                    with (tmp/'sparse.csv').open('w',newline='',encoding='utf-8') as f:
                        w=csv.writer(f);w.writerow(['affected','universe','revised','method','repetition','compute_ms','planning_ms','maintenance_ms','errors'])
                        for z in summary['sparse_benchmarks']:
                            for m,samples in z['samples_ms'].items():
                                for i,v in enumerate(samples):w.writerow([z['dirty_symbols'],z['new_symbols'],z['revised_closes'],m,i+1,v,z['planning_samples_ms'][m][i],z['maintenance_samples_ms'][m][i],z.get('errors_'+m,0)])
            summary['local_artifact_write_ms']=v3.ms(local_start)
            summary['audit_elapsed_before_summary_publish_ms']=v3.ms(t)
            (tmp/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False),encoding='utf-8')
            os.rename(tmp,dest)
        except BaseException:
            shutil.rmtree(tmp,ignore_errors=True);raise
        self.stdout.write(json.dumps({'status':summary['status'],'mode':summary['mode'],'output':str(dest),'benchmark':summary.get('benchmark'),'sparse_cases':len(summary.get('sparse_benchmarks',[]))},indent=2,allow_nan=False))
