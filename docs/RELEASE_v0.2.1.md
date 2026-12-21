# VerseCopilot v0.2.1

[简体中文](#中文) · [English](#english) · [Windows x64 · Lite](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64.zip)

## 中文

**辅助降落、双语界面与星盒桥接更新**

[精简版 · 116 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64.zip) 使用在线语音或系统回退。 [完整版 Full · 480 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64-Full.zip) 另含北辰 1978 V2 和低电音 V2 两套离线语音引擎。选择一个版本，完整解压到可写目录，运行 `VerseCopilot.exe`。升级前退出旧版并备份设置。语音识别模型和第三方安装包另行下载。

### 06 辅助功能

- **玩家主动启动**。说「开启辅助降落」「我准备降落了」或 “Auto Land”。说「取消降落」「复飞」或 “Abort Landing” 可中止。方向、速度和接地仍由玩家控制。
- **放起落架**。有雷达高度时，副驾会提醒减速，并在达到设定高度时尝试放架，默认 80 米。没有雷达高度时，等待游戏发出近距警报（PROX）再尝试放架。请核对按键和起落架指示，必要时手动操作。
- **接地后**。确认接地且速度持续低于 2.5 m/s 达 0.8 秒后，可自动关闭引擎并保持主电源开启。已减少关引擎时因燃料读数瞬间归零引起的误报。
- **低空告警**。放架后在离地 20 米内缓降，普通碰撞预警持续亮起时只播报一次。速度达到 25 m/s、下沉率达到 10 m/s、数据缺失或风险升高时，恢复正常告警。降落降频规则不屏蔽严重碰撞或紧急拉起提示。遥测无法可靠判定俯仰和倒扣，请自行确认姿态。

### 07 语言与模型

- 即时切换简体中文和英文界面，选择会保留。法语仍在计划中。
- 按需下载 Faster-Whisper 的多语种 `base` 或英语专用 `tiny.en`、`base.en`、`small.en` 模型。
- 支持英文非战斗语音指令。可选 Aria、Guy（美国）、Sonia、Ryan（英国）和 Natasha（澳大利亚）五款英文音色。

### 语音控制和告警

- **04 控船与按键**可选按键说话（默认按住 `V`）、自定义唤醒词配合按键，或关闭语音输入、仅保留自动播报。
- **03 AI 大脑与音色**提供 DeepSeek、OpenAI 和 Gemini 兼容接口预设。基础指令无需密钥。可选 AI 只能请求允许的非战斗动作，保留对战斗指令、问句、否定及假设语句的过滤。在线服务会接收相关文本。
- 支持导入兼容的本地音色包（`.vcvoice.zip`、`.zip`、`.exe`）。请只使用可信来源。
- 可选副驾播报或简短战机告警，以及现代数字和 SPO-15 风格的合成雷达告警音。可用本地 WAV 替换。相同优先级的紧急告警依次播报。
- 可在舰桥总览或语音与告警总控中停止当前播报并清空队列。进出机库时会区分人工加压环境和行星大气。

### 08 插件中心

星盒桥接转发完整实盘遥测帧，补齐舰船资料和图片缓存，分别标注桥接地址、遥测口令与配对码。电脑端更新可单独下载并比对接口，不会自动替换运行版。仅在可信局域网使用，切勿分享凭据。星盒适配已拆分，原有导入入口继续兼容。

**验证范围**　82 项单元测试及前端语法检查通过。最终 EXE 尚未完成实飞放架、逐键控制或连续角色切换验收。

免费开源的非官方、非商业社区项目，与 Cloud Imperium Games 无隶属关系。使用游戏官方 gRPC 遥测接口，不读取游戏内存、不修改游戏文件，不提供自动开火或自动投放反制弹药。部分操作会模拟按键。

---

## English

**Landing assist, a bilingual interface and StarBox bridge updates**

[Lite · 116 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64.zip) uses online speech or the system fallback. [Full · 480 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64-Full.zip) also includes two offline Mandarin voices, Beichen 1978 V2 and Low Electro V2. Choose one archive, extract it to a writable folder and run `VerseCopilot.exe`. Close the previous version and back up your settings before upgrading. Speech recognition models and third-party installers are separate.

### 06 · Flight assistance

- **You start the assist.** Say “Auto Land” to start or “Abort Landing” to cancel. You still steer, control speed and fly the touchdown.
- **Landing gear.** With radar altitude available, the copilot prompts you to slow down and attempts deployment at the configured height, 80 m by default. Without radar altitude, it waits for a proximity warning (PROX). Check your key bindings and gear indicator. Deploy manually if needed.
- **After touchdown.** Once the game reports a landing and speed stays below 2.5 m/s for 0.8 seconds, the assist can shut down the engines while leaving main power on. It also filters brief zero-fuel readings during shutdown.
- **Final approach.** With gear down and a gentle descent within 20 m of the ground, a continuous ordinary proximity warning is announced once. Normal alerts resume at 25 m/s, at a sink rate of 10 m/s, when data is missing or when risk increases. This rule preserves critical collision and emergency pull-up alerts. Telemetry cannot reliably identify pitch or inverted flight. Check your attitude manually.

### 07 · Language and models

- Switch between Simplified Chinese and English without restarting. Your preference is saved. French is planned.
- Download the multilingual Faster-Whisper `base` model or an English-only model on demand. Options include `tiny.en`, `base.en` and `small.en`.
- Use English voice commands for supported non-combat actions. Choose Aria or Guy (US), Sonia or Ryan (UK), or Natasha (Australia).

### Voice controls and alerts

- **04 · Ship controls and key bindings** offers push-to-talk (hold `V` by default), a custom wake word with push-to-talk, or alerts only with voice input disabled.
- **03 · AI and voices** adds presets for DeepSeek, OpenAI and a Gemini-compatible endpoint. Basic commands work without an API key. Optional AI requests are limited to supported non-combat actions. Filters cover combat commands, questions, negations and hypothetical statements. Online services receive the relevant text.
- Import compatible local voice packs in `.vcvoice.zip`, `.zip` or `.exe` format. Use trusted sources only.
- Choose standard copilot callouts or concise fighter-style warnings. Switch between modern digital and SPO-15-style radar warning tones or supply your own WAV files. Urgent alerts at the same priority play in sequence.
- Stop playback and clear the queue from the dashboard or voice settings. Hangar announcements now distinguish artificial pressurization from planetary atmosphere.

### 08 · Plugin center

The StarBox bridge forwards complete live telemetry frames, adds ship data and image caching, and labels the bridge address, telemetry passphrase and pairing code separately. Download desktop updates and compare interfaces without replacing the active bridge. Use a trusted LAN and keep credentials private. The adapter now lives in a separate module and retains the previous import path.

**Test coverage**　All 82 unit tests and the JavaScript syntax check passed. In-flight gear deployment, individual controls and repeated role changes remain unverified in the final executable.

VerseCopilot is a free, open-source, non-commercial community project independent of Cloud Imperium Games. It uses the official gRPC telemetry interface, does not read game memory or modify game files, and does not automate firing or countermeasure deployment. Some controls simulate keystrokes.

**致谢 · Credits**　[StarBox](https://github.com/Fuyoo-SC/StarBox) · [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper) · [MIT](https://github.com/fuchunqing/VerseCopilot/blob/v0.2.1/LICENSE)
