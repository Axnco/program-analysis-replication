# 语义保持变换与过程间数值分析精度

[Agent 协作交接](../AGENT_HANDOFF.md) · [审查回应与后续实验计划](../审查回应与后续实验计划.md)

**P0 修订版**　[论文 PDF](output/pdf/FDULang-IEEE-P0.pdf) · [LaTeX 源码](output/FDULang-IEEE-P0-LaTeX.zip) · [追加实验包](output/FDULang-P0-evidence.zip) · [三项结果与复核步骤](P0复核说明.md)

**原始归档**　[IEEE 双栏论文 PDF](output/pdf/FDULang-IEEE.pdf) · [会议稿 LaTeX 源码包](output/FDULang-IEEE-LaTeX.zip) · [原长稿 PDF](output/pdf/main.pdf) · [长稿源码包](output/paper-latex.zip) · [离线核验包](output/evidence.zip) · [核验说明](REPLAY.md) · [实验协议](../实验方案/实验方案.md) · [文献调研](../方案A调研/调研报告.md)

**主要发现**　固定八边形域和调用串长度 1，留出集共有 576 个四元组。原版及单项都通过的 288 个中，96 个仅在组合后误报，四个家族各 24/72。全部来自点值布局上的共享包装与 B1 或 B4。对 B1 识别单点变量可消除其中的 48 个误报。另取 FFmpeg、stb_image、libwebp 的数值函数移植到 FDULang，观察到单项精度损失，但没有观察到组合独有误报。15 条外部性质中只有 6 条字节边界满足合格前提。

**排序结论**　每个种子检查两个候选时，历史频率和机制规则达到平均 1 个命中的上限。模型源码组 0.819，状态组 0.792。服务失败计零，另在 102 对均成功的请求上比较，状态组以 97 次略高于源码组的 95 次，仍低于规则的 100 次。详见[排序实验](排序实验.md)。

## 数据与结果入口

| 数据 | 规模与处理 | 产物 |
|---|---|---|
| 公开验证集 | SV-Benchmarks 两个循环任务，256 组三方具体对照，20 次静态分析 | [算术推导与结果](external/svcomp/README.md) |
| 开源项目 | FFmpeg、stb_image、libwebp 各 1 个函数，12 个版本，逐版本穷举全部三字节输入，240 次静态分析 | [来源](out/kernels/sources.json) · [返回值核验](out/kernels/grid.csv) · [四位模式](out/kernels/quartets.csv) |
| FFmpeg 追加对照 | 同一案例再加两个等深版本。六版本共 30 对插桩与原版分析 | [上下文及误报数](out/control/contexts.csv) |
| 课程回归 | 46 个程序，66 处检查，23 个可达位置均复现见证。两域 k=0、1、2 的 276 次运行与参考告警一致 | [回归汇总](out/regression/summary.json) |
| 自生成数据 | 96 个种子各 20 个版本，1,920 份不同源码，1,152 个共享部分版本的四元组 | [核验摘要](out/dataset/validation.json) · [清单](out/dataset/versions.jsonl) |
| F1–F4 开发集 | 960 个版本、两个分析域、五个上下文深度、两轮共 19,200 次，无失败、轮间差异或正例漏报 | [主配置](out/dev/summary.json) · [全配置](out/dev/rq2_configs.csv) · [配对分析](out/dev/paired_configs.csv) |
| 开发集机制分析 | 插桩核对 1,920 次，局部干预 768 次，课程正例补充复核 276 次 | [汇总](out/diagnostics/summary.json) · [逐项恢复](out/diagnostics/recovery.csv) |
| 开发集排序 | 48 个种子，324 个候选。四种基线的 Hits@2 宏平均约为 0.221、0.201、0.500、0.500 | [评分结果](out/scores_dev/macro.csv) · [方法和解释](排序实验.md) |
| 留出集预筛与盲排 | 384 个单项版本共 1,152 次原版及插桩分析。288 个候选，三轮配对排列，另有 48,000 个随机排列 | [核验记录](out/preflight.json) · [排序摘要](out/rank_holdout/manifest.json) |
| 留出集主实验 | 两轮 19,200 次。预筛的 384 个原版或单项与正式运行完全一致 | [主配置](out/holdout/summary.json) · [配对结果](out/holdout/paired_configs.csv) · [家族结果](out/holdout/rq2_families.csv) |
| 留出集机制与预测 | 1,920 次插桩，768 次局部干预，276 次课程复核。另核对 144 个合格 B1、B4 的区间边界 | [干预](out/holdout_diagnostics/summary.json) · [探索性推导](width_check.py) · [预测对照](out/audit/holdout_width_result.csv) |
| 模型扩展 | 16 份开发请求和 288 份正式请求。正式请求有 245 份合法排序和 43 份失败 | [计量口径](out/model/accounting.json) · [研究锁](out/lock.json) · [排序评分](out/scores_holdout/macro.csv) · [独立复算](out/audit/metrics.json) |

## 如何解读开发集结果

对同一条不可达检查，依次记录原始程序 P、只施加调用变换 A、只施加赋值变换 B 和组合 AB 的误报。1 表示产生误报。主配置为过程间八边形域、调用串长度 k=1。在 576 个开发四元组中，276 个为 0000，48 个为 0001，252 个为 0011。原版和两个单项都无误报的有 324 个，条件比例为 48/324，即 14.81%。按全部 576 组计算为 8.33%。不同变换共享原程序，不能把四元组视作独立程序。

**为什么 k=2 时 0001 反而更多？** 全部 AB 误报由 300 减至 246。原有 48 个 0001 中 24 个恢复，另外 60 个由 0011 转成 0001，因为 B 先恢复了。合格分母同时从 324 增至 414。只看两配置共同合格的 324 组，命中数从 48 降至 24。比较应同时给出完整分布和共同分母。

**机制对照。** k=1 下 48 个 0001 中，24 个涉及命名常量 B1，24 个涉及表达式展开 B4。对前者识别单点变量后 24 个全部恢复，仅增加 k 到 2 时恢复 12 个。B4 未接受该局部干预。B3 在 k=1 没有产生 0001，保留仿射返回关系消除的 B3 误报不能记为对 0001 的恢复。两类干预均在独立副本上执行，未改动课程源码。[示例 P](out/dataset/programs/F1_points_z_plus_c_2/A0B0.fdulang) · [A](out/dataset/programs/F1_points_z_plus_c_2/A1B0.fdulang) · [B](out/dataset/programs/F1_points_z_plus_c_2/A0B1.fdulang) · [AB](out/dataset/programs/F1_points_z_plus_c_2/A1B1.fdulang)

## Conda 环境与模型配置

本机已创建 `fdulang-paper` 环境，支持数据处理、静态分析驱动、排名复核和 API 配置检查。首次在新机器上安装时，在本目录执行 `conda env create -f environment.yml`。课程程序仍需系统 C/C++ 编译器。

```sh
conda activate fdulang-paper
python -B -m unittest discover
python -B preflight.py
```

模型服务配置放在与 [model_config.py](model_config.py) 同目录的 `.env`。填写 `MODEL_NAME`、`BASE_URL`、`API_KEY` 后，可运行 `python -B model_config.py` 检查本地配置。留空时检查会提示缺失项并返回非零状态，不影响非模型实验。检查器不验证服务连通性，不发送请求。请勿提交密钥或将配置文件打包分享。现有 `offline_model.py` 继续使用本地权重，另需 PyTorch 和 Transformers，此环境未安装这两项。

## 实现与复现

在当前目录运行。实验依赖 Python 3.9+、C11、C++17，源码依赖相邻的课程 code 与实验方案目录。CC 和 CXX 可指定编译器。reproduce.py 默认只运行外部样本。已归档的模型响应可离线复核，重新向模型发送请求则需要联网。输出路径必须尚不存在。本次原始产物在 out，公开循环任务的原始记录在 external/svcomp/results.json。

```sh
python3 -B -m unittest discover -v
python3 -B reproduce.py new-external --jobs 4
python3 -B reproduce.py new-full --scope all --jobs 4
```

- [构建](build.py)保存编译器、编译参数、平台和源码哈希。[生成器](generator.py)交换变换顺序检查结果。[语义验证](dataset.py)对每一份源码映射逻辑检查位置，结合[独立解释器](oracle.py)与课程解释器检查 9 个域内值及 4 个域外值，共 24,960 次。域外的一般性来自完整入口保护，四个域外测试只用作复核。
- [静态实验](analysis_runs.py)验证源码、分组及二进制摘要，开发分析只接受 F1–F4。[干预构建](interventions.py)和[机制实验](diagnostics.py)记录收敛后的状态与告警对照。[外部实验](external/README.md)使用独立的数据清单和原生 C 对照程序。
- [开发请求构建](llm_inputs.py)只读已核验的单项源码和单项轨迹。给模型的输入限于 prompt.txt 及一条匿名请求，manifest.json 是评分侧映射。正式模型使用服务标识 gpt-6-luna，底层权重快照不可得。已保存的响应允许独立离线重算，无须再次调用模型。重建预筛和基线的步骤见[排序复现流程](排序实验.md)。

## 论文与核验

[当前会议稿主文件](paper/ieee-review/main.tex)采用 BACTracer 参考稿同款的 IEEEtran conference A4 双栏版式。见[编译说明与引用来源](paper/ieee-review/README.md)、[署名区](paper/ieee-review/author.tex)和[BibTeX 文献库](paper/ieee-review/references.bib)。[原长稿主文件](paper/full/main.tex)可用 Tectonic 或 XeLaTeX 加 BibTeX 编译。文末包含外部样本来源与工具使用说明。未填写个人署名。[表格生成](paper/tables.py)和[图形生成](paper/figures.py)直接读取归档结果。可按以下顺序复核原始记录。

```sh
python -B freeze.py verify
python -B results_audit.py
python -B width_check.py holdout --stage compare
```

[开发集排序单页](output/pdf/ranking.pdf)与[外部基准小节](output/pdf/benchmark.pdf)保留早期阶段的独立稿件，最终结果见会议稿。外部实验为追加研究，独立包装对照是在观察到 FFmpeg 结果后加入的。
