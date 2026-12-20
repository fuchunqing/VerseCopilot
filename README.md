# VerseCopilot — 星际公民 5.0 独立 AI 语音副驾

> **声明**：非官方独立社区开源工具，非商业用途，与 Cloud Imperium Games (CIG) 无隶属关系。  
> **合规红线**：严格遵守官方 Telemetry SDK 规范，**绝不包含任何自动开火、自动释放反制弹药、自动自毁/弹射或绕过玩家控制的自动化战斗逻辑**。所有非战斗控船动作均须由驾驶员主动发起。

## 功能亮点 (v0.1.0)

- **官方 5.0 gRPC 遥测全量接入**：20Hz 实时流、断线自动重连、无游戏 Mock 模拟模式。
- **快通道本地零延迟告警 & 三级优先级语音队列**：
  - 紧急告警（生命/血氧、导弹、受击、碰撞拉起、黑视/红视过载、船体严重受损、战斗/量子模式切换、已安全着陆）最高优先级即时插队打断，且不丢失后续普通播报。
  - Edge 神经网络中文语音（支持多音色切换、试听与本地缓存）+ Windows SAPI5 离线兜底；支持罗马数字（如 `Nyx I / II`、`Mk II`）自然转读。
  - 完整飞行播报：上线位置与环境播报、长按 `Y` 离座室外环境播报、短/长距离量子跃迁分级播报、阶梯喊高与勾股俯冲撞地预警、停机坪修复/加油/补给完成播报、追踪任务/进度/赏金到账/犯罪等级播报。
- **慢通道语音副驾 & 60+ 官方非战斗控船动作**：
  - 全局免钩子 PTT 按键说话（支持键盘及鼠标侧键）+ 本地 Faster-Whisper 语音识别 + DeepSeek OpenAI 兼容对话。
  - 绑定 60+ 官方非战斗 gRPC 动作（空管、自动降落、起落架、VTOL、夜视仪、灯光、舱门、模式切换、电源配电 Pips 等）。
  - 零延迟本地语音问答：随时查询位置/室外环境、航向/海拔/加力、任务简报/余额/犯罪等级、饥饿/口渴/体温、武器/舱门/飞控、帧率/延迟。
- **mobiGlas 暗黑科幻风桌面界面**：基于 PyWebView 构建，无黑框控制台，支持一键打包绿色免安装 `.exe`。

## 快速开始

### 方式一：绿色免安装版（推荐）
1. 从 GitHub Releases 或百度网盘下载 `VerseCopilot-v0.1.0-win64.zip` 并解压：
   - **百度网盘下载**：`【上传后在此填入百度网盘分享链接与提取码】`
2. 在星际公民 5.0 游戏内 `Settings -> Comms` 开启 Telemetry，复制 `Passphrase`。
3. 双击运行 `VerseCopilot.exe`，在「舰桥总览」填入 Passphrase 点击 **连接实盘 (Live)**。
4. （可选）在「AI 大脑与音色」填入 DeepSeek API Key 开启自由对话。

### 方式二：源码运行
```powershell
copy config.example.json config.json
py -3 -m pip install -r requirements.txt
py -3 main.py
```

### 一键打包双版本（脱敏发布版 + 个人自用版）
```powershell
powershell -ExecutionPolicy Bypass -File build\build_exe.ps1 -Version 0.1.0
```
- 脱敏发布版与网盘压缩包输出至 `releases\v0.1.0\` 与 `releases\VerseCopilot-v0.1.0-win64.zip`
- 个人自用版同步输出至 `personal\`（保留本地 `config.json` 与缓存）

## 测试
```powershell
py -3 -m unittest discover -s tests -v
```

## 支持作者（完全自愿）

本项目为**免费开源社区工具，非商业用途**，全部功能均无任何付费限制。  
如果 VerseCopilot 让你在星际公民 5.0 的飞行更有沉浸感，欢迎随缘请作者喝杯咖啡；不赞赏也完全不影响任何功能与后续更新！

| 微信赞赏 | 支付宝赞赏 |
| :---: | :---: |
| ![微信收款码](docs/donate/wechat.png) | ![支付宝收款码](docs/donate/alipay.png) |

---

## English Overview (For International Pilots)

**VerseCopilot** is a free, open-source, community-made **AI Voice Co-Pilot** desktop app for **Star Citizen 5.0**, built exclusively on the official CIG Telemetry gRPC API.

> **Disclaimer & Compliance**: Unofficial independent community open-source tool, non-commercial use, not affiliated with Cloud Imperium Games (CIG). Zero memory reading, zero game file modification, and strictly **NO automated combat actions** (no auto-fire, no auto-countermeasures). All non-combat ship actions require explicit pilot voice/command initiation.

### Key Features
- **Official SC 5.0 20Hz Telemetry gRPC** with auto-reconnect and built-in Mock mode.
- **3-Tier Priority Voice Queue**: Urgent warnings (health, missiles, hits, GPWS pull-up, G-LOC blackout/redout, severe hull damage, SCM/NAV mode switch, touchdown) preempt immediately without dropping queued normal callouts.
- **60+ Non-Combat Voice Controls**: Global hook-free PTT (`V` / mouse side buttons) + local Faster-Whisper STT + optional DeepSeek / OpenAI-compatible AI.
- **Full Flight, Environment & Contract Briefings**: Online & leave-seat planetary environment, short/long quantum jump callouts, gear-down altitude callouts & GPWS, pad repair/refuel/restock completion, tracked contract & aUEC payouts.

### Want an English Voice Co-Pilot? (Easy 2-Minute Customization)
The default v0.1.0 callouts are in Chinese, and adapting it to English (or any other language) is super easy:
1. **Switch TTS Voice**: Set `tts.voice_name` in `config.json` (or the UI) to any Edge Neural English voice such as `en-US-AriaNeural`, `en-US-GuyNeural`, or `en-GB-SoniaNeural`.
2. **Switch AI Persona**: Change `persona_prompt` in the UI to English. Faster-Whisper automatically recognizes English speech out of the box.
3. **Translate Callouts with AI**: All local alert & action voice lines live cleanly in `core/fast_alerts.py` and `core/actions.py`. You can ask any AI assistant to translate those strings into English (or your preferred language) and run `py -3 main.py` or rebuild the `.exe` via `build\build_exe.ps1`!


