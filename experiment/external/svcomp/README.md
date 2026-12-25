# SV-Benchmarks 公开循环算例验证

**结论**　两份原始 C 程序与各自的 FDULang 映射在 256 对具体执行中全部一致。对两份映射做 20 次静态分析，安全程序的两个检查每次都被误报，存在真实反例的程序每次均只报告实际可达的第一个检查。两个程序都没有会影响求解的函数调用，增大 k 无法恢复循环中丢失的精度。

## 1　来源与取样

固定 [sosy-lab/sv-benchmarks 的提交 2e1723fde6aa65a250dcb677efa45edaa4b6b631](https://github.com/sosy-lab/sv-benchmarks/tree/2e1723fde6aa65a250dcb677efa45edaa4b6b631/c/loop-invariants)。选用同一对手写数值基准，原因是其累加器类型不同、性质预期相反，且数值范围允许精确映射。来源和原贡献者见[上游 README](upstream/c/loop-invariants/README)。二者属于公开验证基准，不代表工业项目抽样。

| 原始 C 及任务描述 | 性质 unreach-call | 对应文件 |
|---|---|---|
| [linear-inequality-inv-a.c](upstream/c/loop-invariants/linear-inequality-inv-a.c) · [YAML](upstream/c/loop-invariants/linear-inequality-inv-a.yml) | true，错误调用不可达 | [a.fdulang](a.fdulang) |
| [linear-inequality-inv-b.c](upstream/c/loop-invariants/linear-inequality-inv-b.c) · [YAML](upstream/c/loop-invariants/linear-inequality-inv-b.yml) | false，错误调用可达 | [b.fdulang](b.fdulang) |

上游 [unreach-call.prp](upstream/c/properties/unreach-call.prp) 检验是否存在对 reach_error 的调用。YAML 中的标签描述整个任务。下文两个分支各自的真值另外通过算术推导，未把任务标签直接分配给每个分支。未评测其他性质。

[上游许可文件](upstream/c/loop-invariants/LICENSE.txt)和[仓库许可入口](upstream/LICENSE.Apache-2.0.txt)保留上游符号链接的原始文本，最终指向 [Apache License 2.0 全文](upstream/LICENSES/Apache-2.0.txt)。两个 FDULang 改编文件的头部标有来源及修改说明。原始文件的校验清单为 [SHA256SUMS](SHA256SUMS)。完整下载 URL 可由 `https://raw.githubusercontent.com/sosy-lab/sv-benchmarks/2e1723fde6aa65a250dcb677efa45edaa4b6b631/` 加上清单路径去掉 `upstream/` 得到。

## 2　映射与真值

将每次非确定的无符号字节读取依次映射成一个输入，限制到 0 至 255。输入首个整数为 n，之后依次为 n 个字节 v。n=0 立即正常结束。超范围整数不对应 C 输入，本次不计入。两个 reach_error 分支依次映射为 A1（s < v）与 A2（s > 65025）。

- a 使用 32 位 unsigned int 累加器。每轮结束 s 为非负前缀和，最多 255×255=65025，因此加法既不会回绕也不会在 FDULang 中溢出。最后总和至少等于最后一个加数。两个错误点均不可达。
- b 的累加器为 unsigned char。每次加法先提升为整数，新值至多为 510，赋回字节等价于和不小于 256 时减 256 一次。这一步在映射中显式保留，逐轮归纳得 s 与 C 的模 256 结果一致。A2 不可达。输入 `2 255 1` 的最终 s=0、v=1，触发 A1。
- [replay.c](replay.c) 在不修改上游 .c 的情况下，令非确定函数从标准输入依次读取字节，把断言失败记录成 reach_error 并退出。它也检查读取次数。原任务声明 ILP32；本机按宿主 ABI 运行，编译时验证所用 unsigned char、unsigned int 分别为 8、32 位，本例的算术与指针宽度无关。这里比较的是合法字节流上的错误可达性及正常终止，不声称复现 SV-COMP 的官方运行环境或排名。

## 3　实验与结果

每例使用相同的 128 条字节序列。前 64 条含 n=0，取值集合 {0,1,2,127,128,254,255} 上的所有单字节、双字节输入，以及对每个取值重复 255 次。另有 64 条固定种子 20261221 的伪随机序列，长度 3 至 255。按序列生成后，原生 C、FDULang 解释器和独立 Python 数学结果三方比较。样例复核实现，不能代替前述算术论证。

| 案例 | 一致执行对数 | 具体触发错误 | 两域的静态 may_abort | 每个配置的 FP / FN |
|---|---:|---:|---|---|
| a | 128/128 | 0 | A1、A2 | 2 / 0 |
| b | 128/128 | 47 | A1 | 0 / 0 |

原始 `out/build/fdulang` 对两例均运行 inter 模式、interval 与 octagon、k=0 至 4，其他开关默认。两例均只有 main，各配置的 contexts 都为 1，widenings 都为 1。a 需要上界和最后一步累加关系，原分析器未能证明它们。b 的显式模运算给出了更紧的范围。单凭该对照不能确定唯一损失机制。a 和 b 的真实语义不同，不是语义保持的四元组，不能混入主实验的 0001 统计。相同的误报跨配置重复出现，也不应计为独立缺陷。

## 4　离线复现

在本目录运行以下命令，要求 Python 3.9+、C11 编译器和已构建的课程二进制。环境变量 CC 可指定编译器。每次运行重建临时 C 可执行文件并更新 [results.json](results.json)，结果包括原始静态 JSON、输入、具体结果、工具摘要、编译参数和编译警告。Clang 会提示 b 的字节值不可能超过 65025，这正是原 C 的第二个检查。

```sh
python3 -B run.py
```
