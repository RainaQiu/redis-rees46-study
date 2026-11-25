# Redis Cache-Aside 与预聚合的 REES46 实验

本项目使用 REES46 美妆电商事件，比较 Raw SQL、Pre-aggregated SQL 和 Redis Cache-Aside，并通过真实事件留出、回补与失效实验检查数据新鲜度。仓库包含实现、测试、固定工作负载、完整请求日志、分析表、图、执行记录及中英文论文。

## 从哪里开始

- **读论文：** [中文版 Word](papers/Redis_Cache_Aside_Cosmetics_Final_IEEE_CN.docx)、[英文版 Word](papers/Redis_Cache_Aside_Cosmetics_Final_IEEE_EN.docx)，或 [中文 Markdown](papers/manuscript_cn.md)、[English Markdown](papers/manuscript_en.md)。两份 Word 已包含确认后的讨论与结论。
- **复现实验：** [实验目录 README](rees46-redis-study/README.md) 提供从审计、建库到性能、新鲜度与分析的命令、参数和输入输出。
- **看结果：** [分析表](rees46-redis-study/results/analysis/)、[实验图](rees46-redis-study/figures/) 和 [执行记录](rees46-redis-study/results/task_records/)。原 C3 和修正后的 C3b 都保留。
- **了解数据：** [数据获取说明](dataset/README.md)、[数据字典](rees46-redis-study/data_dictionary.md) 和 [大文件清单](docs/large_artifacts_manifest.json)。
- **解释边界与防护：** [独立说明](Redis_REES46_Research_Guardrails_CN.md)，不混入论文正文。

## 目录

```text
.
├── rees46-redis-study/
│   ├── src/              # 数据审计、抽样、聚合、查询、缓存及实验程序
│   ├── tests/            # 单元与 Redis 集成测试
│   ├── configs/          # 固定实验配置与原始/修正工作负载
│   ├── results/          # 请求级 CSV、汇总、审计、校验和执行记录
│   ├── figures/          # 已验收实验图 SVG / PDF / PNG
│   └── data/             # 本地重建的 SQLite，Git 忽略
├── dataset/              # 本地五个月源 CSV，Git 只跟踪说明文件
├── papers/               # 最新论文、论文图及初稿存档
├── paper_tools/          # Word/论文图构建源码及引用核查记录
└── docs/                 # 数据库与源文件的大小、校验和及仓库整理记录
```

## 环境与运行

实验使用 Python 3.14.3、SQLite 3.50.4、Redis 7.4.12（Docker），Python 依赖固定于 [requirements.txt](rees46-redis-study/requirements.txt)。从仓库根目录进入实验目录后运行：

```powershell
cd rees46-redis-study
python -m pip install -r requirements.txt
docker start redis-nosql-course
docker exec redis-nosql-course redis-cli ping
python -m unittest discover -s tests -v
```

若本机尚未创建 Redis 容器，可先执行：

```powershell
docker run -d --name redis-nosql-course -p 127.0.0.1:6379:6379 redis:7.4.12
```

完整实验重跑应按实验 README 在独立副本中进行。已有结果保留在 Git 中，复现时使用新的输出目录、Run ID 和 namespace。该目录里的历史记录保留当时的本机路径与时间戳，不因上传仓库而重写。

## 数据与结果

五个月数据共 20,692,840 条事件，含 1,287,007 条购买事件。S/M/L 分别有 499,293、4,998,564、20,692,840 行。原始 CSV 和六个 SQLite 数据库合计约 10 GB，留在本地并由 Git 忽略；文件大小及 SHA-256 见大文件清单。源数据从 REES46 官方目录获取，数据库由仓库代码重建。

仓库直接保存约 54 MB 的代码、配置、实验日志与图，包括：

| 实验 | 结果 |
|---|---|
| 原 C3 | 54 Summary，55,080 Raw |
| C3b 完整日期覆盖主矩阵 | 90 Summary，91,800 Raw |
| C4 的 7 / 90 天窗口 | 各 9 Summary，9,180 Raw |
| D2 新鲜度 | 20 个受影响键的完整响应轨迹 |
| E1 分析 | 六个 CSV、analysis_summary.json、三张实验图 |

历史最终验收记录为 58/58 测试通过。归档和上传没有重跑性能或刷新实验。Git 的文本转换已禁用，以保留已有证据文件的字节和校验和。

## 论文与研究文档

- [详细实验计划](Redis_REES46_Detailed_Experiment_Plan_CN.md)
- [Task0–7 实施附录与验收](Redis_REES46_Experiment_Plan_Addendum_CN.md)
- [分阶段任务状态](Redis_REES46_Luna_Task_Breakdown_CN.md)
- [论文构建说明](paper_tools/README.md)

论文源稿延续初版的研究问题、引言与相关工作，使用最终 REES46 结果。论文的 21 条参考文献均有正文引用，相关核查说明保存在 paper_tools；初版稿件另存于 papers/archive。
