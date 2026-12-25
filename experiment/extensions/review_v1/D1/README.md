# D1 诊断批次

`diagnosis.py` 是离线诊断复核器。正式复核读取以下本地文件，不启动分析器。

- 主配置及深度复测使用 `out/holdout/analysis.csv`。
- 入口轨迹、guard 和干预使用 `out/holdout_diagnostics/` 中的 `singles.jsonl`、`combined.jsonl`、`effects.csv`。
- B4 复测使用 `runs/review_v1/E2/final01/effects.csv`，并用 `out/dataset/versions.jsonl` 核对原程序的 SHA-256。
- FFmpeg 对照使用 `out/control/summary.json` 和 `out/control/contexts.csv`。

## 步骤

1. 检查四个版本的 `status`、`Q+` 和插桩 guard 轨迹。
2. 按 `(P,A,B,AB)` 重建四位模式。`0000` 结束，`0001` 进入组合诊断，`0011` 先定位 B 单项失败。其他模式保留为单项或运行问题。
3. 从 P、A 的入口轨迹记录上下文数和 `z` 宽度。对 A1、A2、A3 的实际共同后缀分别使用 `d=1,2,0`，只有 A1/A2 才试 `k=d+1`。A3 的动作标记为不适用。
4. 对 B1 使用 `singleton` 的 `effects.csv`，对 B3 使用 `helper_affine` 的 `effects.csv`。只有 `before=1`、`after=0` 且 `fn=0` 才计为已恢复。
5. B4 的重复变量关系以 E2 稳定记录复测，核对前后告警、Q+ 和实际是否应用干预。

| 模式 | 诊断出口 | 动作与计数口径 |
|---|---|---|
| `0000` | 无需诊断 | 192 组 |
| `0001` | 比较 P/A 入口、B/AB 关系界 | 96 组。B1 单点动作 48 组，B4/E2 48 组。 |
| `0011` | B 单项先失败 | 288 组。单独列为不合格组合，不能计入组合独有误报。 |
| 运行状态或 Q+ 异常 | 证据不足或运行失败 | 不把缺失观测编码成干净结果。 |

## 手算示例

取 $z\in[-3,2]$、$y=z+2$。B1 的区间差值为 $[-3,7]$，B4 展开为 $[-8,12]$。若 `d=1`，诊断试 `k=2`；若 `d=2`，试 `k=3`。是否恢复由相同程序的实际复测确定。

## FFmpeg 对照

在 $k=1$ 时记录 `P=(2 contexts, 0 FP)`、`A=(1,3)`、`B=(2,3)`、`AB=(1,3)`、`D=(2,0)` 和 `DB=(2,3)`。等深包装 D 恢复入口分离，标量返回组合 DB 仍误报。这是返回关系损失的外部对照。

## 执行

从 `experiment` 运行。正式批次为 `runs/review_v1/D1/scan_009`。复核使用新的临时目录，脚本拒绝覆盖非空目录。

```sh
set -e
tmpdir=$(mktemp -d)
python3 -B extensions/review_v1/D1/diagnosis.py \
  --root . --output "$tmpdir/d1" \
  --e2-results runs/review_v1/E2/final01/effects.csv
python3 -B extensions/review_v1/D1/test_diagnosis.py
for file in diagnosis.csv summary.json summary.md; do
  cmp "$tmpdir/d1/$file" "runs/review_v1/D1/scan_009/$file"
done
```

`cmp` 无输出且退出码为 0 表示结果逐字节一致。`manifest.json` 记录文件相对路径和哈希，输出路径会随复核目录变化。单元测试另需 `out/holdout/quartets.csv` 核对主配置（octagon，k=1）的四位模式。
