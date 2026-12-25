# 四个开源函数上的关系检查

2026-12-23 · [实验协议](../../../../extensions/review_v1/R1/protocol.md) · [上游源码与许可](../../../../extensions/review_v1/R1/SOURCES.md) · [逐项筛选](screening.csv) · [十种配置](quartets.csv)

主配置为过程间八边形域、调用串长度 k=1。四个开源函数各有两条全域关系和一条分段关系。两组使用相同的 12 条性质。所有数值计算、断言和输入域在组内保持一致。B 都把数值计算提取成返回标量的纯函数。

| 变换组 | 原版可证 | 两项单独变换也可证 | 仅组合误报 | 合格项中的比例 |
|---|---:|---:|---:|---:|
| 共享转发 wrapper | 12/12 | 0/12 | 0 | 无定义 |
| 合并重复检查过程 dedup | 12/12 | 3/12 | 3 | 3/3 |

第一组中 8 条为 `0011`，4 条为 `0111`。第二组有 9 条 `0011` 和 3 条 `0001`。这里按 P、A、B、AB 排列告警，只有前三位是 000 的性质才进入分母。3 个命中分布在 2 个函数上，按全部 12 条计为 3/12。两个组共享程序，不能相加。上游函数的来源是真实的，入口、调用点、包装和断言由实验引入，结果不能估计上游项目的误报率。

## 固定目标后比较调用深度

| 函数与性质 | 仅保留分段范围时能排除误报的理由 | 合并各段后允许的错误配对 (x, r) |
|---|---|---|
| curl p3，小写字母满足 r < x | x 为 97–122 时，r 为 65–90 | (97, 127) |
| stb p1，r − x ≤ 255 | 下饱和段返回 0，中段的值在 0–255，上饱和段返回 255 | (−255, 255) |
| stb p2，x − r ≤ 255 | 上饱和段输入最大为 510，中段跨度 255，下饱和段返回 0 | (510, 0) |

对每个函数检查全域输入与实际输出集合的笛卡尔积，12 条关系都能构造错配反例。限制在同一分段内，恰有以上 3 条在所有允许配对上成立。其余 9 条仍需要更强的相关信息。见[范围对照及反例](../control_002/range_control.csv)。这项检查与是否纳入分母相互独立。 当前脚本按返回值极值选择反例。[初次范围对照](../control_001/range_control.csv) 仍保留，45 行中的 5 行更换了见证，性质真值与分段判定均未改变。

两种抽象域中的同一批 3 条性质在合并重复过程组 k=1 时为 `0001`，在 k=2 时转为 `0000`。共享转发组相应变化出现在 k=2 到 3。以 curl 为例，合并过程使提取的计算函数只剩一个直接调用点。k=1 不能再区分三个区间所对应的外层调用点，k=2 可区分。使用共享转发层还需多保留一个调用点。上述 3 条只需分段范围即可证明，不能据此声称复现了合成数据中每一种赋值关系丢失机制。

## 检查过程与计算函数的追踪

事后追踪只用于诊断，不增加样本数。固定八边形域，对 24 个 AB 程序各取 k=1、2、3，获得 [72 条检查过程轨迹](../trace_003/traces.jsonl) 和 [142 条断言分支记录](../trace_003/guards.csv)。分支记录按上下文计，分段性质只在前件可达时记录。某个上下文中违反性质的分支非空（`true_bottom=False`）就足以报告 Q−。72 次均与这个判据吻合。

再针对原来的 3 项性质，在两组中各取 B(k=d)、AB(k=d)、AB(k=d+1)。合并组 d=1，转发组 d=2。[18 条计算函数轨迹](../kernel_002/raw_trace.jsonl) 包含 [42 个入口上下文](../kernel_002/contexts.csv)。所用诊断器仅替换收敛后输出的函数名过滤条件，见[原始代码](../kernel_002/solver_trace.original.cpp)和[诊断代码](../kernel_002/solver_trace.kernel.cpp)。两组共 90 次诊断得到的分析器 JSON 均与各自两轮未插桩记录完全相同，包括检查位置、配置、告警与求解统计。Q+ 始终保留。

| 目标 | 发生误报的输入段 | AB 中的 r 区间，d → d+1 | 断言检查量的上界，d → d+1 |
|---|---|---|---|
| curl p3 | [97, 122] | [0, 127] → [65, 90] | r−x 从 30 降至 −7 |
| stb p1 | [−255, −1] | [0, 255] → [0, 0] | r−x 从 510 降至 255 |
| stb p2 | [256, 510] | [0, 255] → [255, 255] | x−r 从 510 降至 255 |

在每组的三个配置中，计算函数 `kernel` 的入口上下文数依次为 3、1、3。两个 AB 配置的检查过程 `probe` 均保留 3 个入口上下文。以合并组 curl p3 为例，B 的计算调用点为 [4]、[5]、[6]。AB 在 k=1 只剩 [4]，在 k=2 恢复为 [1,4]、[2,4]、[3,4]。检查点的 r−x 从 [−122,30] 收紧到 [−57,−7]，足以证明 r<x，仍未得到精确值 −32。读取检查点时使用 `vars.r`，`probe` 自身的返回值恒为 0。

作为对照，stb p3 在中段的 x 和 r 都是 [0,255]。k=3 时依然允许错配 (0,255)，无法证明 r=x。在八边形域 k=3、4 下，两组其余 9 项均为 0011。

## 如何追溯

- [登记表](registration.json) 固定函数、分段、性质、见证、配置和实现摘要。[上游信息](sources.json) 与 [程序清单](manifest.json) 给出源码链接及文件摘要。Lua 使用两个等价的 ASCII 宏适配，libuv 在上游代码中的调用依据为 Unix 测试。
- 4 个受限域合计 9,107 个函数与输入的配对。每对按 3 条性质、2 组和 4 个版本具体核验，共 218,568 次。结果与原生 C 及数学定义一致。96 个程序位置有 72 份不同源码，见 [具体核验](concrete.jsonl)。`zero_hits` 记录执行到 Q+ 的次数，每个版本一次，判定依据是指定的输入见证。
- 合并组的 A、AB 与共享转发组的 P、B 分别同源。先保存[合并组单项](pre_dedup.csv)及[清单](dedup_seal.json)，再运行共享转发组单项。完成两组[原版与单项](raw_static.jsonl)的 1,440 次分析后保存[筛选表](pre_screening.csv)和[清单](pre_ab_seal.json)，最后保留全部 480 次[组合分析](raw_ab.jsonl)。两轮告警均稳定，Q+ 均被报告。哈希和时间仅用于复核本地顺序及文件一致性。

## 复现

从 `experiment` 启动。需本地课程代码、现有分析器与 C/C++ 编译器。使用全新的批次名。以下命令只依赖本地快照，无需调用语言模型。

```sh
set -e
src=extensions/review_v1/R1
(cd "$src" && shasum -a 256 -c upstream.sha256)
conda run -n fdulang-paper python -B -m unittest discover -s "$src" -p 'test_*.py'
batch="recheck_$(date +%Y%m%d_%H%M%S)"
conda run -n fdulang-paper python -B "$src/run_r1.py" --phase screen --batch "$batch"
conda run -n fdulang-paper python -B "$src/run_r1.py" --phase combine --batch "$batch"
root=runs/review_v1/R1
for name in pre_ab.csv screening.csv quartets.csv manifest.json; do
  cmp "$root/relations_001/$name" "$root/$batch/$name"
done
conda run -n fdulang-paper python -B "$src/range_control.py" --out "$root/$batch/range_control.csv"
cmp "$root/control_002/range_control.csv" "$root/$batch/range_control.csv"

# 两种诊断均以 relations_001 为参照，只把新输出写入独立目录。
conda run -n fdulang-paper python -B "$src/trace_ab.py" --out "$root/${batch}_probe"
conda run -n fdulang-paper python -B "$src/trace_kernel.py" --out "$root/${batch}_kernel"
cmp "$root/trace_003/guards.csv" "$root/${batch}_probe/guards.csv"
cmp "$root/trace_003/traces.jsonl" "$root/${batch}_probe/traces.jsonl"
cmp "$root/kernel_002/contexts.csv" "$root/${batch}_kernel/contexts.csv"
cmp "$root/kernel_002/raw_trace.jsonl" "$root/${batch}_kernel/raw_trace.jsonl"
```
