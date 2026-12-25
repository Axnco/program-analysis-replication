# 外部基准实验

[两页论文小节](../output/pdf/benchmark.pdf) · [LaTeX 正文](paper/section.tex) · [参考文献](paper/benchmarks.bib) · [矢量图](paper/contexts.pdf) · [总实验记录](../README.md)

**结论**　FFmpeg 中值函数的移植版在八边形域、k=1 时，原版可证明三条关系性质。两处调用共用包装后新增三处误报，改为独立包装或提高 k 均可恢复。提取返回标量的辅助函数也会损失关系，k 增至 4 仍未恢复。三个项目中均未观察到单项保持、仅组合丢失的 0001。该负结果应与生成数据的正结果并列讨论。

## 1　选样与可追溯性

研究对象是同一求解器对等价程序写法的敏感性。按可直接运行上游代码、有整数输入域、运算可无溢出地映射到 FDULang 三项约束做目的性取样。为进行全域核验，对项目代码进一步限定为可逐通道计算的三输入函数。没有随机抽样，未运行完整编解码器或优化汇编实现。

| 角色 | 上游固定版本 | 本地原始文件 | 复核对象 |
|---|---|---|---|
| 公开验证任务 | [SV-Benchmarks 2e1723f](https://github.com/sosy-lab/sv-benchmarks/tree/2e1723fde6aa65a250dcb677efa45edaa4b6b631/c/loop-invariants) | [原始 C 和任务描述](svcomp/upstream/c/loop-invariants) | linear-inequality-inv-a 与 b |
| 开源项目 | [FFmpeg b08d796](https://github.com/FFmpeg/FFmpeg/blob/b08d7969c550a804a59511c7b83f2dd8cc0499b8/libavcodec/mathops.h#L97-L111) | [mathops.h](upstream/mathops.h) | 三值中位数 mid_pred |
| 开源项目 | [stb 2186693](https://github.com/nothings/stb/blob/21866938dc8288aec83f31bb02e655a0d3847cd7/stb_image.h#L4738-L4749) | [stb_image.h](upstream/stb_image.h) | PNG 预测 stbi__paeth |
| 开源项目 | [libwebp a4d7a71](https://github.com/webmproject/libwebp/blob/a4d7a715337ded4451fec90ff8ce79728e04126c/src/dsp/lossless.c#L42-L53) | [lossless.c](upstream/lossless.c) | AddSubtractComponentFull 与 Clip255 |

上游代码及贡献者声明保留在原文件。许可见 [SV-Benchmarks](svcomp/upstream/LICENSES/Apache-2.0.txt)、[FFmpeg](upstream/COPYING.LGPLv2.1)、[stb 文件末尾](upstream/stb_image.h)和 [libwebp](upstream/COPYING)。[校验清单](../out/kernels/sources.json)给出每个文件的 SHA-256 和精确行号。论文里需归属原函数及验证任务。本文添加的工作包括映射、输入驱动、变换、性质检查、差分测试及对照实验。

## 2　两层证据

**公开验证任务。** 两例的整数类型不同，真值相反。对原 C、FDULang 和数学真值做了 256 组三方核验。a 每个配置误报两处，b 在每个配置准确命中 A1。参见 [算术论证及实验过程](svcomp/README.md) 和 [逐输入记录](svcomp/results.json)。两例不构成语义等价变换对，不进入四元组统计。

**项目函数。** [kernels.py](kernels.py) 从完整文件中按固定行号抽取原始 C 函数体。仅补充标准整数头、展开内联标注、去掉编译器属性并增加调用分派。C11 编译这些函数，C++17 链接课程原版前端、CFG 和解释器。[check_grid.cpp](check_grid.cpp) 在每个程序上逐一枚举 a、b、c 各自的 0 至 255，共 16,777,216 组。C 输出作为第四个输入，仅在带 .test.fdulang 后缀的具体执行版里读入。每次要求差分断言不触发，所有不可达检查均通过，并按 C 结果是否为 0 验证唯一可达监测点与正常结束。脚本核对移除差分代码后与静态分析版逐字节一致。三个项目各注入一次输出加一的错误，[反向测试](../test_external.py) 均在首个输入检出。

映射时 FFmpeg 以 r 储存被修改的 b，保留原 b 用于检查。stb 的三元运算按条件赋值展开，3c 替换为 c+c+c，阈值落在 [−510,765]。libwebp 的 x=a+b−c 在 [−255,510]，转成 uint32_t 后若 x 为负数，取反右移 24 位得到 0，若 x 在 [256,510] 则得到 255。其余值直接返回。FDULang 以两次比较实现相同限幅。

四版本分别为 [P](../out/kernels/ffmpeg_P.fdulang)、[A](../out/kernels/ffmpeg_A.fdulang)、[B](../out/kernels/ffmpeg_B.fdulang)、[AB](../out/kernels/ffmpeg_AB.fdulang)。入口依据 a≤b 产生两个静态调用点，不丢弃任何合法输入。A 让二者经过同一转发函数，B 将计算提取到纯函数并返回 r。上游程序不含实验用的分流、调用结构和断言。A 对应合成组的共享包装，B 提取的函数体超出了合成 B3 的纯仿射形式，不能直接合并计数。

## 3　真值与分析结果

五个负检查分别对应 r 的上下字节界，a≤c≤b 时 r 的上下端点界，以及 a=b=c 时 r=a。中值与 Paeth 都从三个输入中返回一个值，因而三输入有序时必在两端之内。WebP 在有序条件下有 a≤a+b−c≤b，且两端都是合法字节，限幅不改变结果。三者对相同输入均返回该值。额外的零值监测点在 (0,0,0) 可达。

下表按 P、A、B、AB 排列。1 表示对不可达位置报告可能到达。三项关系在同一项目和配置下位串相同，合并显示。零值监测点始终被报告，不在表内。

| 项目与性质 | 区间 k=0–4 | 八边形 k=0 | 八边形 k=1 | 八边形 k=2–4 |
|---|---|---|---|---|
| 三个项目，字节上下界 | 0000 | 0000 | 0000 | 0000 |
| FFmpeg，两端界与等值 | 1111 | 1111 | 0111 | 0011 |
| stb、libwebp，两端界与等值 | 1111 | 1111 | 1111 | 1111 |

[逐版本差分记录](../out/kernels/grid.csv) · [10 个配置的全部位串](../out/kernels/quartets.csv) · [240 次分析日志](../out/kernels/analysis.jsonl) · [构建与统计摘要](../out/kernels/summary.json)

两轮重复用于查稳定性。主配置中 15 个负检查只有 6 个具备观察 0001 的前提，且仅限字节界，命中 0/6。关系性质的合格分母为 0，条件比例未定义。程序数为 3，不能把输入数、重复轮次和检查数量当作独立项目数量。

**追加的机制对照。** 看到 FFmpeg 结果后，为分离调用深度和调用点共享，增加 [D](../out/control/ffmpeg_D.fdulang) 与 [DB](../out/control/ffmpeg_DB.fdulang)。D 为不同分支使用等深度、函数体相同的两个包装。追加 33,554,432 次 C 对照，无差异。原四版本和两个附加版本各测五个深度，共 30 对原版与插桩结果，告警完全一致。[上下文数与误报](../out/control/contexts.csv)和[原始轨迹](../out/control/traces.jsonl)支持调用点合并的解释。B 单项及 DB 在 k=1 时已有两个入口上下文，仍出现三处误报。标量返回只保留范围的实现可见[求解器返回投影](../../code/src/interprocedural.cpp)。此处没有为该非仿射函数实现关系返回干预，不能据此确定唯一原因。

## 4　复现

在父目录「实验」下执行以下命令。只依赖 Python 3.9+、C11/C++17 编译器和相邻课程源码，无需联网。输出写入新的目录。原始任务和移植版均在本地。

```sh
python3 -B reproduce.py rerun-external --jobs 4
python3 -B -m unittest test_external -v
```

已在独立目录从源码重编译并重跑。两次实验的五份核心输出逐字节一致，详见[复现校验记录](../out/external_replication.json)。

新目录中 svcomp.json 对应本次的 svcomp/results.json。kernels 和 control 目录分别对应四版本与等深度对照。单元测试的错误注入使用当前 out/kernels/grid。论文入口为 [benchmark.tex](paper/benchmark.tex)，合入主文时一并引入 section.tex、contexts.pdf 与 benchmarks.bib。现成矢量图可直接使用。[figure.py](paper/figure.py) 在 macOS 上通过 ReportLab 和系统字体从 out/control/contexts.csv 重绘该图。

```sh
tectonic -o output/pdf external/paper/benchmark.tex
```
