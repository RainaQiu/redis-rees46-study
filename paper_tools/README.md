# 论文构建源码

这里保存中英文源稿、引用核查记录和 Word/单栏图构建程序。最新交付文件在 [papers](../papers/)。英文 Word 使用当前项目目录中作者已另存和调整版式的版本，仓库以稳定文件名保存其完整副本。

从仓库根目录执行以下命令，可以根据源稿和已有分析 CSV 重建论文：

```powershell
python -m pip install -r paper_tools/requirements.txt
python paper_tools/build_manuscripts.py
```

输入：

- `paper_cn.md` / `paper_en.md`：包括已确认的五段讨论及结论；表和图位置使用占位符。
- `../rees46-redis-study/results/analysis/`：已经计算并验收的分析 CSV。
- `../papers/archive/Redis_Cache_Aside_Cosmetics_First_Draft_IEEE.docx`：原 IEEE 风格 Word 样式来源。
- `refs_b.json` 及原稿文献：用于修正文献元数据；`refs_a.md` 保存另一部分核查记录。

输出：`papers/` 下的两份 DOCX、两份可读 Markdown 和 `papers/figures/` 下三张图的 PNG/PDF。只重新排版与绘图，不运行实验。构建会覆盖这些生成文件；如要保留当前作者手动调整过的 Word 版式，请在独立副本中运行。

`export_word.ps1` 是可选的 Windows Word PDF 导出工具，需要本机安装 Microsoft Word。它只读打开文件，选择该 Word 实例的本地 PDF 打印机，并保留系统默认打印机设置。示例：

```powershell
powershell.exe -NoProfile -STA -File paper_tools/export_word.ps1 -InputDocx "$PWD/papers/Redis_Cache_Aside_Cosmetics_Final_IEEE_EN.docx" -OutputPdf "$PWD/papers/preview-en.pdf"
```

历史修订范围及用户提供的 peer review 处理映射见 `revision_scope.md`。数据和表的解释边界集中于仓库根目录的独立防护说明。
