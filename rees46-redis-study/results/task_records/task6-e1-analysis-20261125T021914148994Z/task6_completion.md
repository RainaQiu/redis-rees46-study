# Task 6 E1 完成报告

日期：2026-11-24（America/New_York）

Run ID：`e1-707d22988e2e4a87a6b99fbef05271c9`；记录目录：`task6-e1-analysis-20261125T021914148994Z`。

**Gate 6 通过；未触发 Stop；Task 7 未执行，First Draft 未修改。**

## 文件、命令与验证

新增 src/analyze_results.py、tests/test_analyze_results.py；requirements.txt 仅追加 matplotlib==3.11.2。生成六个CSV、analysis_summary.json和三组SVG/PDF/PNG。

```powershell
python -m unittest tests.test_analyze_results -v
python -m unittest discover -s tests -v
python src/analyze_results.py --c3-original results/benchmark_summary.csv --c3b results/c3b/formal/benchmark_summary.csv --c4-root results/c4 --freshness results/freshness_results.csv --output-dir results/analysis --figure-dir figures
```

针对性12/12、全套58/58通过。独立审查发现两项Important（预热错误绕过与证据映射不精确），均先写失败测试再修复并通过全套测试；没有重跑基准或D2。
首轮pip因本地代理127.0.0.1:9674不可用失败；仅安装子进程绕过代理，从官方PyPI安装Matplotlib3.11.2并固定版本，全局代理/索引配置未改。Pandas3严格整数dtype导致新增解释测试初次Fixture赋值失败，已修正并重新观察预期RED后实现；所有日志保留。

## 表格与数字回溯

| 文件 | 行数 |
|---|---:|
| main_p95_table.csv | 18 |
| c3_vs_c3b_sensitivity.csv | 6 |
| c4_window_table.csv | 6 |
| cache_backend_table.csv | 6 |
| freshness_table.csv | 1 |
| claims_evidence_map.csv | 702 |

697个数值/布尔表格单元格都有精确来源SHA、行筛选、源列、运算、参数和单位。独立验收不调用分析实现，逐条重新解释702个证据配方，核对源CSV、目标单元格和值；其中5条为输入行数证明。
三张PNG均已逐一视觉检查，SVG可解析、PDF有效、PNG为300DPI，未发现实质遮挡或裁切。三图为同一数据的SVG主输出和PDF/PNG配套格式，不新增实验因子。

## 数据支持的结论与边界

主性能表使用C3b五轮，报告P50/P95各轮Median/Min/Max；Cache vs Preagg先按相同repeat计算变化再汇总。Hit/Miss P95单独保留，不按命中率加权推导P95。
所有Cache组Backend降低97%；按同轮P95变化中位数，仅L/Q2改善（-39.240237%），其余五个Scale×Query组合更慢。9/18个配置被标记unstable_local_timing，所有轮次保留。
L/Q2的配对变化范围为-52.986352%至+149.858606%，轮次方向混合；其Cache路径P95中位数4.838270ms反而高于Preagg的4.409670ms。这是不同汇总口径，图展示各路径中位数，配对表展示同轮变化，二者不能互相替代。
Q1 Preagg的本地P95中位数约0.161–0.163ms，三规模Cache的配对中位数均更慢；预聚合已经很快，但未指定业务SLO，不能断言通用的足够快。
C4同品牌/同序请求下，7天Cache比Preagg慢，90天更快；仅作为L/Q2补充窗口证据，不推断通用阈值或生产因果。原C3单独报告方向/范围，六组方向与C3b一致；原窗口越界证据保留，未合并Raw行。
D2受控串行20个Key：TTL-only stale rate=100%，精确失效后T1正确率=100%；不宣称并发一致性。限制包括单机、串行、合成热度、五个月数据、purchase非独立订单、币种未知和不声明统计显著性。

## 暂留Minor与后续依赖

两项非阻塞改进已记录：通用汇总器对缺失/非有限Hit/Miss P95的拒绝可加强；通用CLI对嵌套输出目录的拒绝可加强。本次所有真实Cache组件百分位完整有限，且两个指定输出目录分离，预检已独立确认，实际结果不受影响。
所有原数据、数据库、D1/D2、C3/C3b/C4和workload的SHA-256、大小及修改时间未变。固定非Git目录以Run ID、快照和哈希追溯；三图使用单一可复现分析脚本，未新增冗余图生成器。Gate6依赖满足，下一步Task7负责复现文档、最终核查和论文交接。
