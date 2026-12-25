# E2 配对干预结果

- 状态：passed。48 个标签目标按归档中的 octagon、k=1、status=ok、pattern=0001、b=4 选出，A1/A2 各 24 个。
- 两轮原版分析 1,920 次，干预分析 1,920 次。稳定版本 960/960，目标恢复 48/48。
- 互斥分组为目标 48、B4 的 0011 共 72、B4 的 0000 共 24、A0B4 单项 48、其他 768。
- Q− 目标基线均告警，干预后均消除。基线与干预的 Q+ 漏报均为 0。原版结果与归档分析一致。
- `raw_cli.jsonl` 保存每轮双方 CLI 原始 stdout、stderr 与解析 JSON。`records.csv` 按轮逐项，`effects.csv` 每版本一行，`groups.csv` 为分组汇总。

## 课程回归

使用干预构建对 46 个课程用例在 interval/octagon 与 k=0..2 下完成 276 次分析，逐项对照六份课程参考结果。结果为 passed，参考差异 0，执行失败 0，漏报 0。23 个可达 abort 见证均通过。原始逐项结果与摘要位于 `course_regression/`。

## 复现

在 `experiment` 目录中执行。批次必须是新的空目录。下面的命令把完整复现实验写入 `runs/review_v1/E2/repro_20261222`，不会覆盖 `final01`。

```sh
conda run -n fdulang-paper python extensions/review_v1/E2/build_e2.py
conda run -n fdulang-paper python extensions/review_v1/E2/test_e2.py
conda run -n fdulang-paper python extensions/review_v1/E2/test_guard_parity.py
conda run -n fdulang-paper python extensions/review_v1/E2/run_e2.py --out runs/review_v1/E2/repro_20261222
conda run -n fdulang-paper python extensions/review_v1/E2/course_check.py --out runs/review_v1/E2/repro_20261222/course_regression
```
