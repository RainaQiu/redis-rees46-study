from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys

record=Path(__file__).resolve().parent
root=record.parents[2]
assert Path.cwd().resolve()==root

def load(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def digest(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def save(name,obj):(record/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')

gate_paths={
 0:Path('results/preflight/task0-preflight-20261124T2253083578804Z/task0_report.json'),
 1:Path('results/task_records/task1-c3b-setup-20261124T225624947783Z/task1_review.json'),
 2:Path('results/c3b/formal/c3b_review.json'),
 3:Path('results/c4/c4_review.json'),
 4:Path('results/task_records/task4-d1-prepare-20261125T000714326985Z/task4_review.json'),
 5:Path('results/task_records/task5-d2-freshness-20261125T002054657865Z/task5_review.json'),
 6:Path('results/task_records/task6-e1-analysis-20261125T021914148994Z/task6_review.json')}
gates={str(n):{'path':str(p),'sha256':digest(p),'passed':load(p)[f'gate_{n}_passed']} for n,p in gate_paths.items()}
assert all(v['passed'] for v in gates.values())
technical=load(record/'technical_acceptance.json')
assert technical['technical_acceptance_passed']
docs=load(record/'document_checks.json')
assert docs['readme_commands_checked']==24 and docs['citation_orphans']==0
readme=Path('README.md')
for word in ['Rebuild in an independent study copy','C3b','C4','D1/D2','E1','Storage','RQ-to-evidence','Research Guardrails']:
    assert word in readme.read_text(encoding='utf-8')
draft=Path('../../Redis_Cache_Aside_Cosmetics_First_Draft_CN_v3.md')
assert digest(draft)==digest(record/draft.name),'Original manuscript changed since Task7 began'
assert Path('../Redis_REES46_Research_Guardrails_CN.md').is_file()
assert '技术验收已通过，文稿交接核查中' in Path('../Redis_REES46_Luna_Task_Breakdown_CN.md').read_text(encoding='utf-8')

# Gate7 is established before modifying the manuscript target.
pre={'accepted_at_utc':datetime.now(timezone.utc).isoformat(),'gates_0_to_6':gates,'gate_7_passed':True,'basis':['58 tests','formal counts and zero errors/mismatches','six DB integrity and totals','165 Redis namespace patterns empty','README CLI/input/output/resource/RQ map checked','true stage status','verified draft data and citations'],'manuscript_target_unchanged_before_all_gates':True,'draft_before_sha256':digest(draft),'approved_staged_draft_sha256':digest(record/'phase4_task7/draft.md'),'technical_report_sha256':digest(record/'technical_acceptance.json'),'README_sha256_at_gate':digest(readme)}
save('gate7_before_manuscript_handoff.json',pre)
shutil.copyfile(record/'phase4_task7/draft.md',draft)
assert digest(draft)==pre['approved_staged_draft_sha256']

readme.write_text(readme.read_text(encoding='utf-8').replace("The addendum Tasks 0–6 have passed. Task7's current acceptance artifacts are in `results/task_records/task7-e2-final-20261125T025641945858Z/`; its final status is recorded in `task7_review.json` once the documentation and manuscript handoff checks finish.","All addendum Tasks 0–7 have passed. Final acceptance and the completed manuscript handoff are recorded in `results/task_records/task7-e2-final-20261125T025641945858Z/task7_review.json` and `task7_completion.md`."),encoding='utf-8')
luna=Path('../Redis_REES46_Luna_Task_Breakdown_CN.md')
luna.write_text(luna.read_text(encoding='utf-8').replace('E2 | 技术验收已通过，文稿交接核查中','E2 | 已完成；Gate7通过，论文已交接'),encoding='utf-8')
plan=Path('../Redis_REES46_Experiment_Plan_Addendum_CN.md')
text=plan.read_text(encoding='utf-8')
start=text.index('## Task 7：');end=text.index('## 4. Luna 执行规则',start)
block=text[start:end].replace('- [ ]','- [x]')
note='''**Task 7 执行结果（2026-11-24，America/New_York）：** E2 完成，Gate 0–7 全部通过，未触发 Stop。Run/记录目录为 `task7-e2-final-20261125T025641945858Z`。最终测试 **58/58**；C3b Summary90/Raw91,800；C4 两窗口各 Summary9/Raw9,180；Freshness20行；正式结果 errors/mismatches=0；图表与JSON非空；165个已知 Redis 实验模式无遗留；S/M/L、Refresh、T0/Heldout 六库 `integrity_check=ok`，Raw/日级聚合计数与金额一致。旧实现、配置、数据库及全部既有结果的 SHA-256、大小、修改时间未变。

**复现与论文交接：** README 已补全环境、输入、重跑隔离、Audit→Benchmark→Freshness→E1顺序、24条CLI命令、参数、输出、磁盘和RQ1–RQ3映射；Luna清单保留A1–C3历史并补充所有实际阶段状态。先写入 Gate7 验收凭据，再修改指定 First Draft。正文采用 REES46 实测表和三图，区分配对变化与路径中位数，移除旧UCI结果和待办说明。按用户本轮要求，原Task7中拟置于正文的 Limitations/防护语句集中到 [Research Guardrails](Redis_REES46_Research_Guardrails_CN.md)；方法事实、统计定义和实测波动保留在正文。引用由官方原始页面核对；Kaggle正文不可读的访问情况在独立说明和引用记录中披露。没有重跑性能或刷新实验。

**核查细节：** 本轮审计脚本最初将数值型stale标记按布尔字符串解析，已修正检查器后通过；CLI检查器正则最初漏掉选项中的数字，已修正，不涉及实验实现；文稿检查移除了残留防护表述。只读文档核查的三项表述建议及实际Smoke路径补充已落实。详见 [Task7完成报告](rees46-redis-study/results/task_records/task7-e2-final-20261125T025641945858Z/task7_completion.md)、同目录技术验收/交接凭据/最终清单。

'''
block=block.replace('**Acceptance Gate 7:**',note+'**Acceptance Gate 7:**')
text=text[:start]+block+text[end:]
start=text.index('## 6. “实验全部完成”的定义');end=text.index('## 7. 禁止临时新增',start)
text=text[:start]+text[start:end].replace('- [ ]','- [x]')+text[end:]
text=text.replace('| 7 E2 Final Check | 待执行 | — | — | — | — |','| 7 E2 Final Check | 已完成 | task7-e2-final-20261125T025641945858Z | README、Luna状态、Guardrails、First Draft；[完成报告](rees46-redis-study/results/task_records/task7-e2-final-20261125T025641945858Z/task7_completion.md) | Gate7通过；58/58测试；六库完整；全部数量正确；无遗留；论文已交接；无Stop | 2026-11-24 |')
plan.write_text(text,encoding='utf-8')
subprocess.run([sys.executable,str(record/'check_documents.py')],check=True)

before=load(record/'before_manifest.json')
changes=[]
for name,expected in before.items():
    p=Path(name)
    if {'size':p.stat().st_size,'mtime_ns':p.stat().st_mtime_ns,'sha256':digest(p)}!=expected:changes.append(name)
assert changes==[],changes
report={'task':7,'record_run_id':record.name,'gate_7_passed':True,'all_gates_0_through_7_passed':True,'stop_triggered':False,'tests_passed':58,'formal_counts':technical['formal_counts'],'freshness_rows':20,'databases_integrity_ok':list(technical['databases']),'redis_known_patterns_checked':165,'redis_namespace_leftovers':0,'README_commands_checked':24,'citations_checked':5,'citations_orphans':0,'manuscript_handoff_after_all_gates':True,'paper_contains_UCI_results':False,'guardrails_separate':True,'prior_evidence_changed':changes,'new_experiments_run':False,'manuscript':str(draft.resolve()),'manuscript_sha256':digest(draft),'guardrails':str(Path('../Redis_REES46_Research_Guardrails_CN.md').resolve()),'next_task':'none in the authorized addendum','completed_at_utc':datetime.now(timezone.utc).isoformat()}
save('task7_review.json',report)
for file in [readme,luna,plan,draft,Path('../Redis_REES46_Research_Guardrails_CN.md')]:
    out=record/'after'/file.name;out.parent.mkdir(exist_ok=True);shutil.copy2(file,out)
save('deliverable_hashes.json',{str(p.resolve()):{'sha256':digest(p),'size_bytes':p.stat().st_size} for p in [readme,luna,plan,draft,Path('../Redis_REES46_Research_Guardrails_CN.md')]})
print('Gate0-7 passed; manuscript handed off; prior evidence unchanged')
