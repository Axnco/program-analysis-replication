# 离线核验说明

此包用于从已存的分析器输出和匿名排名独立重算论文主要结果。使用 Python 3.9 以上版本，只依赖标准库。无需密钥、网络或课程二进制。解压后在包含 results_audit.py 的目录运行

    python3 -B results_audit.py --save replay
    python3 -B width_check.py dev --stage compare
    python3 -B width_check.py holdout --stage compare

第一条命令输出 JSON 和逐轮配对表，可分别与 out/audit/metrics.json 及 rounds.csv 对照。后两条从单项日志重建 B1、B4 的局部预测，并将逐案例比较重新写入 out/audit 下对应的 width_result.csv 文件。文件清单可在重新生成前用 shasum -a 256 -c SHA256SUMS 核对。摘要用于发现文件变动，不证明独立时间戳。

## 数据对应关系

- out/dataset 保存 1,920 份生成程序、断言位置与验证汇总。out/dev 和 out/holdout 的 raw.jsonl 是两轮静态分析输出。复核脚本按实际偏移匹配断言，检查正例，再把每四个版本重组为同一目标的四位模式。每个种子的单项会在多个四元组中重复出现。
- out/diagnostics 和 out/holdout_diagnostics 保存固定点轨迹与干预。width_check.py 只使用合格 B1 和 B4。该推导是探索性核对。开发期定义的 V 已经使用同一个区间近似，不能当成第二个独立预测器。
- out/blind_pool 的 manifest.json 含评分映射，requests 内为实际匿名输入。out/model 保留每份请求的响应文本、错误和用量，没有密钥、服务地址或推理内容。开发记录沿用原始总量超限标志。主分析用可见输出复核，第二口径使用含推理的输出总量。
- out/scores_holdout 的 macro.csv、families.csv 和 leave_one_out.csv 分别对应总体、家族和移除一个家族的排序比较。out/audit/rounds.csv 中每一行是同种子同顺序下的两次请求。code_ok 和 state_ok 区分服务失败与合法排序未命中。
- out/kernels 与 out/control 提供外部函数的穷举摘要、告警模式和上下文记录。外部验证的上游来源及版本见 sources.json 和论文引用。

此包是离线结果核验包，不含课程项目源码、编译器、模型服务配置、课程程序或第三方原始 C 工程。重新执行静态分析和外部差分实验需要原项目及对应依赖。paper/tables.py 可重建数据表，图形脚本另需 ReportLab 和 macOS 字体。论文源码包已含所有表格和矢量图，编译时不需要运行这些脚本。
