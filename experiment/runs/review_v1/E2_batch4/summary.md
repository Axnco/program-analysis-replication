# E2 结果摘要

- 留出版本数为 960。原版和干预版各运行两轮，共 3,840 次分析，所有结果稳定。
- 固定 B4 目标为 a=2、b=4 的 48 个版本。原版均报告 Q−，干预后 48 个均消除 Q−，Q+ 全部保留。
- 全部 192 个 B4 版本均触发规则。其余 144 个非目标 B4 版本中，96 个原有 Q− 告警全部消失，48 个原本无 Q− 告警且保持无告警。
- 全部 960 个版本没有新增 Q− 告警，干预后 Q+ 漏报数为 0。课程回归集 46 个案例、k=0–2 共 138 次分析，失败和漏报均为 0。
- 恢复条件为原版 Q− 告警、干预后 Q− 消失、Q+ 保留且两轮结果稳定。程序摘要和逐项记录见 manifest.json、records.csv、aggregate.csv、effects.csv 及 raw.jsonl。

## 复现命令

```sh
conda run -n fdulang-paper python extensions/review_v1/E2/build_e2.py
conda run -n fdulang-paper python extensions/review_v1/E2/test_e2.py
conda run -n fdulang-paper python extensions/review_v1/E2/test_guard_parity.py
conda run -n fdulang-paper python extensions/review_v1/E2/run_e2.py
conda run -n fdulang-paper python extensions/review_v1/E2/course_check.py
```
