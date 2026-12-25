# E2 复现说明

所有命令从 `experiment` 目录运行，使用本机 `fdulang-paper` Conda 环境。正式批次路径由 `--out` 明确指定，运行脚本要求输出目录为空。

完整复现时选择一个新目录，并在回归与测量命令中使用该目录。示例批次为 `repro_20261222`。

```sh
conda run -n fdulang-paper python extensions/review_v1/E2/build_e2.py
conda run -n fdulang-paper python extensions/review_v1/E2/test_e2.py
conda run -n fdulang-paper python extensions/review_v1/E2/test_guard_parity.py
conda run -n fdulang-paper python extensions/review_v1/E2/run_e2.py --out runs/review_v1/E2/repro_20261222
conda run -n fdulang-paper python extensions/review_v1/E2/course_check.py --out runs/review_v1/E2/repro_20261222/course_regression
```

`test_e2.py` 覆盖精确匹配、错误右操作数、赋值覆盖、无关分支前驱、潜在 int32 溢出、变量重命名，以及原版与干预版均需成功的底状态减法反例。底状态用例还检查干预侧不因差值关系提取而崩溃。`test_guard_parity.py` 比较原版与干预版的四种 guard 关系输出。

`course_check.py` 调用课程完整回归，比较 46 个用例、interval/octagon 两域及 k=0..2 六种配置，共 276 次分析，并记录课程参考逐项结果、见证与摘要。`run_e2.py` 从归档 quartet 标签定义目标，并保存两轮双方原始 CLI 输出、逐轮 CSV 和聚合 effects CSV。

已审核的正式结果位于 `runs/review_v1/E2/final01/`。旧目录 `runs/review_v1/E2_batch4/` 已作废，不能用于结果引用。

`finalize_e2.py` 已停用并会立即退出，不会写入文件。基线与干预两边的 1,920 次运行均保留 Q+（漏报 0）。
