# Task 0 前置核查记录

Run ID：`task0-preflight-20261124T2249328525118Z`

日期：2026-11-24（America/New_York）

Gate 0：未通过；Stop：已触发。

阻塞原因：Docker Linux 引擎管道不存在，Redis 未返回 PONG。测试报告 `Ran 13 tests`、`FAILED (errors=3)`；两个测试方法及一个 `setUpClass` 均因 `127.0.0.1:6379` 连接被拒绝（WinError 10061）报错，Cache 集成测试类未能执行。

## 检查结果

| 检查 | 结果 |
|---|---|
| python | PASS |
| redis_pong | FAIL |
| existing_tests | FAIL |
| summary_rows_54 | PASS |
| raw_rows_55080 | PASS |
| timed_54000_warmup_1080 | PASS |
| errors_zero | PASS |
| response_mismatches_zero | PASS |
| workload_1000_keys_30 | PASS |
| new_targets_absent | PASS |
| c3_evidence_unchanged | PASS |

## 实际计数

```json
{
  "summary_rows": 54,
  "raw_rows": 55080,
  "phases": {
    "warmup": 1080,
    "timed": 54000
  },
  "summary_errors": 0,
  "summary_response_mismatches": 0,
  "raw_errors": 0,
  "raw_response_mismatches": 0,
  "workload_rows": 1000,
  "unique_keys": 30,
  "unique_key_ids": 30,
  "tests_run": 13,
  "tests_skipped": 0,
  "tests_errors": 3,
  "tests_failures": 0
}
```

## 实际命令

```powershell
Set-Location 'D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment\rees46-redis-study'
python --version
docker exec redis-nosql-course redis-cli ping
python -m unittest discover -s tests -v
python 'D:\Course_MISM\Nosql\Project\Redis_REES46_Experiment\rees46-redis-study\results\preflight\task0-preflight-20261124T2249328525118Z\check_task0.py'
```

## Redis 检查输出

```text
failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine; check if the path is correct and if the daemon is running: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.
```

## 文件和范围

本目录新增 check_task0.py、python.log、redis.log、tests.log、task0_report.json 和 task0_report.md。
附录 Task 0 勾选项和执行记录同步更新为本次真实结果。检查脚本已加输出冲突保护；重跑时应复制到新 Run ID 目录，不覆盖本次证据。
原 C3 三个证据文件的 SHA-256、大小与修改时间前后相同，详见 JSON。未修改代码、数据库或原始 CSV。

## 执行裁定

仅执行用户指定的 Task 0，使用计划规定的固定目录；不创建 Git 工作树或提交，不进入 Task 1。
Redis 检查失败后完成其余独立核查以留下检查点；不自动启动 Docker。

## 下一任务依赖

Redis 恢复并实测返回 PONG 后，重新执行 Gate 0 核查；通过前不开始 Task 1。
