"""Paired, read-only end-to-end maintenance experiment. No source writes.

Run from the Django project root. The frozen corpact_shadow engine, adapter
and settings remain unchanged. All generated snapshots are private local files.
"""
import csv
from datetime import date, datetime, timezone
import gzip
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import tempfile
import uuid

import django
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, no_translations
import numpy as np
import scipy

from corpact_shadow import v3
from corpact_shadow.engine import digest, validate_panel
from corpact_shadow.universe import discover, symbol
from corpact_shadow.e2e_checksums import HASH_MODES, fingerprints, dirty_symbols, assert_map_equal
from corpact_shadow.e2e_source import TimedSources
from corpact_shadow.e2e_protocol import (now, ms, replacement_histories, make_old,
    persist, exact_check, write_json, path_run)



def day(value):
    result=date.fromisoformat(value).isoformat()
    if result!=value: raise ValueError('Date must be YYYY-MM-DD')
    return result


def utc(): return datetime.now(timezone.utc).isoformat()


def write_csv(path, rows):
    if not rows: return
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)


def stats(xs):
    return dict(median=statistics.median(xs),min=min(xs),max=max(xs))


def hardware():
    result=dict(platform=platform.platform(),machine=platform.machine(),
                python=platform.python_version(),django=django.get_version(),
                numpy=np.__version__,scipy=scipy.__version__,logical_cpu_count=os.cpu_count())
    try:
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            if line.startswith('model name'):
                result['cpu_model']=line.split(':',1)[1].strip();break
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemTotal:'):
                result['host_mem_total']=line.split(':',1)[1].strip();break
    except OSError: pass
    return result




class Command(BaseCommand):
    help='Read-only checksum + partial extraction end-to-end experiment'
    requires_system_checks=[]
    requires_migrations_checks=False

    def add_arguments(self,p):
        p.add_argument('--check',action='store_true',help='Metadata and source schema preflight only')
        p.add_argument('--probe-only',action='store_true',help='Checksum probes and full SQL/Python parity only; no workload timing')
        p.add_argument('--confirm-select-only',action='store_true',help='Operator confirms DBA-verified SELECT-only account')
        p.add_argument('--date',help='Inclusive cutoff YYYY-MM-DD')
        scope=p.add_mutually_exclusive_group();scope.add_argument('--all-symbols',action='store_true');scope.add_argument('--symbols',nargs='+')
        p.add_argument('--workloads',nargs='+',default=['0','1','5','20','100','all'],help='Dirty counts, all, and/or append')
        p.add_argument('--seeds',nargs='+',type=int,default=[42]);p.add_argument('--reps',type=int,default=5)
        p.add_argument('--expect-differing',type=int,help='Optional assertion on number of replaceable symbols')
        p.add_argument('--append-from',help='Prior cutoff for same-capture append simulation')
        p.add_argument('--previous',type=Path,help='Existing observed snapshot.json.gz for append (in place of --append-from)')
        p.add_argument('--hash-mode',choices=HASH_MODES,default='crc32')
        p.add_argument('--checksum-probes',type=int,default=5,help='Untimed-setup, separately logged query probe repetitions per table')
        p.add_argument('--buffer-cache-note',default='Unknown server buffer state; repeated runs after setup, likely warm; no cache flushing')
        p.add_argument('--fsync',action='store_true',help='Durable local file/directory sync in both paths; default buffered')
        p.add_argument('--keep-artifacts',action='store_true',help='Keep each repetition local artifact; default remove after exact validation')
        cfg=getattr(settings,'CORPACT_SHADOW',{})
        p.add_argument('--database',default=cfg.get('mysql_alias','corpact_readonly'))
        p.add_argument('--max-rows',type=int,default=cfg.get('max_total_rows',1500000))
        p.add_argument('--output',type=Path,default=Path(cfg.get('state_dir','corpact_shadow_outputs'))/'e2e')

    @no_translations
    def handle(self,*args,**o):
        try: self.run(o)
        except Exception as e: raise CommandError(str(e)) from e

    def run(self,o):
        cfg=getattr(settings,'CORPACT_SHADOW',{});alias=o['database']
        if not o['confirm_select_only']: raise ValueError('DBA must verify SELECT-only grants; then use --confirm-select-only')
        if alias not in cfg.get('allowed_mysql_aliases',(cfg.get('mysql_alias','corpact_readonly'),)):
            raise ValueError('Database alias not approved')
        if not 1<=o['reps']<=50 or not 1<=o['checksum_probes']<=20 or not 1<=o['max_rows']<=5000000:
            raise ValueError('Invalid repetition or row cap')
        if not o['seeds'] or len(set(o['seeds']))!=len(o['seeds']) or any(s<0 or s>=2**32 for s in o['seeds']):
            raise ValueError('Seeds must be unique integers in [0,2^32)')
        cap=int(cfg.get('max_universe_symbols',1000))
        if not 1<=cap<=10000: raise ValueError('Invalid universe cap')
        explicit=o['symbols'] or ([] if o['all_symbols'] else cfg.get('symbols',[]))
        scope=sorted(set(symbol(s) for s in explicit)) if explicit else discover(cap)
        if not scope or len(scope)>cap: raise ValueError('Empty or oversized scope')
        source=TimedSources(cfg,alias,o['max_rows'])
        with source.readonly(): server=source.server_info()
        if o['check']:
            pre=source.preflight();self.stdout.write(json.dumps(dict(status='preflight_ok',server=server,adapter=pre,scope_size=len(scope)),indent=2));return
        if not o['date']: raise ValueError('--date required')
        cutoff=day(o['date']);work=o['workloads'];mode=o['hash_mode']
        if len(set(work))!=len(work) or any(w not in ('all','append') and not w.isdecimal() for w in work):
            raise ValueError('Workloads must be unique nonnegative counts, all, or append')
        if 'append' in work:
            if bool(o['previous'])==bool(o['append_from']): raise ValueError('Append requires exactly one of --previous or --append-from')
        elif o['previous'] or o['append_from']: raise ValueError('Previous cutoff/snapshot only applies to append')
        # Private experiment root; pending directory published only after all checks.
        root=o['output'].expanduser().resolve();root.mkdir(parents=True,exist_ok=True,mode=0o700)
        tag=cutoff+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'_'+uuid.uuid4().hex[:8]
        tmp=Path(tempfile.mkdtemp(prefix='.pending_',dir=root));dest=root/tag
        old_umask=os.umask(0o077)
        try:
            self.experiment(o,source,scope,cutoff,mode,work,server,tmp)
            os.rename(tmp,dest)
        except BaseException:
            shutil.rmtree(tmp,ignore_errors=True);raise
        finally: os.umask(old_umask)
        self.stdout.write(json.dumps(dict(status='checksum_parity_verified' if o['probe_only'] else 'exact_e2e_verified',output=str(dest),summary=str(dest/('checksum_probes.csv' if o['probe_only'] else 'summary.csv'))),indent=2))

    def experiment(self,o,source,scope,cutoff,mode,work,server,tmp):
        setup_start=now();probes=[];probe_maps={};captured=utc()
        # First access is merely cold-ish/unverified. Metadata reads precede it.
        # No FLUSH, restart, cache manipulation or production writes.
        # All probe and setup reads share the same consistent InnoDB snapshot.
        with source.readonly():
            for r in range(o['checksum_probes']):
                for role in (('raw','adjusted') if r%2==0 else ('adjusted','raw')):
                    m,h=source.checksums(role,scope,cutoff,mode)
                    if role in probe_maps: assert_map_equal(probe_maps[role],m,'Repeated source checksum')
                    probe_maps[role]=m
                    probes.append(dict(table=role,repetition=r+1,cache_condition='first_access_unverified_coldish' if r==0 else 'repeated_likely_warm',**h))
            raw,raw_stats=source.timed_read('raw',scope,cutoff)
            current,adj_stats=source.timed_read('adjusted',scope,cutoff)
        if not current: raise ValueError('Empty adjusted target')
        # Mandatory cross-language normalization parity, for both tables.
        for role,panel in (('raw',raw),('adjusted',current)):
            assert_map_equal(fingerprints(panel,mode),probe_maps[role],role+' SQL/Python parity')
        for role,s in (('raw',raw_stats),('adjusted',adj_stats)):
            if s['rows_read']!=next(x['checksum_input_rows'] for x in probes if x['table']==role):
                raise ValueError('Checksum and adapter physical row counts disagree')
        if o['probe_only']:
            write_csv(tmp/'checksum_probes.csv',probes);write_json(tmp/'checksum_probes.json',probes)
            write_json(tmp/'exact_sql.json',source.sql_log)
            write_json(tmp/'metadata.json',dict(status='checksum_parity_verified',cutoff=cutoff,scope=scope,
                hash_mode=mode,server=server,environment=hardware(),raw_setup=raw_stats,adjusted_setup=adj_stats,
                cache_condition=o['buffer_cache_note'],setup_ms=ms(setup_start),
                row_cap=source.total,timeout_ms_hint=source.timeout))
            (tmp/'ASSUMPTIONS.txt').write_text(ASSUMPTIONS,encoding='utf-8');return
        expected_p=v3.prepare(current);current_map=probe_maps['adjusted']
        replace=replacement_histories(raw,current);eligible=sorted(replace)
        if o['expect_differing'] is not None and len(eligible)!=o['expect_differing']:
            raise ValueError(f'Expected {o["expect_differing"]} differing symbols, found {len(eligible)}')
        metadata=dict(schema=1,kind='observed_adjusted',scope=scope,database_alias=source.alias,
                      source=source.metadata()['adjusted'],cutoff=cutoff,captured_at_utc=captured)
        cases=[]
        for seed in o['seeds']:
            order=list(np.random.default_rng(seed).permutation(eligible))
            seen=set()
            for w in work:
                if w=='append':continue
                n=len(order) if w=='all' else int(w)
                if n>len(order): raise ValueError(f'Workload {n} exceeds differing symbols {len(order)}')
                if n in seen: continue
                seen.add(n);selected=[str(s) for s in order[:n]]
                old=make_old(current,replace,selected)
                cases.append((f'restate_seed{seed}_k{n}',seed,'simulated_raw_closes_on_shared_adjusted_grid',old,selected,cutoff))
        if 'append' in work:
            if o['previous']:
                with gzip.open(o['previous'],'rt',encoding='utf-8') as f: snap=json.load(f)
                if snap['schema']!=1 or snap['kind']!='observed_adjusted' or snap['scope']!=scope or snap['database_alias']!=source.alias or snap['source']!=metadata['source']:
                    raise ValueError('Append snapshot scope/source mismatch')
                prior_cutoff=day(snap['cutoff']);old=snap['panel'];validate_panel(old)
                if digest(old)!=snap['sha256']: raise ValueError('Prior snapshot integrity mismatch')
                kind='observed_snapshot_append_if_prefix_equal'
            else:
                prior_cutoff=day(o['append_from']);old={s:[r for r in rows if r[0]<=prior_cutoff] for s,rows in current.items()}
                old={s:rows for s,rows in old.items() if rows};kind='same_capture_cutoff_append_simulation'
            if prior_cutoff>=cutoff: raise ValueError('Append cutoff must advance')
            if any(d>prior_cutoff for rows in old.values() for d,_ in rows):raise ValueError('Previous snapshot exceeds its cutoff')
            jobs,_=v3.plan(v3.prepare(old),expected_p)
            if not jobs or any(k!='append' for k,_ in jobs.values()):
                raise ValueError('Not a pure nonempty append workload: prefix revisions, new/removed symbols or no append; refusing to mislabel')
            cases.append(('append',None,kind,old,sorted(jobs),prior_cutoff))
        if not cases: raise ValueError('No workloads selected')
        setup_ms=ms(setup_start);samples=[];summaries=[];case_meta=[]
        for case_id,seed,kind,old,expected_dirty,prior_cutoff in cases:
            case_start=now();prior=tmp/(case_id+'_prior');old_p=v3.prepare(old);old_cache=v3.build(old_p)
            old_map=fingerprints(old,mode)
            # Guard setup collisions or unexpected dirtiness before timing. The
            # expected set is used only for verification, not for timed selection.
            if set(dirty_symbols(old_map,current_map))!=set(expected_dirty):
                raise ValueError(f'{case_id}: simulated dirty set differs from checksum detection (collision or unsupported data)')
            prior_meta=dict(metadata,kind='local_experiment_previous',cutoff=prior_cutoff,simulation=kind)
            persist(prior,old,old_p,old_cache,old_map,mode,prior_meta,o['fsync'])
            prior_setup_ms=ms(case_start);del old_p,old_cache
            case_meta.append(dict(workload=case_id,seed=seed,kind=kind,expected_dirty=expected_dirty,prior_cutoff=prior_cutoff,
                                  previous_rows=sum(map(len,old.values())),target_rows=sum(map(len,current.values())),previous_setup_ms=prior_setup_ms))
            self.stderr.write(f'{case_id}: {len(expected_dirty)} dirty symbols; starting {o["reps"]} paired repetitions')
            case_samples=[]
            for rep in range(o['reps']):
                # Rotate FULL/SELECTIVE first position across repetitions/cases.
                order=('FULL','SELECTIVE') if (rep+len(case_meta)-1)%2==0 else ('SELECTIVE','FULL')
                outputs={};paths={}
                for method in order:
                    path=tmp/f'{case_id}_r{rep+1}_{method}';paths[method]=path
                    outputs[method]=path_run(method,source,scope,cutoff,mode,prior,path,o['fsync'],metadata)
                t=now();f,fp,fc,fmap,_=outputs['FULL'];s,sp,sc,smap,dirty=outputs['SELECTIVE']
                # Exact target stability: each FULL read must match the setup
                # capture. No checksum-only claim of exact consistency.
                if fp.keys()!=expected_p.keys() or any(not np.array_equal(a,b) for k in fp for a,b in zip(fp[k],expected_p[k])):
                    raise AssertionError('Source changed during experiment; discard run and rerun after upstream jobs finish')
                assert_map_equal(current_map,smap,'Full vs selective current source')
                if set(dirty)!=set(expected_dirty):raise AssertionError('Detected dirty set mismatch')
                cells,states=exact_check(fp,fc,sp,sc)
                verification=ms(t)
                # One row per workload/repetition; retain all stage values and
                # actual order. Ratio of totals and ratio of medians are distinct.
                row=dict(workload=case_id,seed=seed,kind=kind,affected=len(expected_dirty),universe=len(current),repetition=rep+1,
                         first_method=order[0],cache_condition='post_setup_repeated_likely_warm',
                         compared_output_cells=cells,compared_rsi_state_cells=states,errors=0,verification_ms=verification,
                         total_speedup=f['total_ms']/s['total_ms'])
                for label,values in (('full',f),('selective',s)):
                    row.update({f'{label}_{k}':v for k,v in values.items()})
                samples.append(row);case_samples.append(row)
                if not o['keep_artifacts']:
                    for path in paths.values():shutil.rmtree(path)
                del outputs,fp,fc,sp,sc
            if not o['keep_artifacts']:shutil.rmtree(prior)
            summary=dict(workload=case_id,seed=seed,kind=kind,affected=len(expected_dirty),universe=len(current),repetitions=len(case_samples))
            numeric=[k for k in case_samples[0] if k.startswith(('full_','selective_')) or k in ('total_speedup','verification_ms')]
            for k in numeric:
                for stat,value in stats([r[k] for r in case_samples]).items():summary[f'{k}_{stat}']=value
            summary['ratio_of_median_totals']=summary['full_total_ms_median']/summary['selective_total_ms_median']
            summary['median_read_normalize_saving_ms']=statistics.median([(r['full_read_ms']+r['full_normalize_ms'])-(r['selective_read_ms']+r['selective_normalize_ms']) for r in case_samples])
            # Largest X consistent with a gain, holding all other measured costs fixed, per pair.
            summary['median_break_even_X_ms']=statistics.median([r['full_total_ms']-(r['selective_total_ms']-r['selective_checksum_query_ms']) for r in case_samples])
            summaries.append(summary)
            self.stderr.write(f'{case_id}: exact verification passed; median total ratio {summary["ratio_of_median_totals"]:.3f}')
        # Concise companion to the wide summary; the wide file preserves all
        # min/max/median stages and the raw files preserve paired observations.
        brief=[]
        for z in summaries:
            keys=['workload','seed','kind','affected','universe','repetitions','ratio_of_median_totals',
                  'median_break_even_X_ms','median_read_normalize_saving_ms']
            keys += [f'{m}_{stage}_median' for m in ('full','selective') for stage in
                     ('cache_load_ms','checksum_query_ms','checksum_compare_ms','read_ms','normalize_ms',
                      'prepare_ms','plan_repair_ms','persist_ms','total_ms','rows_read','checksum_input_rows','checksum_result_rows')]
            keys += ['full_total_ms_min','full_total_ms_max','selective_total_ms_min','selective_total_ms_max',
                     'total_speedup_min','total_speedup_max']
            brief.append({k:z[k] for k in keys})
        write_csv(tmp/'paper_summary.csv',brief)
        seed_summary=[]
        for affected in sorted({z['affected'] for z in summaries if z['seed'] is not None}):
            zz=[z for z in summaries if z['affected']==affected and z['seed'] is not None]
            group=dict(affected=affected,seeds=len(zz))
            for k in ('full_total_ms_median','selective_total_ms_median','selective_checksum_query_ms_median','ratio_of_median_totals'):
                for stat,value in stats([z[k] for z in zz]).items():group[k+'_across_seeds_'+stat]=value
            seed_summary.append(group)
        write_csv(tmp/'seed_summary.csv',seed_summary)
        write_csv(tmp/'samples.csv',samples);write_csv(tmp/'summary.csv',summaries);write_csv(tmp/'checksum_probes.csv',probes)
        write_json(tmp/'samples.json',samples);write_json(tmp/'summary.json',summaries)
        write_json(tmp/'checksum_probes.json',probes);write_json(tmp/'exact_sql.json',source.sql_log)
        write_json(tmp/'metadata.json',dict(status='exact_e2e_verified',cutoff=cutoff,captured_at_utc=captured,scope=scope,
            source_models=source.metadata(),mysql_alias=source.alias,server=server,environment=hardware(),hash_mode=mode,
            setup_ms=setup_ms,raw_setup=raw_stats,adjusted_setup=adj_stats,eligible_differing_symbols=len(eligible),cases=case_meta,
            cache_condition=o['buffer_cache_note'],fsync=o['fsync'],row_cap=source.total,batch_cap=source.cap,batch_size=source.batch,
            timeout_ms_hint=source.timeout,reps=o['reps'],seeds=o['seeds'],artifacts_retained=o['keep_artifacts'],
            validation='Every pair exact on symbol/date/cents, six indicator outputs with NaNs equal, two terminal RSI delays; oracle outside timed totals',
            total_scope='Source transaction/read/normalization, previous local cache load (selective only), preparation, repair/rebuild, checksum detection and map persistence (selective only), and identical local gzip/NPZ persistence; excludes setup and oracle validation'))
        (tmp/'ASSUMPTIONS.txt').write_text(ASSUMPTIONS,encoding='utf-8')


ASSUMPTIONS='''READ-ONLY E2E EXPERIMENT
Both timed paths use the adjusted table; raw is preparation only. Selected old
closes are raw values on common dates, with the complete adjusted key grid.
No source mutation, authenticated event arrival, or actual prior adjusted
version is inferred by this simulation. Append reads whole dirty histories;
counts alone do not prove the old prefix is unchanged. A prior observed snapshot
or explicitly simulated earlier cutoff is checked exactly. Separate read-only
repeatable-read transactions per timed path; FULL must exactly match setup.
Every selective result is checked against FULL, including date/close arrays,
NaNs and terminal RSI state. A failed check aborts without publishing results.
Both paths serialize the full local snapshot and NPZ cache; only SELECTIVE
also writes the checksum map. FULL retains the original artifact contract.
Selective cache load is timed; no resident cache or partitioned persistence is
assumed. Setup of the previous files and independent validation are excluded.
Buffered writes by default; --fsync includes local file and directory sync.
The checksum SELECT scans the scoped table and returns one row per symbol.
checksum_input_rows counts scoped physical input rows, NOT MySQL rows_examined
or bytes physically read; returned detail rows are separately recorded. SQL
cap is a fail-closed logical bound, not a server scan or CPU bound. Use DBA
approved SELECT-only credentials; MAX_EXECUTION_TIME is a MySQL optimizer hint,
not an absolute wall-clock/resource guarantee. No flush or cache manipulation.
First-access probes are cold-ish only in the sense of first process access;
server and OS cache state is unknown. Timed paths follow setup and likely warm.
Fingerprint collisions remain possible, particularly CRC32 sums. Optional
SHA256 two-limb sum is stronger but not collision-free. SQL decimal grammar
is deliberately restricted; unsupported values and SQL/Python parity failures
abort. FLOAT-to-string differences across server/driver are not assumed away.
A validated experiment does not prove a production checksum will never miss a
change. Production would require a complete version/event journal or periodic
exact reconciliation. No impact on production traffic is measured; run in
staging or a low-load window after upstream jobs finish. Local artifacts may
contain proprietary data: share only aggregate reports and scrub metadata.
'''
