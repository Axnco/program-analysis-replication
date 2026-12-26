# 程序分析实验复现仓库

**How Do Composed Semantics-Preserving Transformations Introduce False Positives in Static Analysis?**  
Yang Li · 程序分析课程

两个变换各自保留安全性证明，组合起来为什么会触发误报？本实验在 FDULang 上对照原程序 P、两个单项变换 A 和 B，以及组合 AB。四位模式按 P、A、B、AB 排列，1 表示误报。主配置采用八边形域，调用串长度为 1。留出集的 576 组中，288 组的前三位均为 0，其中 96 组出现 `0001`，即仅组合后误报，条件比例为 33.33%。

## 助教快速复现

下面的流程从 GitHub 全新克隆开始，适合直接核对归档结果。默认流程需要 Python 3.9 及以上版本、Bash 和支持 C++17 的编译器。实验复核只使用仓库内的归档数据，不需要 Conda、API 密钥或网络访问。

```bash
git clone https://github.com/Axnco/program-analysis-replication.git
cd program-analysis-replication
./run_reproduce.sh
```

命令退出码为 `0` 且终端出现下面的最后一行时，复现检查通过：

```text
PASS: metrics, paired rankings and width checks match the archived reference files.
```

如果机器没有 C++17 编译器，可以跳过语法检查，直接运行 Python 归档复核：

```bash
./run_reproduce.sh --replay
```

脚本没有执行权限时，将第一条运行命令改为 `bash run_reproduce.sh`。若提示缺少 Python，请安装 Python 3.9 或更高版本后重新执行。脚本只在临时目录写入重算文件，不会修改仓库中的归档结果。

## 一键离线复核

在仓库根目录打开终端，执行以下命令。需要 Bash、Python 3.9 及以上版本和支持 C++17 的编译器。复核只用 Python 标准库，无需安装 Conda、联网或配置模型密钥。

```bash
./run_reproduce.sh
```

脚本先检查 FDULang 入口源码的 C++17 语法，再读取归档程序、具体执行记录、分析器日志和模型响应，重算主要指标、逐轮排序及区间宽度预测。中间文件写入临时目录，原始结果保持不变。没有编译器时可直接用 `bash run_reproduce.sh --replay`。可用环境变量 `PYTHON` 和 `CXX` 指定可执行文件。

成功时退出码为 0，终端应包含以下结果。若脚本提示文件缺失或归档不一致，请检查下载是否完整，保留原始日志以便定位问题。

```text
Semantic executions: 24,960
dev: 19,200 analyzer runs, 0001 / eligible = 48/324, 144 width checks
holdout: 19,200 analyzer runs, 0001 / eligible = 96/288, 144 width checks
Archived ranking requests: 288
PASS: metrics, paired rankings and width checks match the archived reference files.
```

如需保留重算的 JSON 和逐轮 CSV，可另行执行 `python3 -B experiment/results_audit.py --save replay`，将 `replay/metrics.json` 和 `replay/rounds.csv` 与 [归档基准](experiment/out/audit/) 对照。请使用新的保存目录。

## 系统、测试集和结果索引

| 材料 | 位置与核对要点 |
|---|---|
| FDULang 系统 | [实现](code/src/)、[头文件](code/include/)、[课程回归集](code/tests/labs/) 共 46 个程序，276 次分析 |
| 实验配置与生成器 | [设计](experiment/config/design.json)、[96 个种子](experiment/config/seed_plan.csv)、[变换生成器](experiment/generator.py)、[独立解释器](experiment/oracle.py) |
| 合成测试集 | [程序](experiment/out/dataset/programs/) 共 1,920 份，每份检查 9 个域内和 4 个域外输入，见[具体执行汇总](experiment/out/dataset/validation.json) |
| 主实验 | [开发集](experiment/out/dev/)与[留出集](experiment/out/holdout/)的 `raw.jsonl` 保存逐次输出，[复核汇总](experiment/out/audit/metrics.json) 给出各模式计数 |
| 机制与扩展 | [留出集干预](experiment/out/holdout_diagnostics/)、[阈值扫描](experiment/runs/review_v1/E1/scan_001/by_delta.csv)、[状态迁移](experiment/runs/review_v1/W1/migration_001/edges.csv) |
| 外部基准 | [两项 SV-Benchmarks 任务](experiment/external/svcomp/)、[三个图像处理函数](experiment/out/kernels/quartets.csv)、[FFmpeg 对照](experiment/out/control/contexts.csv)、[四个开源函数的关系检查](experiment/runs/review_v1/R1/relations_001/summary.md) |
| 探索性模型排序 | [匿名输入](experiment/out/blind_pool/)、[响应与用量](experiment/out/model/)、[各方法宏平均](experiment/out/scores_holdout/macro.csv)、[逐轮对照](experiment/out/audit/rounds.csv) |

外部实验对照原生 C 输出与 FDULang 移植程序，静态分析运行在移植程序上。合并重复检查过程的实验中，12 条性质有 3 条满足纳入条件，3 条均出现 `0001`。这一比例只适用于该组，不能与合成数据或另一个共享转发组直接合并。

## 从源码重新运行

一键复核使用已有记录。若要实际编译分析器并重新执行测试，请准备支持 C11 和 C++17 的编译器，默认使用 `cc` 和 `c++`，可通过 `CC` 和 `CXX` 指定。本实验运行于 macOS arm64，使用 Apple Clang 17。以下命令任选其一，从仓库根目录运行。每次指定尚不存在的输出目录，资源有限时可改用 `--jobs 1`。

```bash
# 重建合成数据、课程回归、开发集分析、干预和开发排序输入
python3 -B experiment/reproduce.py rerun-dev --scope development --jobs 4

# 重跑两项公开验证任务、三个图像函数及 FFmpeg 对照
python3 -B experiment/reproduce.py rerun-external --scope external --jobs 4

# 依次执行上述两个范围
python3 -B experiment/reproduce.py rerun-all --scope all --jobs 4
```

`rerun-all/` 下的 `build/` 保存本机构建产物，`dataset/validation.json`、`regression/summary.json`、`dev/summary.json` 和 `diagnostics/summary.json` 汇总开发实验，`svcomp.json`、`kernels/` 和 `control/` 保存外部结果。三个图像函数的 12 个版本共需进行 201,326,592 次输入对照，耗时明显长于离线复核。跨机器比较时请优先核对告警、四位模式和语义检查结果，耗时与二进制哈希可能改变。

`--scope all` 仅覆盖上面两个范围。留出集分析和模型盲排有独立的封存流程，默认通过归档复核。阈值扫描、状态迁移及后续四函数关系实验另见[扩展脚本](experiment/extensions/review_v1/)和[实验记录](experiment/runs/review_v1/)，一键脚本不会重新执行这些扩展。

## 模型与配置边界

正式排序共有 288 次请求，245 次返回有效排序，43 次失败。主分析将失败计零，每个种子检查两个候选。按家族等权平均的 Hits@2 为历史频率 1.000、机制规则 1.000、源码组 0.819、状态组 0.792。该指标表示平均命中个数。模型服务只提供别名，重新采样无法保证复现原始响应。

本仓库不附带 API 密钥。仅当计划自行开展新的在线实验时，才需要按 [Conda 环境文件](experiment/environment.yml) 安装扩展依赖，并将根目录的 [空白模板](.env.example) 复制为 `experiment/.env`，在本机填写 `MODEL_NAME`、`BASE_URL` 和 `API_KEY`。运行 `python3 -B experiment/model_config.py` 仅检查配置。实际发送请求需联网，可能产生费用。请勿提交或分享 `.env`。

## 来源与许可

课程分析器和测试集保留课程来源。各上游文件沿用原有版权声明与许可，使用或再分发前请分别核对。

- SV-Benchmarks 的两项任务见[任务目录](experiment/external/svcomp/upstream/c/loop-invariants/)和 [Apache-2.0 许可](experiment/external/svcomp/upstream/LICENSE.Apache-2.0.txt)。
- FFmpeg、stb_image、libwebp 的固定版本、文件摘要及许可见[来源清单](experiment/out/kernels/sources.json)和[上游快照](experiment/external/upstream/)。
- curl、Lua、libuv 和 stb_image 的关系实验另附[函数、版本、适用输入域和许可登记](experiment/extensions/review_v1/R1/SOURCES.md)。
