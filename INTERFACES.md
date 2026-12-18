# 三模块接口 v1

以下描述开发分支 2cc9b34 的合成原型。所有时间为同一会话内的毫秒数。每会话分别创建状态与运行时实例。

```json
{"id":"e2","session":"demo","source":"clv","type":"stamina.low","observed_ms":200,"received_ms":205,"expires_ms":700,"revision":2,"confidence":1.0,"evidence":["demo/roi/200"],"features":[0.2]}
```

- [CLV](https://github.com/San-Lins/RCI/blob/2cc9b3432421175ca41516d8a90e7568ee7fb36d/rci/clv/state.py) 的 `VisualState.observe(event)` 返回观测副本或 None。以 id 去重，按 observed_ms 和 revision 排序。stream.gap 之后等待 stream.anchor。features 是可选数值列表，缺失信号应标为未知。
- [RCI](https://github.com/San-Lins/RCI/blob/2cc9b3432421175ca41516d8a90e7568ee7fb36d/rci/runtime.py) 的 `Runtime.ingest(event, now_ms)` 返回动作列表。stamina.low 可触发 speak，stamina.recovered 或断流可触发 stop。无事件时调用方须驱动 tick(now_ms)。accept_result(basis_id, now_ms) 检查迟到结果的依据及期限。动作目前只用于模拟。
- [预测器](https://github.com/San-Lins/RCI/blob/2cc9b3432421175ca41516d8a90e7568ee7fb36d/rci/clv/jepa/predictor.py) 的 `Predictor.predict(features)` 返回元组。先保存预测，等下一次真实观测到达并计分后再调用 update(features, target)。单次实验固定维度。推理放在感知路径之外。预测不得写回观测、代替锚点或直接触发播报。
- [联调回放](https://github.com/San-Lins/RCI/blob/2cc9b3432421175ca41516d8a90e7568ee7fb36d/rci/replay.py) 在开发分支根目录运行 `python -m rci.replay -v`。修改字段时同步更新有效样例、失败样例与兼容说明。

## 待协商的离线格式

建议每行 JSON 包含 session、observed_ms、received_ms、features 和缺口标记，另附特征定义、单位、维度、归一化规则与样本摘要。由 CLV-01 提案、JEPA-01 验证，确认后记入[决策](DECISIONS.md)。
