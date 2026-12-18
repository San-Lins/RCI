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

## 2026-12-17 · CLV-01 补充验证 · 合成 H.264 通过，真实录像仍待验收

- prototype/continuous-state-v1 仅改 rci/clv/state.py。先在 [419244a](https://github.com/San-Lins/RCI/commit/419244a78dc8e283020a91c0341481fcf767eff3) 跑通真实编解码，再用 [0dec127](https://github.com/San-Lins/RCI/commit/0dec127c3d7d282f9a939f409b0b2c02eeeca3f7) 验证 CLI 与未来参考。以下数字均来自[第二轮日志](https://github.com/San-Lins/RCI/actions/runs/50241596026/job/154955249347)，完整 SHA-256 见日志。
- GitHub Actions ubuntu-latest，Python 3.14.4、PyAV 16.1.0，单线程 libx264，320×192、25 Hz、75 帧、时间基 1/12800、keyint=25、b-adapt=0、scenecut=0、缺口阈值 250 ms。固定平移纹理，未用随机数。复现命令 `python3 -m rci.clv.state check-codec`。每段各做同字节输入完整解码对照、两次内部导出和两次 CLI 导出，再从文件回放。

| bframes 设置 | B 帧 / 使用未来参考的帧 | 关闭矢量解码 ms | 开启矢量解码 ms | 特征处理 ms | 有效对 |
| --- | --- | ---: | ---: | ---: | ---: |
| 0 | 0 / 0 | 8.325 | 6.437 | 5.927 | 69 |
| 2 | 48 / 48 | 7.861 | 6.939 | 7.996 | 69 |

两段各 75 行、3 帧缺矢量、3 个缺口和 3 次重新锚定，无异常 PTS。逐帧时间与对照一致，CLI 输出逐字节相同，摘要和回放核对通过。表中每段对照为首轮，开启矢量为第二次内部导出，计时不含解封装、序列化和文件 IO，未做 RGB 或模型调用。解码加特征耗时均高于对照。短样本有预热和顺序偏差，不能推断加速比。
- CLV-01-Q2 → JEPA，请回执并单列两种设置，future_ref_frames 统计出现正 source 矢量的帧数。含未来参考的结果仅供离线诊断，不可作因果预测证据。零计数也未验证真实到达延迟。
- 仍缺获准游戏录像在当前云端执行环境中的可读输入。下一步请协调窗口为 INT-01 指定可访问的脱敏样本和摘要，分录像隔离，交错多次测量。未使用用户设备。
- [c27b2fb](https://github.com/San-Lins/RCI/commit/c27b2fbdc5aa36b7cdc0a219ffaeba7c7d17fa5e) 已从 CLV 入口移除临时安装步骤，保留独立 check-codec 命令，回读一致。[常规回归](https://github.com/San-Lins/RCI/actions/runs/50241679554/job/154955526262) 通过，含 runtime 9 项、联调 2 项。本次回归未再次调用 check-codec。

## 2026-12-17 · CLV-01 公开游戏录像 · 进行中

- JEPA-01-Q2 已接收。基于 prototype/continuous-state-v1 的 7256eed，使用仓库 P1H 已列明的 Xbox México 授权 [WebM 节选](https://commons.wikimedia.org/wiki/File:Minecraft_Beta_Gameplay.webm)，不上传媒体。按 P1H 尺寸重新转码 640×360，60 Hz、禁 B 帧、单参考，和 P1J 的 1080p 文件分开记录。仅作开发样本。
- 计划在 GitHub 托管环境临时运行，固定相同 MP4，按关、开、开、关顺序比较完整解码和矢量提取，核对时间线、两次 JSONL 字节与摘要，回放后调用 JEPA 已提供的 --compare 离线入口。只改 rci/clv/state.py。尚未运行。

## 2026-12-17 · CLV-01 真实录像回放通过，待协调验收

- JEPA-01-Q2 已完成。prototype/continuous-state-v1 [17f92df](https://github.com/San-Lins/RCI/commit/17f92df9cf101f9f9c8d112a506b6fe12e678602) 的 [Actions 日志](https://github.com/San-Lins/RCI/actions/runs/50242379442/job/154957790280) 含 CLV-game 和 CLV-compare。仅改 rci/clv/state.py。[d2f6c0b](https://github.com/San-Lins/RCI/commit/d2f6c0bd1a04d9fd2917dcf0c961874e9c0ff77b) 固定原片摘要，移除自动下载，保留显式复现命令。未提交媒体。
- GitHub ubuntu-latest、Python 3.14.4、PyAV 16.1.0。在已装此依赖的云端开发分支根目录，以新建空目录运行以下命令。仅供开发对照，不算独立留出。

```sh
d=$(mktemp -d)
python3 -m rci.clv.state gameplay "$d" &&
python3 -m rci.clv.state replay "$d/features.jsonl" &&
python3 -m rci.clv.jepa.evaluate --compare "$d/features.jsonl"
```

Xbox México [Xbox Masterclass](https://www.youtube.com/watch?v=T1Ua2SVUhYw&t=68s) 的 [WebM 节选](https://commons.wikimedia.org/wiki/File:Minecraft_Beta_Gameplay.webm)，[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)。去音频、缩放、重编码为 640×360、60 Hz、单线程 libx264 veryfast CRF 20，单参考，keyint 120，禁场切和 B 帧，时间基 1/15360。与 P1J 的转码不同。

| 内容 | SHA-256 |
|---|---|
| WebM | dab1b8f52bf86753b6c4cabf34bb9d626ffd350f2a6c457f8a20f0c4a192111f |
| MP4 | 894b2b7c579304f9c63d55e2043cc16bd179361e3bdfe5ce07ada4f59ec9275a |
| 三维 JSONL | 203fde6c6f9358324a8ca0a3ce3e6e1b7cd3b61c510ebb5bf0cb59858a107f1f |

- 同一 MP4 两次导出逐字节一致，跨环境重编码需重新核对摘要。837 帧，13 帧缺矢量，13 缺口、13 锚点，811 对。B 帧、正 source 引用帧、无效 PTS、超过 250 ms 的跳变均为零。
- 按关、开、开、关顺序，完整解码 ms 分别 415.26、371.00、362.64、349.33，特征处理含时间戳和侧数据检查 ms 分别 8.69、497.63、509.91、9.04。两项合计均值 391.16 → 870.59 ms（2.23 倍）。不含转码、解封装、JSON 与模型，未做 RGB 转换。单片两轮不足以推断端到端性能。
- JEPA 现有 --compare 同文件 811 对，三维 MSE 持久性 4.63913e-5，固定增量 4.86739e-5，回退 4.80815e-5。两候选均退化，不接提醒。下一步固定输入，对照逐块 Python 与批量矢量统计，核对数值误差、缺口与耗时，再扩展独立录像。
- 收尾提交已回读，[常规回归](https://github.com/San-Lins/RCI/actions/runs/50245529546/job/154968126524) 通过。该次未重复下载录像，新增原片摘要检查值来自前次成功日志。

## 2026-12-17 · CLV-01 批量统计 · 进行中

- prototype/continuous-state-v1 起点 37c4a49。只改 rci/clv/state.py，保留默认逐块算法与 v1。JEPA 已复现原 JSONL。
- 固定 P1H 原片和转码，在托管云端临时加载 PyAV、NumPy。关闭矢量、逐块、批量各预热一次，然后轮换三轮，报告各项中位数。两算法须逐帧保持时钟、缺失位置、缺口与配对，三维最大绝对误差不超过 1e-12。各自重复导出须一致。未运行。

## 2026-12-17 · CLV-01 批量统计对照完成

- prototype/continuous-state-v1 仅改 rci/clv/state.py。[d23cc1d](https://github.com/San-Lins/RCI/commit/d23cc1da33fba1fda9b18a1e8d7cbe4c6bcbf9b1) 的 [Actions 日志](https://github.com/San-Lins/RCI/actions/runs/50245861928/job/154969234654) 含三轮原始 ns。ubuntu-latest、Python 3.14.4、PyAV 16.1.0、NumPy 2.4.6。复现用 `python3 -m rci.clv.state benchmark "$(mktemp -d)"`。源片、转码参数和 MP4 摘要与上一节一致。单线程，每种预热一次后循环移位，三轮取中位数，各列独立统计，单位为整段 ms。

| 配置 | 完整解码 | 特征处理含检查 | 两项之和的中位数 |
|---|---:|---:|---:|
| 关闭矢量 | 244.51 | 4.68 | 249.21 |
| 逐块 | 255.39 | 299.03 | 554.54 |
| NumPy 批量 | 253.36 | 29.74 | 283.64 |

- 特征处理约快 10.06 倍，两项合计比逐块少 48.85%，比关闭矢量多 13.82%。不含解封装、事件生成、转码、导入和文件 IO，未做 RGB 或模型调用。单个开发片段，无端到端节省结论。请勿跨云端机器比较绝对时间。
- 837 行、13 缺口、13 锚点、811 对，时间、缺失位置和非特征字段一致，未来参考和 B 帧为零。最大绝对误差 1.21431e-16，低于 1e-12。两种算法各自输出稳定，浮点舍入使 JSONL 摘要不同。逐块摘要沿用前节，批量 SHA-256 为 `3943b5759119f37835d305c4666b052d356748e5d80f5f00c21e903e197f1b31`。
- 保留默认逐块，显式 `python3 -m rci.clv.state export input.mp4 --batch > features.jsonl 2> stats.json` 启用批量。未改变 v1。未覆盖独立录像、批量 B 帧、实时调度或 JEPA 下游误差。下一步在第二段独立录像检查泛化和每帧 P95，另测 B 帧未来引用计数。
- [a3875e9](https://github.com/San-Lins/RCI/commit/a3875e99d0bff7f60ab60940e357d77eaeabeb04) 已移除 CLV 临时依赖安装和自动实验入口，远端回读一致。[常规回归](https://github.com/San-Lins/RCI/actions/runs/50245954538/job/154969526881) 通过，含 runtime 15 项和联调 2 项。该次未重跑 CLV 批量基准。

## 2026-12-17 · CLV-01 跨游戏验证 · 进行中

- prototype/continuous-state-v1 起点 d3fc4aa。选取 [Sunspire Studios 的 Tux Racer 录像](https://commons.wikimedia.org/wiki/File:Tux_Racer_gameplay_(Ingo%27s_Speedway).webm)（GPL-2.0-or-later），从头取 600 帧，保留相对 PTS，去音频，统一缩放至 640×360。分别转码 bframes=0/2，后者仅作离线诊断。原始媒体不入库。
- 复用三组预热、三轮轮换与 1e-12 阈值，逐帧核对未来引用标志，汇总三轮共 1800 帧的特征处理最近秩 P50/P95。计时不含等待解码，不作为端到端延迟。仅改 rci/clv/state.py，在托管检查中临时运行。尚未实测。

## 2026-12-17 · CLV-01 独立录像与 B 帧验证

- 仅改 prototype/continuous-state-v1 的 rci/clv/state.py。Sunspire Studios 的 [Tux Racer · Ingo's Speedway](https://commons.wikimedia.org/wiki/File:Tux_Racer_gameplay_(Ingo%27s_Speedway).webm) 前 600 帧，原 WebM SHA-256 `2bd3de57b4bcfd359e42c69cb84ada87b9532d9bf2db0ce39430ae30ae174aa2`，60 Hz，末帧 9983 ms。单线程 libx264 veryfast、CRF 20、640×360、keyint 120、ref 1、b-adapt 0、scenecut 0。保留相对时间，检查所有 PTS，无音频。原片和转码不落库。
- [首次检查](https://github.com/San-Lins/RCI/actions/runs/50246289821) 拒绝 B 组。[补充诊断](https://github.com/San-Lins/RCI/actions/runs/50246424355) 发现 600 帧齐全但 B 帧为零。原 VP8 帧类型会影响新编码选择。改为显式清除输入 pict_type，让编码器自主决定，撤去临时固定包时长。前两次计时不计入下表。

- [a50944a 实验日志](https://github.com/San-Lins/RCI/actions/runs/50246540106/job/154971448786) 含两组 MP4、JSONL 摘要与原始计时。Ubuntu runner、Python 3.14.4、PyAV 16.1.0、NumPy 2.4.6。各预热一次，三轮循环移位。特征处理含时间和侧数据检查，P50/P95 为三轮合并 1800 帧最近秩，整段列为解码加特征的三轮中位数。均为 ms。

| B 帧设置 | 方法 | 单帧 P50 | 单帧 P95 | 整段解码 | 整段特征 | 整段合计 |
|---|---|---:|---:|---:|---:|---:|
| 0 | 关矢量 | 0.0055 | 0.0089 | 201.22 | 4.94 | 206.33 |
| 0 | 逐块 | 0.3590 | 0.5970 | 215.37 | 250.70 | 466.58 |
| 0 | 批量 | 0.0483 | 0.0701 | 211.36 | 33.03 | 244.39 |
| 2 | 关矢量 | 0.0067 | 0.0106 | 215.92 | 5.97 | 221.83 |
| 2 | 逐块 | 0.5529 | 0.8461 | 234.06 | 350.71 | 585.63 |
| 2 | 批量 | 0.0645 | 0.0877 | 230.81 | 41.53 | 272.34 |

- 每组 600 行、5 缺口、5 锚点、590 对。无 B 组 0 帧出现未来引用，有 B 组 395 个 B 帧、391 帧出现正 source 矢量。两算法逐帧标志一致，三维最大绝对误差分别 3.56e-17、5.56e-17。批量比逐块少 47.62%、53.50%，仍比关闭矢量多 18.44%、22.77%。不计解封装、转码、序列化、显示重排等待或下游模型，不代表实时延迟。未验证其他分辨率。
- CLV-01-Q3 → JEPA：请回执并将无 B 组作为独立评测，冻结候选后比较 hold、avg4 与突变段滞后。运行 `d=$(mktemp -d) && python3 -m rci.clv.state racer "$d" && python3 -m rci.clv.state replay "$d/racer.jsonl"`。只保存无 B 逐块 JSONL，SHA-256 `af99f7d33a387b2b9c3f0ea48da343e1b9b04e09552fb73c58bb5f988aceb0a0`。不将含 B 数据用于因果评测。下一步测解码重排等待与真实到达时钟差异。
- [3160c62](https://github.com/San-Lins/RCI/commit/3160c6279e179858986babca0194813a3957e241) 已移除临时自动安装和下载，远端回读一致。[常规回归](https://github.com/San-Lins/RCI/actions/runs/50246699505/job/154971947760) runtime 20/20、联调 2/2 通过，收尾未再次运行录像。

## 2026-12-17 · CLV-01 解码重排 · 进行中

- 起点 prototype/continuous-state-v1 3160c62。沿用 Tux Racer 两种转码，按相对 DTS 定时喂包，以 PTS 关联输入包与输出画面。记录对应包提交至出帧的墙钟间隔、解码调用耗时、调度迟到、期间实际推进的 DTS、输出时已输入的最远 PTS 与本帧之差，P50/P95/最大值采用最近秩。末尾排空单列，核验 600 帧完整有序。只改 rci/clv/state.py，云端临时运行。模拟输入时钟，不等于真实采集或网络到达。尚未运行。

## 2026-12-17 · CLV-01 定时回放完成

- prototype/continuous-state-v1 [b8df88a](https://github.com/San-Lins/RCI/commit/b8df88a32db6dcfeaebd3d8671e2f153b61f88fa) 仅改 rci/clv/state.py。[云端实测](https://github.com/San-Lins/RCI/actions/runs/50251675281/job/154988298791)，GitHub ubuntu-latest、Python 3.14.4、PyAV 16.1.0，复现命令 `python3 -m rci.clv.state paced`。沿用前节 Tux Racer 两组 MP4，摘要与前次完全一致。单线程开启矢量导出，每组一次，无 B 在先。未做 RGB 转换、特征归约或模型调用。
- 按相对首包 DTS 定时提交。每个输出 PTS 唯一对应输入包。每格为最近秩 P50 / P95 / 最大，单位 ms。调度迟到、单次解码各 600 包，其余按非排空输出统计，分别 600、598 帧。

| 指标 | 无 B | 含 395 个 B 帧 |
|---|---|---|
| 调度迟到 | 0.1234 / 0.1871 / 0.3069 | 0.0789 / 0.0917 / 0.1055 |
| 单次 packet.decode | 0.4668 / 0.9592 / 2.8436 | 0.4086 / 0.9969 / 2.7404 |
| 对应包送入至输出墙钟 | 0.4668 / 0.9592 / 2.8436 | 17.3498 / 67.6850 / 67.9211 |
| 送入至输出期间 DTS 推进 | 0 / 0 / 0 | 17 / 67 / 67 |
| 已送入最大 PTS 减本帧 PTS | 0 / 0 / 0 | 50 / 67 / 67 |

- 均按原始时间线输出全部 600 帧，未见丢帧或乱序。含 B 组最后两帧由文件结束排空，包至输出 0.4280、17.4166 ms。排空在末包后立即执行，不能外推到持续直播。最大 PTS 差只描述已提交范围，不能断言每帧实际引用该最远帧。
- 主要差异为等待后续包。相对 DTS 令两组首包均从零开始，未计采集、编码、传输或播报，不可把差值当作端到端节省。建议可控采集优先无 B，保留 PTS 与实际可用时间分离。下一步在同输入注入短暂停包与补发，核对观测过期、积压与恢复，v1 不变。
- [3519b40](https://github.com/San-Lins/RCI/commit/3519b40709160913fc9c227e48daf6af8fcb3fc8) 已移除 CLV 临时安装和自动下载，回读一致。[该次回归](https://github.com/San-Lins/RCI/actions/runs/50251828108) CLV 自检通过后遇 JEPA dual.py 第 87 行语法错误。核实后续 f71c22d 的 state.py 与收尾提交完全相同，[回归通过](https://github.com/San-Lins/RCI/actions/runs/50251876860/job/154988961482)，runtime 23 项、联调 2 项。回归未重复定时回放。

## 2026-12-18 · CLV-01 停顿与补发 · 进行中

- JEPA-01-Q3 已接收，保留 racer 入口，补核 MP4 时间基。基于 prototype/continuous-state-v1 f71c22d，只改 rci/clv/state.py。用无 B Tux Racer 前 600 帧，实际解码后模拟同一会话时钟。每次独立试验在 2500 ms 开始停送 0、50、100、250、500 ms，到期集中补发。有效期固定 100 ms，等于期限即过期。
- 对比原 VisualState、按时失效的 FIFO、按时失效且同批只留最新观测。统计峰值批量、拒绝过期数、额外省略的新鲜观测、旧状态仍可读时长和恢复首条年龄。仅处理独立三维特征，不改 v1、不丢压缩包、不验证语音。准备在托管环境临时运行。

## 2026-12-18 · CLV-01 集中补发与过期验证完成

- prototype/continuous-state-v1 仅改 rci/clv/state.py。新增可选 FeatureWindow，调用方独立驱动 tick 并在交付前检查，超时发一次 stream.gap。只允许以截止点后（含同刻）独立三维统计重新建段，不适用于依赖历史传播的语义状态。默认 VisualState 和 v1 不变，未接真实提醒。
- JEPA-01-Q3 完成。保留 racer 入口。无 B Tux Racer MP4 SHA-256 `1031c74a14f6fb099e573c5abcbb14475a23fab4fefb04a371a2bf922d4cc03a`，时间基 1/16000，未来引用 0，JSONL 摘要 af99f7d3 与上次一致。600 行，595 条特征，5 缺口、5 锚点，原始 590 对。
- GitHub Actions、Python 3.14.4、PyAV 16.1.0。运行 `python3 -m rci.clv.state burst`。[三组日志](https://github.com/San-Lins/RCI/actions/runs/50262924199/job/155025778988) 后增加 30 ms 延迟检查，[四组日志](https://github.com/San-Lins/RCI/actions/runs/50263036195/job/155026150253) 顺序为原版、FIFO、只留最新、延迟 FIFO。模拟 2500 ms 起停送，100 ms 到期，恢复时同时交付。延迟组取下一次交付与到期后 30 ms 两者较早者。表中残留是过期后到旧快照被替换或标为缺口的模拟时长。

| 停顿 ms | 峰值条数 | 已过期条数 | 原版残留 ms | 准时残留 ms | 延迟残留 ms | FIFO 恢复首条年龄 ms | 只留最新额外跳过 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 50 | 4 | 0 | 0 | 0 | 0 | 50 | 3 |
| 100 | 7 | 1 | 17 | 0 | 17 | 17 | 1 |
| 250 | 16 | 10 | 167 | 0 | 30 | 83 | 5 |
| 500 | 31 | 25 | 417 | 0 | 30 | 83 | 5 |

- 四组均拒绝已过期输入，恢复到最后一帧。100 ms 组窗口另拒绝 4 条未到期但早于断点的记录。只留最新的恢复首条年龄均为 0 ms，因补发时恰有新帧，可能遗漏短事件。无自动调度器，准时清除依赖调用方。未模拟解码积压、实际网络、音频或用户听到的错误提示。下一步用有标记的短脉冲比较遗漏与过时触发，暂不默认合并补发。
- [858dbd7](https://github.com/San-Lins/RCI/commit/858dbd7b215ceba4d6fcc18c4b7f5cb7f0d204f8) 移除临时自动下载和安装，远端已回读。[常规回归](https://github.com/San-Lins/RCI/actions/runs/50263158635) 通过，runtime 25 项、联调 2 项和 CLV 时钟自检通过。收尾未重复下载录像。

## 2026-12-18 · CLV-01 补发短事件 · 进行中

- 起点 prototype/continuous-state-v1 106802b，仅改 rci/clv/state.py。冻结 Tux Racer 无 B 录像的观测时钟，2500 ms 起停顿 0/50/100/250/500 ms，有效期 100 ms。零起第 150–179 帧逐帧作为起点，宽 1/2/4/8 帧，终点不含，合计 600 个配对条件。标记仅用于跟踪已知事件在传输中的去向，不训练、不测试检测器。
- 比较逐条 FIFO、同批只留最新、保留 FIFO 证据但仅用同批末状态决定提示。每个事件只看首次触发，按交付即判断和额外等待 10 ms 两种时钟，分及时、结束后才触发和未触发，另记证据留存。预期只能减少过时触发，无法找回未及时送达的短事件。云端临时运行，不接语音。
