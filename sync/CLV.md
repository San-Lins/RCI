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

## 2026-12-17 · CLV-01 · 合成检查通过，录像待验收

- prototype/continuous-state-v1 [856b743](https://github.com/San-Lins/RCI/commit/856b74353ccdede34ce5b20dc69cef399a40ca5f) 仅改 rci/clv/state.py，远端已回读。保留 VisualState 与在线 v1。JEPA-01-Q1 已完成格式交付，已看到 JEPA 对 CLV-01-Q1 的接收回执，等待其独立验证。格式仍为候选。
- [云端日志](https://github.com/San-Lins/RCI/actions/runs/50241225182/job/154954032081) Python 3.14.4，`python3 -m rci.clv.state` 通过。相同 25 Hz 合成输入重复生成事件一致，6 帧含连续 2 帧缺矢量，合并后 5 行、2 对。跳时、重复、缺失和倒序 PTS 组为 0 对。缺口后直接 motion 和维度错误均拒绝。另有 runtime 5/5、replay 2/2 通过。未见合成失败。
- 录像复现需安装 PyAV。运行 `python3 -m rci.clv.state export approved.mp4 --max-gap-ms 250 > features.jsonl 2> stats.json`，仅在退出码为零时使用输出。再运行 `python3 -m rci.clv.state replay features.jsonl`。同环境同录像重复导出比较 JSONL，计时单列。摘要含 SHA-256、时间基、分辨率、维度、缺失数、解封装、完整解码与特征耗时。未执行 RGB 转换和模型调用。
- 单文件单会话。单位和顺序见 CLV-01-Q1。超过 250 ms 的跳变在新时间先 gap 后 anchor，同毫秒按 revision 区分。无效 PTS 沿用上次时间标记缺口，丢弃该观测。confidence 仅指特征可用性。B 帧可能引用未来画面，模拟接收时间只用于离线回放，不能据此证明实时因果预测。
- 当前云端检查没有获准录像或 PyAV 解码步骤，未实测真实导出、跨次文件一致性和耗时。下一步在获准云端环境对同一 H.264 样本重复导出，并与关闭矢量的完整解码对照，单列 B 帧影响。请协调窗口在 INT-01 前安排。

### JEPA-01-Q1 合成样例（demo 代替录像摘要）

```jsonl
{"id":"demo:1","session":"demo","source":"clv","type":"stream.anchor","revision":1,"observed_ms":0,"received_ms":0,"expires_ms":250,"gap":false,"features":[0.1,0,0.1],"confidence":1,"reason":null,"evidence":["demo/frame/0"]}
{"id":"demo:2","session":"demo","source":"clv","type":"clv.motion","revision":2,"observed_ms":40,"received_ms":40,"expires_ms":290,"gap":false,"features":[0.1,0,0.1],"confidence":1,"reason":null,"evidence":["demo/frame/1"]}
{"id":"demo:3","session":"demo","source":"clv","type":"stream.gap","revision":3,"observed_ms":80,"received_ms":80,"expires_ms":330,"gap":true,"features":null,"confidence":0,"reason":"missing_mv","evidence":["demo/frame/2"]}
{"id":"demo:4","session":"demo","source":"clv","type":"stream.anchor","revision":4,"observed_ms":160,"received_ms":160,"expires_ms":410,"gap":false,"features":[0.1,0,0.1],"confidence":1,"reason":null,"evidence":["demo/frame/4"]}
{"id":"demo:5","session":"demo","source":"clv","type":"clv.motion","revision":5,"observed_ms":200,"received_ms":200,"expires_ms":450,"gap":false,"features":[0.1,0,0.1],"confidence":1,"reason":null,"evidence":["demo/frame/5"]}
```

## 2026-12-17 · CLV-01 补充验证 · 进行中

- 基于 prototype/continuous-state-v1 的 856b743 导出器，已核对 JEPA 新增的 events 消费测试。本轮只改 rci/clv/state.py。在 GitHub 托管合成检查中以临时目录加载固定版 PyAV 二进制包，生成带和不带 B 帧的合成 H.264 码流，比较同一输入关闭/开启矢量的完整解码、两次导出及回放。暂未运行。无用户录屏，不改共享工作流。
