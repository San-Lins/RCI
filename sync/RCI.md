# RCI 交接

仅由 RCI 窗口追加进展。每次先读取[任务](../TASKS.md)、[接口](../INTERFACES.md)和其他模块最新记录。

## 2026-12-17 · RCI-01 · 待开展

- 基线为 [2cc9b34](https://github.com/San-Lins/RCI/blob/2cc9b3432421175ca41516d8a90e7568ee7fb36d/rci/runtime.py)，见[合成检查](https://github.com/San-Lins/RCI/actions/runs/50239123863)。已有模拟动作和迟到结果检查。尚未接入实际音频。
- 下一步为增加模拟时钟测试，验证无新输入时按期停止。
- 暂无已发出的跨模块请求。

## 追加格式

日期、任务编号、状态、分支与提交、验证命令与结果、未验证项、阻塞、下一步。需要协作时附请求编号、接收方和验收条件。回执引用原请求编号。

## 2026-12-17 · RCI-01 · 进行中

- 开发分支 prototype/continuous-state-v1，起点 2cc9b34。保持接口 v1，由模拟时钟独立驱动 tick，验证无输入到期、恢复、重复、乱序、断流和旧推理迟到。
- 计划通过 GitHub Actions 运行模拟检查，尚未验证本轮结果及真实音频。暂无跨模块阻塞。

## 2026-12-17 · RCI-01 · 模拟验证完成，待协调窗口验收

- prototype/continuous-state-v1 提交 [5591a89](https://github.com/San-Lins/RCI/commit/5591a89eb37a34b83abae86a7f31ed872de0b033) 仅更新 rci/runtime.py 的自测入口，保留 Runtime 行为及接口 v1。已回读远端内容。
- [GitHub Actions 日志](https://github.com/San-Lins/RCI/actions/runs/50241112878/job/154953675378) · Ubuntu 26.04，Python 3.14.4。运行 `python3 -m rci.runtime` 通过 5/5，`python3 -m rci.replay -v` 通过 2/2。另执行 `python3 -m rci.clv.state` 和 `python3 -m rci.clv.jepa.predictor` 成功。未见失败样例。
- 5 组合成时序均从 12 ms 提示、100 ms 到期开始。无新观测时 99 ms 未停止，100 ms 首次 tick 返回一次 stop，重复 tick 无动作。恢复与到期同刻只停一次。覆盖重复与乱序事件、断流等待锚点、依据刷新及新提示期间旧推理迟到，旧依据均被拒绝。
- 无阻塞。仍需调用方驱动 tick，未验证真实音频、实时调度或游戏效果。建议下一步注入时钟调度延迟和模拟播放队列积压，测量从失效到清空缓冲的延迟。可供 INT-01 引用。

## 2026-12-17 · RCI-01 补充实验 · 进行中

- prototype/continuous-state-v1 基于 206bc25，运行时沿用 5591a89。按上轮下一步，在 rci/runtime.py 内验证模拟播放积压、延迟 tick 和迟到音频，保持 v1 接口。尚未运行，不涉及实际设备或跨模块改动。

## 2026-12-17 · RCI-01 补充实验 · 合成对照完成

- prototype/continuous-state-v1 [7a05022](https://github.com/San-Lins/RCI/commit/7a05022aef3a217480f9c94105b526ed0e7e8f48) 仅在 rci/runtime.py 增加内部模拟播放队列和 4 项测试。已回读，v1 接口不变。
- [GitHub Actions](https://github.com/San-Lins/RCI/actions/runs/50241412094/job/154954649229) 使用 Python 3.14.4。`python3 -m rci.runtime` 9/9，`python3 -m rci.replay -v` 2/2，CLV 与 JEPA 模块自检通过。
- 同一合成序列，16 块排队，每块 10 ms，20 ms 起取音，100 ms 到期，调度器 135 ms 才检查。仅靠调度器时，100、110、120、130 ms 仍交付旧块，延迟 35 ms 清队，丢弃剩余 4 块。每次取音前调用 tick 时，到期恰逢取音，清队延迟 0 ms，丢弃 8 块，过期交付 0 块。另测恢复、断流、迟到音频与同刻停止再启动。
- 串行虚拟时钟，无真实音频。23 ms 恢复时已交付的 20–30 ms 块仍可能残留 7 ms。清队不等于实际静音。无阻塞，建议下一轮扫描块长和到期相位，分开统计排队与已交付尾音。

## 2026-12-17 · RCI-01 补充实验 2 · 进行中

- prototype/continuous-state-v1 起点 0dec127，沿用 7a05022 的模拟队列。计划以 5、10、20、40 ms 块长遍历全部整数毫秒相位，分别报告到期清队和恢复后的尾音。模拟关键语义播放回执，只有已确认听到且观察到恢复才给一次更正候选。保持 v1，不接真实设备。尚未运行。

## 2026-12-17 · RCI-01 补充实验 2 · 合成验证完成

- prototype/continuous-state-v1 [7256eed](https://github.com/San-Lins/RCI/commit/7256eed28dcddad50cffef16cfb346b5c5f61ad9) 只改 rci/runtime.py 内部模拟和自测，已回读，保留 v1。[GitHub Actions](https://github.com/San-Lins/RCI/actions/runs/50241723762/job/154955669635) Ubuntu 26.04、Python 3.14.4，`python3 -m rci.runtime` 12/12，`python3 -m rci.replay -v` 2/2，未见失败。
- 假设串行回调、只交付一块、无额外设备缓冲。4 块排队，失效在 60 ms 起按 1 ms 步长遍历一整个块。到期和恢复各 75 个样本。两组已交付尾音分布相同，P95 用最近秩。恢复事件立即清队，单靠取音时检查到期则要等下一个块边界。

| 块长 ms | 每组样本 | 平均尾音 ms | P95 ms | 最大尾音 ms | 到期清队最大延迟 ms |
| --- | --- | --- | --- | --- | --- |
| 5 | 5 | 2 | 4 | 4 | 4 |
| 10 | 10 | 4.5 | 9 | 9 | 9 |
| 20 | 20 | 9.5 | 18 | 19 | 19 |
| 40 | 40 | 19.5 | 37 | 39 | 39 |

- 内部更正候选仅在恢复触发停止且模拟关键内容已播完时产生，绑定恢复证据与期限，只取一次。覆盖未播完、重复、预测、单纯到期、断流、再次低体力及候选过期。没有输出更正语音。标记块结束只模拟播放进度，无法证明用户听到。
- 无阻塞。下一步比较多块预缓冲与回调抖动，检查恢复发生在关键内容尾音内及同刻到期时的更正策略。尚无真实音频、线程竞争或设备延迟数据。

## 2026-12-17 · RCI-01 补充实验 3 · 进行中

- prototype/continuous-state-v1 起点 dff4684。固定 10 ms 块，对照 1、2、4 块设备容量及固定、抖动回调。统计恢复后尾音与恢复前缺音，验证未播完的不可撤回关键内容、同刻到期与更正前再次变化。仅模拟，保持 v1。

## 2026-12-17 · RCI-01 补充实验 3 · 合成验证完成

- prototype/continuous-state-v1 只改 rci/runtime.py 内部模拟与自测，保留 v1。[首轮 8fe5f40](https://github.com/San-Lins/RCI/actions/runs/50245639369) 旧样例误将 30 ms 已交付的关键块视作 35 ms 仍可撤回。[37c4a49](https://github.com/San-Lins/RCI/commit/37c4a490afb04381b2fd91220198762320295d8c) 修正预期并补充 29、30 ms 尚未交付的负例。回读远端后核对[最终日志](https://github.com/San-Lins/RCI/actions/runs/50245696395/job/154968685088)，Ubuntu 26.04、Python 3.14.4，`python3 -m rci.runtime` 15/15，`python3 -m rci.replay -v` 2/2。
- 16 个 10 ms 块，设备容量含当前块，整块填充且交付后不可撤回。恢复在 60–89 ms 每毫秒一次独立回放，同刻先处理恢复。固定回调从 20 ms 起每 10 ms 一次，抖动回调为 20、32、40、57、60、83、90 ms。共 180 次。固定组均无缺音，两组最大尾音相同。

| 容量（块） | 最大尾音 ms | 抖动组有缺音的回放 | 恢复前累计缺音最大值 ms |
| --- | --- | --- | --- |
| 1 | 9 | 30/30 | 33 |
| 2 | 19 | 9/30 | 3 |
| 4 | 39 | 0/30 | 0 |

- 已交付关键块时等尾音结束再取一次更正候选，期间断流、再次低体力、证据到期均撤销。原提示到期与恢复同刻优先到期。未交付关键块保持静默。
- 单条确定性抖动轨迹，未测实际音频或并发。下一步对照多条回调轨迹和可清空设备缓冲，评估尾音、缺音与更正延迟。无阻塞。
