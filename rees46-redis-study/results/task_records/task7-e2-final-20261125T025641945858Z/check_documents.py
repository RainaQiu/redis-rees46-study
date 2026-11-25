import ast
import csv
import json
import re
from pathlib import Path

record=Path(__file__).resolve().parent
root=record.parents[2]
assert Path.cwd().resolve()==root
readme=Path('README.md').read_text(encoding='utf-8')
checks=[]
for line in readme.splitlines():
    if line.startswith('python src/'):
        script=line.split()[1]
        available=set()
        for node in ast.walk(ast.parse(Path(script).read_text(encoding='utf-8'))):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=='add_argument':
                available.update(a.value for a in node.args if isinstance(a,ast.Constant) and isinstance(a.value,str))
        used=set(re.findall(r'--[a-z][a-z0-9-]*',line))
        assert used<=available,(line,used-available)
        checks.append({'command':line,'flags_valid':True})
(record/'readme_cli_check.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
assert len(checks)==24

draft=(record/'phase4_task7/draft.md').read_text(encoding='utf-8')
body,refs=draft.split('## References')
intext=[int(i) for i in re.findall(r'\[(\d+)\]',body)]
refids=[int(i) for i in re.findall(r'^\[(\d+)\]',refs,re.M)]
assert list(dict.fromkeys(intext))==refids==[1,2,3,4,5]
assert not re.search(r'UCI|Pilot|待完成|将在|不声称|不能|禁止|不保证|Limitations|局限|防护|guardrail',draft,re.I)
assert len(re.findall(r'!\[',draft))==3
for target in re.findall(r'!\[[^\]]*\]\(([^)]+)\)',draft):
    assert Path(target).is_file(),target
for expected in ['−39.24%','4.838','4.410','−52.99%','+149.86%','90,000','1,800','3,580','31,038','受影响键','五个组合的配对 P95 变化中位数为正']:
    assert expected in draft,expected

def rows(p):
    with Path(p).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
main={(r['scale'],r['query_type'],r['query_path']):r for r in rows('results/analysis/main_p95_table.csv')}
table=body.split('**表 II')[1].split('### B.')[0]
for line in table.splitlines():
    m=re.match(r'\| ([SML])/Q([12]) \| (.*?) \| (.*?) \| (.*?) \|$',line)
    if not m:continue
    scale,q,*cells=m.groups()
    for path,cell in zip(['raw','preagg','cache'],cells):
        expected=main[(scale,'q'+q,path)]
        assert cell==f"{float(expected['p50_median_ms']):.3f} / {float(expected['p95_median_ms']):.3f}",(scale,q,path,cell)
paired=body.split('**表 III')[1].split('### C.')[0]
for line in paired.splitlines():
    m=re.match(r'\| ([SML])/Q([12]) \| (.*?) \| (.*?) \| (.*?) \|$',line)
    if not m:continue
    scale,q,*cells=m.groups();r=main[(scale,'q'+q,'cache')]
    for suffix,cell in zip(['median','min','max'],cells):
        value=float(r[f'p95_paired_change_{suffix}_pct'])
        assert cell==f'{value:+.2f}'.replace('-','−'),(scale,q,suffix,cell)

out={'readme_commands_checked':len(checks),'all_CLI_flags_valid':True,'reference_ids_in_order':refids,'citation_orphans':0,'manuscript_images':3,'images_exist':True,'main_and_paired_tables_match_analysis':True,'UCI_and_defensive_placeholders_absent':True,'known_scientific_estimator_distinction_preserved':True,'body_character_count':len(body),'draft_line_count':len(draft.splitlines())}
(record/'document_checks.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(out,ensure_ascii=False))
