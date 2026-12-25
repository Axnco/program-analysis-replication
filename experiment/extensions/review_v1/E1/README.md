# E1　F8 点值布局阈值扫描

本批次使用原留出集 6 个已揭盲的种子做探索性分析。结果见 [scan_001](../../../runs/review_v1/E1/scan_001/summary.md)。以下命令从 `experiment` 启动。复算使用本地的原实验数据、`out/build/fdulang`、`out/build/trace` 及其构建记录，不需要网络。

```sh
conda activate fdulang-paper
python -B extensions/review_v1/E1/test_e1.py
python -B extensions/review_v1/E1/report.py scan_001 --verify
```

重跑时选用新批次，依次执行下列三步。程序拒绝覆盖已有批次或报告。

```sh
python -B extensions/review_v1/E1/predict.py scan_002
python -B extensions/review_v1/E1/scan.py scan_002 --jobs 4
python -B extensions/review_v1/E1/report.py scan_002
```

- `predict.py` 只从种子表及 `out/blind_pool/singles.jsonl` 读取预测所需信息。筛选 k=1、A1–A3、B0 的 probe.assign_y，保留各上下文 z 区间。取最大区间宽度，不合并不同上下文。首步保存宽度证据、预测表、输入摘要和封存时间。
- `scan.py` 验证预测摘要，使用本目录的 `generator.py` 与 `oracle.py` 两份独立实现分别构造和解析断言，调用原实验的断言绑定、课程执行器和分析接口。四个并发线程各启动独立 CLI 子进程。原版执行两轮，另有一轮只读插桩对照。过程记录在 `start.json`、`versions.jsonl`、`executions.jsonl`、`raw.jsonl`、`trace.jsonl` 和 `finish.json`。
- `report.py` 从原始日志复算具体执行、告警和关系边界。指定 `--verify` 时只读，按字节核验生成表、清单和摘要。时间测量值保留于原始日志，不要求新批次耗时与旧批次一致。

## 查表约定

`analysis.csv` 每行一份程序。按 `(seed,delta,a,b)` 连接 `predictions.csv` 与 `observed.csv`。四位模式应按文本读取以保留前导零。预测 `low,high,alert` 分别对应实测 `guard_low,guard_high,observed`。上下界取所有 probe 断言上下文的最小下界和最大上界，`branch_alert` 表示至少一个上下文的真分支非底。`same_bounds,same_alert` 为逐组符合标志。`q_pos` 表示四份程序均报告 Q+。只有两轮成功且告警稳定、Q+ 齐全、前三位为 000 时 `eligible=1`，不合格项的 `hit` 为空，分母为零时比例留空。仅 δ=2 填写原研究记录的复现标志。

`by_delta.csv` 分别统计 B1、B4 的预测、命中数和实际分母。`exceptions.csv` 保留出现差异的四元组。若有差异，可按键从 `versions.jsonl` 查断言偏移，从 `trace.jsonl` 的 stderr 查调用上下文、关系界和 true_bottom，再核对 `raw.jsonl` 两轮告警。
