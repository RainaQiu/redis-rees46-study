"""Read-only final Task7 acceptance. Run from study root; no experiment rerun."""
import csv
import hashlib
import json
import platform
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
import redis

RECORD = Path(__file__).resolve().parent
ROOT = RECORD.parents[2]
assert Path.cwd().resolve() == ROOT

def rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))

def save(name, value):
    (RECORD/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

report={'task':7,'record_run_id':RECORD.name,'checks':{}}
before=json.loads((RECORD/'before_manifest.json').read_text())
test=subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-v'],capture_output=True,text=True)
(RECORD/'tests_full.log').write_text(test.stdout+test.stderr,encoding='utf-8')
report['test_exit_code']=test.returncode
assert test.returncode==0, 'Unit tests failed'
assert 'Ran 58 tests' in test.stderr
report['tests_passed']=58
print('58 tests passed',flush=True)

report['formal_counts']={}
for directory,ns,nr,nt in [('results',54,55080,54000),('results/c3b/formal',90,91800,90000),('results/c4/window_7',9,9180,9000),('results/c4/window_90',9,9180,9000)]:
    summary=rows(Path(directory)/'benchmark_summary.csv');raw=rows(Path(directory)/'benchmark_raw.csv')
    assert len(summary)==ns and len(raw)==nr
    assert sum(int(s['timed_requests']) for s in summary)==nt
    for s in summary:
        assert int(s['errors'])==int(s['response_mismatches'])==int(s['warmup_errors'])==0
        assert int(s['timed_requests'])==1000
        if s['query_path']=='cache':
            assert int(s['cache_hits'])==970 and int(s['cache_misses'])==int(s['backend_queries'])==30
    report['formal_counts'][directory]={'summary':ns,'raw':nr,'timed':nt,'warmup':nr-nt,'errors':0,'mismatches':0}
report['checks']['formal_counts_and_errors']=True
f=rows('results/freshness_results.csv')
assert len(f)==len({r['key_id'] for r in f})==20
assert sum(int(r['stale_before']) for r in f)==20
assert sum(int(r['stale_after']) for r in f)==0
assert all(int(r['t2_ttl'])>0 and int(r['t3_ttl_before_del'])>0 for r in f)
report['freshness']={'unique_keys':20,'stale_before':20,'stale_after':0,'ttl_positive':True}

report['databases']={}
for name in ['rees46_S','rees46_M','rees46_L','refresh_M','refresh_M_T0','refresh_M_heldout']:
    path=Path('data')/(name+'.db')
    conn=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        check=conn.execute('PRAGMA integrity_check').fetchall()
        assert check==[('ok',)],(name,check)
        total=conn.execute('SELECT COUNT(*) FROM events_raw').fetchone()[0]
        purchase=conn.execute("SELECT COUNT(*),SUM(price_cents) FROM events_raw WHERE event_type='purchase'").fetchone()
        table_counts={}
        if name!='refresh_M_heldout':
            for table in ['daily_brand_metrics','daily_brand_product_metrics']:
                schema=conn.execute(f'PRAGMA table_info({table})').fetchall()
                columns=[s[1] for s in schema]
                count_col=next(c for c in columns if c in ['purchase_event_count','purchase_count','event_count'])
                value_col=next(c for c in columns if c in ['purchase_value_cents','value_cents','observed_purchase_value_cents'])
                assert conn.execute(f'SELECT SUM({count_col}),SUM({value_col}) FROM {table}').fetchone()==purchase
                table_counts[table]=conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        report['databases'][name]={'integrity_check':'ok','total_rows':total,'purchase_count':purchase[0],'value_cents':purchase[1],'table_rows':table_counts,'size_bytes':path.stat().st_size}
    finally: conn.close()
    print(name+' integrity/counts ok',flush=True)
save('database_checks.json',report['databases'])

client=redis.Redis(host='127.0.0.1',port=6379,db=0)
assert client.ping()
owned=[]
for directory in report['formal_counts']:
    for r in rows(Path(directory)/'benchmark_summary.csv'):
        owned.append('rees46:'+r['namespace']+':*')
owned+=['rees46:d2-freshness-v1:*','rees46:c3b-workload-smoke*','rees46:d2-sentinel:d2-freshness-v1']
left={p:[k.decode() for k in client.scan_iter(match=p,count=1000)] for p in sorted(set(owned))}
assert all(not ks for ks in left.values()),left
report['redis']={'ping':'PONG','server_version':client.info('server')['redis_version'],'patterns_checked':len(left),'leftovers':0}
save('redis_namespace_checks.json',left)
client.close()
exports=list(Path('figures').glob('*'))+list(Path('results/analysis').glob('*'))
assert len(list(Path('figures').glob('*.svg')))==3
assert all(p.is_file() and p.stat().st_size>0 for p in exports)
for p in Path('results/analysis').glob('*.json'):json.loads(p.read_text(encoding='utf-8'))
assert len(rows('results/analysis/claims_evidence_map.csv'))==702
report['checks']['analysis_outputs_nonempty']=True

changed=[]
for name,expected in before.items():
    p=Path(name)
    now={'size':p.stat().st_size,'mtime_ns':p.stat().st_mtime_ns,'sha256':hashlib.file_digest(p.open('rb'),'sha256').hexdigest()}
    if now!=expected:changed.append(name)
assert not changed, changed
report['checks']['all_prior_code_DB_results_unchanged']=True
report['checks']['database_integrity_and_aggregate_totals']=True
report['checks']['redis_namespaces_empty']=True
report['environment']={'python':platform.python_version(),'sqlite':sqlite3.sqlite_version,'platform':platform.platform(),'free_bytes':shutil.disk_usage('.').free}
report['technical_acceptance_passed']=True
save('technical_acceptance.json',report)
print('Technical final acceptance passed',flush=True)
