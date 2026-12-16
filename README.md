# RCI · Real-time Continuous Intelligence

**实时连续智能研究 · V0.2 · 2026-12-15**

> Never Stop Perceiving — 即使正在说话，也要继续观察。

RCI 研究如何让 AI 持续感知、持续思考、主动反馈并随时修正判断。首个实验是游戏实时伴随助手。玩家无需先提问。比如助手正在提醒玩家休息时，若观察到体力已经恢复，就应停止过时的建议，必要时简短更正。

## 文档导航

| 文档 | 主要内容 |
| --- | --- |
| [研究方案](RESEARCH.md) | 六个模块、研究假设、对照实验和性能目标 |
| [CLV 与运行时架构](ARCHITECTURE.md) | 从 H.264 码流构建增量视觉状态，接入异步认知与可中断语音 |
| [研发路线](ROADMAP.md) | 离线验证、实时伴随、长时运行和原生事件感知 |
| [协作约定](AGENTS.md) | 开发边界、验证要求与版本管理 |

## 版本沿革

- **CLV V0.1 · 2026-12-14**　提出压缩域视觉理解与原生事件感知两条研究路线。
- **RCI V0.2 · 2026-12-15**　将 CLV 纳入持续认知系统，加入音频感知、共享世界状态、异步推理、长期记忆和主动响应。

## 实验笔记本

研究方案版本为 V0.2。下列编号表示实验顺序，路线图中的阶段仍按验收条件判断。各笔记本可在 Colab 中单独打开，从上到下运行。建议先用默认合成样本。

- [P0 合成状态跟踪](RCI_P0_Synthetic_State_Tracking.ipynb)
- [P0 H.264 视频回放](RCI_CLV_P0_Video.ipynb)
- [P1 运动事件](RCI_CLV_P1_Motion_Events.ipynb)
- [P1B 单目标记忆](RCI_CLV_P1B_Object_Memory.ipynb)
- [P1C 自动检测与记忆](RCI_CLV_P1C_Auto_Memory.ipynb)
- [P1D 多目标空间记忆](RCI_CLV_P1D_Scene_Memory.ipynb)
- [P1E 世界状态](RCI_P1E_World_State.ipynb)
- [P1F 异步认知](RCI_P1F_Async_Cognition.ipynb)
- [P1G 可中断普通话语音](RCI_P1G_Interruptible_Speech.ipynb)
- [P1H 游戏录像验证](RCI_P1H_Gameplay.ipynb)，第 9 步使用 Minecraft 样本。未触发播放中撤销时标为未覆盖。
- [P1I 游戏场景状态对照](RCI_P1I_Minecraft.ipynb)，需提供指定的 Minecraft_Beta_Gameplay.mp4。使用同片 8 个原型对 另外 20 个时间点做回放检查，样本来自同一段录像，不能推断跨视频表现。
- [P1J-A 固定与按需采样](RCI_P1J_A.ipynb) · [同片结果与跨片方案](P1J.md)。原确认策略在等调用量下打平。

P1G 的默认样本用于检查合成语音期间是否仍有视频帧到达，以及提示失效时能否中断和更正。音轨时间和视频时间分别记录。该实验尚不能证明真实游戏中的端到端延迟达标。

P0 合成状态跟踪仅需 NumPy，会在当前目录生成 `rci_p0_synthetic_v1.npy`。请在空目录运行。对照两组位置 RMSE，注意观测缩放改变时，学习校准可能比直接累加误差更大。
