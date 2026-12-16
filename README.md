# RCI · Real-time Continuous Intelligence

**English** · [简体中文](README.zh-CN.md) · [MIT License](LICENSE)

**Can an assistant notice that its advice has become wrong while it is still speaking?**

Imagine a game assistant suggesting a rest just as the player's stamina recovers. It should keep watching during speech, stop the outdated suggestion, and correct itself only if the player heard something misleading. A late model response should never restart the warning.

RCI explores that interaction through offline notebooks. The first use case is a game companion that observes and advises while the player stays in control. Live capture, a complete real-time assistant, and the MCP/API interface remain research goals.

## Run the first experiment

[Open P0 in Google Colab](https://colab.research.google.com/github/San-Lins/RCI/blob/main/RCI_P0_Synthetic_State_Tracking.ipynb) · [View the notebook on GitHub](RCI_P0_Synthetic_State_Tracking.ipynb)

1. Start a fresh CPU runtime and choose **Runtime → Run all**. The notebook uses NumPy and synthetic trajectories. No video, GPU, or Drive mount is required.
2. Check for `RCI P0 complete` at the end. The notebook saves and reloads `rci_p0_synthetic_v1.npy` in the working directory. Use an empty directory if running locally.
3. Compare position error before and after calibration. Lower root mean square error (RMSE) is better.

| Test condition | Raw updates | Learned calibration |
| --- | ---: | ---: |
| Same observation scale as training | 1.764 | 0.435 |
| Previously unseen scale | 0.388 | 1.742 |

Calibration helped on new trajectories at the training scale and hurt when the scale changed. This synthetic test illustrates why a video experiment needs independent recordings.

## What the gameplay test showed

[P1J-A](RCI_P1J_A.ipynb) compared scene classification schedules on one 13.95-second Minecraft clip at 1080p60. Eight timestamps supplied reference examples and 20 others served as checks. The rule below required two matching observations at least 50 ms apart before accepting a state change.

| Schedule | Classifier calls | Correct checks |
| --- | ---: | ---: |
| Every frame | 837 | 17/20 |
| Adaptive | 124 | 17/20 |
| Uniform, offline | 124 | 17/20 |
| Fixed 5 FPS | 70 | 17/20 |

**Adaptive sampling tied uniform sampling at the same budget.** Fixed 5 FPS matched the score with fewer calls, although it missed different timestamps. Every method still decoded all 837 frames. The call counts alone cannot establish compute or energy savings.

To reproduce this comparison, supply the exact `Minecraft_Beta_Gameplay.mp4` checked by SHA-256 in the notebook. The file is outside this repository. A fresh transcode of the linked source may have a different hash. See the [full results and test plan in Chinese](P1J.md) for timing, sampling offsets, and failure cases.

<a id="实验笔记本"></a>

## Experiment notebooks

Each notebook runs independently. The identifiers track experiment order. The [roadmap](ROADMAP.md) lists the criteria for completing each research phase.

| Question | Experiments |
| --- | --- |
| How does motion affect state estimates? | [P0 synthetic tracking](RCI_P0_Synthetic_State_Tracking.ipynb) · [P0 H.264 replay](RCI_CLV_P0_Video.ipynb) · [P1 motion events](RCI_CLV_P1_Motion_Events.ipynb) |
| Can the system remember objects across observations? | [P1B single object](RCI_CLV_P1B_Object_Memory.ipynb) · [P1C automatic detection](RCI_CLV_P1C_Auto_Memory.ipynb) · [P1D spatial memory](RCI_CLV_P1D_Scene_Memory.ipynb) |
| Can new evidence cancel advice? | [P1E world state](RCI_P1E_World_State.ipynb) · [P1F asynchronous reasoning](RCI_P1F_Async_Cognition.ipynb) · [P1G interruptible Mandarin speech](RCI_P1G_Interruptible_Speech.ipynb) |
| What changes on recorded gameplay? | [P1H gameplay replay](RCI_P1H_Gameplay.ipynb) · [P1I scene classification](RCI_P1I_Minecraft.ipynb) · [P1J-A sampling schedules](RCI_P1J_A.ipynb) |

## Research design

Continuous Latent Vision (CLV) is RCI's visual subsystem. The long-term goal is to update visual state from motion vectors, timing, and codec residuals, refreshing selected visual anchors when evidence becomes uncertain. The current PyAV replay decodes pixels. Its brightness differences are distinct from codec residuals.

The proposed runtime keeps observing while reasoning and speech proceed independently. Each suggestion carries the facts it depends on and an expiry time. When those facts change, playback can stop and late results can be discarded.

Read the [research plan](RESEARCH.md), [architecture](ARCHITECTURE.md), and [contribution guidelines](AGENTS.md) in Chinese.

## Contributing

The next experiment will freeze the sampling rules and compare them on at least three independent recordings. Reports of missed events, false alerts, or stale speech are especially useful. Include the commit, environment, steps, expected behavior, and actual behavior with anonymized timestamps. Keep private recordings, raw audio, credentials, and model weights out of the repository.

## License

Copyright © 2026 San Lins. RCI's original software and accompanying documentation are available under the [MIT License](LICENSE). Third-party media, models, and dependencies retain their own licenses.
