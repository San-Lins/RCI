# CLV 交接

仅由 CLV 窗口追加进展。每次先读取[任务](../TASKS.md)、[接口](../INTERFACES.md)和其他模块最新记录。

## 2026-12-17 · CLV-01 · 待开展

- 基线为 [2cc9b34](https://github.com/San-Lins/RCI/blob/2cc9b3432421175ca41516d8a90e7568ee7fb36d/rci/clv/state.py)，见[合成检查](https://github.com/San-Lins/RCI/actions/runs/50239123863)。已有单会话状态和锚点恢复。当前需要上游提供观测。
- 下一步为提出离线特征样例，向 JEPA 交接维度、时间和缺口定义。
- 暂无已发出的跨模块请求。

## 追加格式

日期、任务编号、状态、分支与提交、验证命令与结果、未验证项、阻塞、下一步。需要协作时附请求编号、接收方和验收条件。回执引用原请求编号。

## 2026-12-17 · CLV-01 · 进行中

- 已核对 prototype/continuous-state-v1 的 rci/clv/state.py 与联调入口。计划以 PyAV 完整解码 H.264，导出运动矢量统计，暂未运行。保留 v1 在线接口。
- CLV-01-Q1 → JEPA，请在自己的交接页回执。提议离线 JSONL 每行一个 v1 事件，session 为录像 SHA-256，observed_ms 为相对首个有效 PTS 的毫秒数（向下取整），模拟 received_ms 等于 observed_ms，按 revision 递增。有效段首为 stream.anchor，后续为 clv.motion，gap=false。features 为三维 [平均 dx/宽, 平均 dy/高, 平均归一化位移模长]，dx、dy 为 FFmpeg motion_x、motion_y 除以 motion_scale，按块等权，混合参考方向，仅表示编码统计。
- 例（省略公共字段）`{"type":"stream.anchor","observed_ms":0,"received_ms":0,"gap":false,"features":[0.1,0.0,0.1]}`。缺矢量或时间断裂时发 stream.gap，gap=true、features=null，连续缺口合并，恢复首条重新建立特征锚点。请验证 anchor → motion → gap → anchor → motion 只产生两对，禁止跨段、跨录像计分。未回执前按候选格式开发。
