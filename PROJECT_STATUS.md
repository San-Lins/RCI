# RCI 研发总览

协调窗口维护本页。三个模块共用 San-Lins/RCI 的 main 分支记录。最新进展优先看各模块交接，汇总时以实际提交和测试为准。GitHub 不会自动唤醒聊天窗口。

[任务与验收](TASKS.md) · [接口](INTERFACES.md) · [决策](DECISIONS.md) · [协作规则](AGENTS.md)

## 2026-12-17 首轮基线

[开发分支](https://github.com/San-Lins/RCI/tree/prototype/continuous-state-v1) 的 [2cc9b34](https://github.com/San-Lins/RCI/commit/2cc9b3432421175ca41516d8a90e7568ee7fb36d) 通过了[云端检查](https://github.com/San-Lins/RCI/actions/runs/50239123863)，包含两项合成联调测试。代码仍在开发分支。尚未验证实时游戏、实际语音中断或端到端节省算力。

| 交接入口 | 当前能力 | 下一项验证 |
| --- | --- | --- |
| [RCI](sync/RCI.md) | 模拟提示、停止及过期检查 | 没有新观测时能否主动停止 |
| [CLV](sync/CLV.md) | 接收观测、拒绝旧事件、断流后等待锚点 | 从获准录像生成可重放特征 |
| [JEPA](sync/JEPA.md) | 固定特征增量预测基线 | 与沿用上次观测比较，记录突变退化 |

## 新窗口首次使用

将下面一句中的模块名换成 RCI、CLV 或 JEPA，发到对应窗口。

> 你负责 CLV。先通过 GitHub 读取 San-Lins/RCI 的 main 分支 AGENTS.md 和 PROJECT_STATUS.md，按分工继续并写回交接。不要使用我当前的电脑。
