# VerseCopilot

[简体中文](#中文) · [English](#english) · [下载 / Download v0.2.1](https://github.com/fuchunqing/VerseCopilot/releases/tag/v0.2.1) · [更新公告 / Release notes](docs/RELEASE_v0.2.1.md) · [MIT](LICENSE)

## 中文

**星际公民 5.0 语音副驾与手机仪表** · Windows x64 · v0.2.1

VerseCopilot 读取游戏遥测，播报进近高度、刹停距离、航程和返程燃料估算。你可以按住 `V` 提问，也可以关闭语音输入，只听自动告警。

**本版新增**　中文与英文界面即时切换、英文语音指令、玩家启动的辅助降落，以及独立更新的星盒桥接。详见[中文更新公告](docs/RELEASE_v0.2.1.md#中文)。

### 第一次使用

1. [精简版 · 116 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64.zip) 使用在线语音或系统回退。 [完整版 Full · 480 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64-Full.zip) 另含北辰 1978 V2 和低电音 V2 两套离线语音引擎。选择一个版本，完整解压到可写目录，运行 `VerseCopilot.exe`。升级前退出旧版并备份设置。语音识别模型和第三方安装包另行下载。
2. 选择「启动模拟（Mock）」预览仪表和播报。在 **07 语言与模型** 中选择中文或英文，按需下载语音识别模型。
3. 在游戏 Settings → Comms 开启 Telemetry。将遥测口令粘贴到舰桥总览，点击「连接实盘（Live）」。默认端口为 `2942`。
4. 默认按住 `V` 说话，松开后识别。可在 **04 控船与按键** 设置唤醒词或关闭语音输入。
5. 手机仪表请打开 **08 插件中心 → 手机互通与星盒**。桥接地址、配对码、遥测口令分别填写。只在可信局域网使用。

### 飞行中的提示

| 场景 | 提示内容 |
| --- | --- |
| 登舰与气闸 | 加压环境、温差、气压、重力和维生系统 |
| 巡航与跃迁 | 距离、航程时间、预计耗油和返程余量 |
| 进近与着陆 | 减速、高度倒数、下降过快、拉起、起落架和接地 |
| 船员与载具 | 生命体征、过载、护盾、武器组和反制弹药库存 |
| 任务与补给 | 追踪任务、报酬、维修、加油和补给 |

**辅助降落**由玩家主动开启。说「开启辅助降落」后，程序可尝试放起落架、接地后关引擎。说「取消降落」可中止。你仍需控制航向、速度和接地，亲自核对飞船姿态与起落架。遥测不能可靠判断俯仰或倒扣。预测值受船型、改装和数据质量影响。

### 音色与隐私

- 基础播报无需 API Key。在线语音合成和可选 AI 对话会向服务商发送相关文本。Full 已包含两套离线音色，识别模型按需下载。
- 部分指令会模拟按键，请先核对游戏键位。不要分享口令、密钥或使用过的配置文件。
- 本工具为非官方、非商业社区开源项目，与 Cloud Imperium Games 无隶属关系。不提供自动开火或自动投放反制弹药。

---

## English

**Voice copilot and mobile dashboard for Star Citizen 5.0** · Windows x64 · v0.2.1

VerseCopilot reads game telemetry and announces approach altitude, braking distance, travel time and estimated return fuel. Hold `V` to ask a question, or disable voice input and listen to automatic alerts.

**New in this release**　Switch between Chinese and English, use English voice commands, start landing assistance by voice and check StarBox updates independently. Read the [English release notes](docs/RELEASE_v0.2.1.md#english).

### Quick start

1. [Lite · 116 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64.zip) uses online speech or the system fallback. [Full · 480 MiB](https://github.com/fuchunqing/VerseCopilot/releases/download/v0.2.1/VerseCopilot-v0.2.1-win64-Full.zip) also includes two offline Mandarin voices, Beichen 1978 V2 and Low Electro V2. Choose one archive, extract it to a writable folder and run `VerseCopilot.exe`. Close the previous version and back up your settings before upgrading. Speech recognition models and third-party installers are separate.
2. Choose **Mock** to preview the instruments and callouts. Open **07 语言与模型** to switch to English and download a recognition model if needed.
3. In Star Citizen, enable Telemetry under Settings → Comms. Paste the telemetry passphrase into the dashboard and select **Live**. The default game telemetry port is `2942`.
4. Hold `V` to speak and release it to submit. In **04 · Ship controls**, you can set a wake word or turn off voice input.
5. For the mobile dashboard, open **08 · Plugin center** and select StarBox. Enter the bridge address, pairing code and telemetry passphrase in their respective fields. Use a trusted LAN.

### In-flight callouts

| Situation | What you hear |
| --- | --- |
| Boarding and airlocks | Pressure changes, temperature, gravity and life support |
| Cruise and quantum travel | Distance, travel time, estimated fuel use and return reserves |
| Approach and landing | Deceleration, altitude countdowns, sink rate, pull-up warnings, gear and touchdown |
| Crew and vehicle | Vitals, G-force, shields, weapon groups and countermeasure inventory |
| Missions and services | Tracked objectives, payments, repairs, refueling and resupply |

Say **“Auto Land”** to let the assist try to deploy the gear and shut down engines after touchdown. Say **“Abort Landing”** to cancel. You still steer, control speed and fly the touchdown. Check attitude and gear yourself. Telemetry cannot reliably determine pitch or inverted flight. Estimates vary with ship type, loadout and data quality.

### Voices and privacy

- Basic callouts require no API key. Online speech and optional AI chat send relevant text to their providers. Full includes two offline voices. Download recognition models as needed.
- Some commands simulate keystrokes. Check your key bindings first. Keep credentials and personal configuration files private.
- This free, open-source community project is unofficial, non-commercial and independent of Cloud Imperium Games. It does not automate firing or countermeasure deployment.

## 源码与构建 · Development

在项目根目录运行以下命令。仅在配置不存在时复制模板。
Run from the repository root. The setup command preserves existing settings.

```powershell
if (!(Test-Path config.json)) { Copy-Item config.example.json config.json }
py -3 -m pip install -r requirements.txt
py -3 main.py
```

退出程序后再打包，避免可执行文件被占用。
Close the application before building. The build refreshes the portable ZIP and the personal executable.

```powershell
py -3 -m unittest discover -s tests
node --check ui/app.js
powershell -ExecutionPolicy Bypass -File build\build_exe.ps1 -Version 0.2.1
```

- `releases/VerseCopilot-v0.2.1-win64.zip` — 对外发布包 · Public build
- `personal/` — 自用目录，请勿分享 · Private installation

## 自愿赞赏 · Support

如果这些播报让你的飞行更轻松，欢迎请作者喝杯咖啡。赞赏完全自愿，所有功能免费开放。

If the callouts help on your flights, you’re welcome to buy the developer a coffee. Donations are optional and unlock no extra features.

| 微信支付 · WeChat Pay | 支付宝 · Alipay |
| :---: | :---: |
| <img src="docs/donate/wechat.png" width="200" alt="微信赞赏二维码 / WeChat Pay"> | <img src="docs/donate/alipay.png" width="200" alt="支付宝赞赏二维码 / Alipay"> |
