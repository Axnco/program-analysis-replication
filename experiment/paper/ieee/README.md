# 语义保持变换的组合如何引入静态分析误报？

本文为中文程序分析课程论文，采用 IEEEtran 的 conference 模式和 A4 双栏版式，配套使用 IEEEtran.bst 与 BibTeX。没有填写会议届次、出版编号或版权声明。使用模板不代表稿件已经投稿或发表。

- [IEEE 会议作者工具与模板](https://conferences.ieeeauthorcenter.ieee.org/write-your-paper/authoring-tools-and-templates/)
- [IEEEtran 文档类和会议示例](https://ctan.org/texarchive/macros/latex/contrib/IEEEtran)
- [IEEEtran 参考文献样式](https://ctan.org/pkg/ieeetran)

## 编辑与编译

在 Overleaf 中上传源码 ZIP，将主文件设置为 main.tex，编译器选择 XeLaTeX。个人信息集中在 author.tex，默认匿名。姓名、学号等请按实际信息填写。编辑后需复查末页分栏。文末保留研究材料与工具说明。

本地完整 TeX Live 环境可执行以下命令。

    xelatex main.tex
    bibtex main
    xelatex main.tex
    xelatex main.tex

也可直接执行 tectonic main.tex。模板文档类与样式由 TeX 发行版提供。首次使用 Tectonic 可能需要联网获取依赖。中文使用 Fandol，西文使用 TeX Gyre Termes。图形已作为矢量 PDF 随包提供，编译论文无需重新绘图、运行实验或调用模型。

## 内容与材料

- introduction.tex 包含摘要、关键词、研究问题与相关工作。
- method.tex 和 evaluation.tex 包含分析模型、等价论证、主实验与干预。为让跨栏图与结果同页，图 2 的浮动体定义位于 method.tex。
- external.tex 比较公开验证任务及三个开源函数。ranking.tex 单列受限预算下的模型实验。
- discussion.tex 包含有效性威胁、结论及工具使用说明。
- references.bib 管理 22 项来源。16 篇论文、1 个书章、1 份内部课程材料和 4 项外部基准或代码。除内部材料外，编译版参考文献的题名均可点击。
- example.pdf、pairs.pdf、contexts.pdf 分别是四版本示例、变换组合矩阵和 FFmpeg 对照。

实验材料另见同项目 output/evidence.zip。复算步骤在独立核验包内的 REPLAY.md 中。课程长稿与本稿基于同批数据，主结果采用条件误报率和失败计零的 Hits@2。研究使用中文写作和匿名作者栏，如改投具体会议，应依该会议的语言、匿名、篇幅及工具披露要求另行调整。
