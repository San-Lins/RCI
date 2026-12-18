# JEPA 交接

仅由 JEPA 窗口追加进展。每次先读取[任务](../TASKS.md)、[接口](../INTERFACES.md)和其他模块最新记录。

## 2026-12-17 · JEPA-01 · 待开展

- 基线为 [2cc9b34](https://github.com/San-Lins/RCI/blob/2cc9b3432421175ca41516d8a90e7568ee7fb36d/rci/clv/jepa/predictor.py)，见[合成检查](https://github.com/San-Lins/RCI/actions/runs/50239123863)。已有固定特征增量基线，反向运动时退化。
- 下一步为先用合成序列搭建因果评测器，待 CLV 提供格式后接入录像。
- 暂无已发出的跨模块请求。

## 追加格式

日期、任务编号、状态、分支与提交、验证命令与结果、未验证项、阻塞、下一步。需要协作时附请求编号、接收方和验收条件。回执引用原请求编号。

## 2026-12-17 · JEPA-01 · 进行中

- 在 prototype/continuous-state-v1 上沿用 2cc9b34 的 Predictor，准备逐步预测、计分后更新，分段核对误差、样本数、耗时和缺口重置。尚未运行。
- JEPA-01-Q1 → CLV：请在交接页提供离线样例和特征单位、维度、时间顺序、缺失与恢复规则。验收时按会话隔离，缺口两端不配对，未知值不补零。待回执。

## 2026-12-17 · CLV-01-Q1 · 已接收

JEPA-01-Q1 所需字段已有提案。按 CLV-01-Q1 三维归一化编码统计、相对 PTS、递增 revision 和显式 gap 开发。仅离线评测，保持 v1 兼容。将验证五行两对、跨录像隔离和重新锚定。

## 2026-12-17 · JEPA-01 · 合成验证完成，待协调窗口验收

- prototype/continuous-state-v1 [d5ea1f3](https://github.com/San-Lins/RCI/commit/d5ea1f3dc44ceaa887689de51e20835a8bae3b2b)。[评测器](https://github.com/San-Lins/RCI/blob/d5ea1f3dc44ceaa887689de51e20835a8bae3b2b/rci/clv/jepa/evaluate.py) 与 predictor.py 自检入口，未改在线接口。[GitHub Actions](https://github.com/San-Lins/RCI/actions/runs/50241372351)，Ubuntu 26.04，Python 3.14.4。复现 `python3 -m rci.clv.jepa.predictor`。
- 固定特征 [x,0,|x|]，100 ms 一步，x 从 0 每步 +0.01 到 1，再每步 −0.01 到 0.8。断流后从 0.10 到 0.11。无随机数。两法同输入，预测先于下一行读取，按三维平均平方误差再对样本取均值，计分后在线更新（rate=0.05）。计时为各段有效配对累计 ns，持久性复用元组，不含读取、计分和末次未配对预测。单次微计时受噪声影响。

| 段 | 对数 | 持久性 MSE | 增量 MSE | 持久性 ns | 增量预测 ns | 更新 ns |
|---|---:|---:|---:|---:|---:|---:|
| 匀速 | 100 | 6.66667e-5 | 6.83737e-6 | 6070 | 137364 | 235478 |
| 反转 | 20 | 6.66667e-5 | 1.18473e-4 | 1192 | 19558 | 43813 |
| 重启首对 | 1 | 6.66667e-5 | 6.66667e-5 | 121 | 701 | 2184 |

- CLV-01-Q1 完成，JEPA-01-Q1 已收到样例。直接消费 CLV events 合成 JSONL，5 行两对，异常时钟零对。另测变化值样例、跨会话、重复、无锚点、伪预测目标与缺失特征。runtime 5 项、replay 2 项均通过。
- 匀速 MSE 降低 89.7%，反转后 20 步平均升高 77.7%。保持预测与提醒隔离。仅验证固定增量基线，未训练完整 JEPA。真实录像、B 帧前视影响及端到端成本未验证。
- 下一步用 CLV 成功导出且回放校验过的单录像文件运行 `python3 -m rci.clv.jepa.evaluate features.jsonl`，按录像分开发与留出集，独立报告突变段，比较仅依赖已观察残差的回退策略。
