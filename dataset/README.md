# REES46 源数据

数据来源：[REES46 官方数据目录](https://rees46.com/en/datasets) → Cosmetics → [eCommerce Events History in Cosmetics Shop](https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop)。

将以下五个原始 CSV 放在本目录，保留名称和内容。它们不提交到 Git。

| 文件 | 字节数 |
|---|---:|
| 2019-Oct.csv | 482,542,278 |
| 2019-Nov.csv | 545,839,412 |
| 2019-Dec.csv | 415,302,972 |
| 2020-Jan.csv | 501,792,804 |
| 2020-Feb.csv | 488,799,986 |

校验和见 [large_artifacts_manifest.json](../docs/large_artifacts_manifest.json)。实验脚本默认从实验目录的 `../dataset/` 读取这些文件。构建、聚合与验证步骤见 [实验 README](../rees46-redis-study/README.md)。

本地生成的数据库位于 `rees46-redis-study/data/`，同样由 Git 忽略。不要将论文使用的聚合日志误认为原始事件数据；仓库保留的是请求、响应和汇总证据。
