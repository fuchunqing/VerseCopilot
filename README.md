# VerseCopilot

**星际公民 5.0 中文语音播报**　·　Windows x64　·　v0.2.0

[下载 Windows 版](https://github.com/fuchunqing/VerseCopilot/releases/tag/v0.2.0) · [更新公告](docs/RELEASE_v0.2.0.md) · [English](#english) · [MIT](LICENSE)

高速飞向着陆区时，什么时候该减速？跃迁到目的地后，燃料还够返程吗？VerseCopilot 读取游戏遥测，用中文播报这些信息。

**v0.2.0 新增**　手机仪表和星盒兼容桥接、飞船自检与姿态仪。完整版另含北辰 1978 V2 和低电音 V2 两套离线语音。

> 免费开源的非官方社区项目，非商业用途，与 Cloud Imperium Games（CIG）无隶属关系。飞行由玩家操作，不提供自动开火、自动投放反制弹药等战斗自动化功能。

## 第一次使用

1. 在 [v0.2.0 下载页](https://github.com/fuchunqing/VerseCopilot/releases/tag/v0.2.0) 的 **Assets** 中选择精简版 **VerseCopilot-v0.2.0-win64.zip** 或完整版 **VerseCopilot-v0.2.0-win64-Full.zip**。完整解压到可写目录，运行 `VerseCopilot.exe`。
2. **先试听**　没有启动游戏时，选「启动模拟（Mock）」查看仪表。在「AI 大脑与音色」里试听或更换音色。
3. **连接游戏**　在游戏的 Settings → Comms 中开启 Telemetry。复制 Passphrase，粘贴到「舰桥总览」，点击「连接实盘（Live）」。默认端口为 `2942`。
4. **按住说话**　默认按住 `V` 提问，例如“刹停距离是多少？”松开后识别。首次使用 Faster-Whisper 可能需要联网下载识别模型。

升级时先退出旧版，再解压到新目录。保留原有 `config.json`，按需迁移设置。请勿公开口令、API Key 或使用过的配置文件。

## 飞行途中能听到什么

| 场景 | 播报与提示 |
| --- | --- |
| 登舰与气闸 | 加压空间切换、维生系统、温差、气压、重力和大气状况，舱内高温提醒 |
| 巡航与跃迁 | 目标距离、航程时间、预计耗油、返程余量及氢燃料续航 |
| 进近与着陆 | 提前减速提醒、高度倒数、下降过快、拉起、起飞后下沉、起落架状态和接地提示 |
| 船员与载具 | 生命体征、过载、护盾、武器组状态和反制弹药库存 |
| 任务与补给 | 追踪任务、报酬到账、维修、加油和补给完成提示 |

播报基于游戏遥测。燃料、耗时、刹停距离等预测受船型、改装和数据质量影响。紧急告警优先于普通播报。

## 音色与数据

- **公开版**默认使用在线 Edge TTS 晓伊与钛核 V2 滤镜。新文本需联网合成，已缓存的语音可复用。在线合成不可用时尝试 Windows SAPI5。
- **离线合成**　仅完整版附带北辰和低电音引擎，请保留 Beichen 和 SoftVoice 文件夹。首次合成需要等待。
- **可选对话**需要自行配置 DeepSeek 或兼容接口。基础播报无需 API Key。使用在线服务时，相关文本会发送给服务商。
- **玩家指令**可触发支持的游戏动作，部分操作使用系统模拟按键。请先核对按键绑定。

## English

**Chinese voice callouts for Star Citizen 5.0** · Windows x64

VerseCopilot is a free, open-source, non-commercial community project. It is unofficial and independent of Cloud Imperium Games. You remain in control of the ship. It does not automate combat, firing or countermeasures.

**New in v0.2.0** · Mobile dashboard, StarBox bridge, ship checks and attitude display. Full adds two offline Mandarin voices.

1. Download **VerseCopilot-v0.2.0-win64.zip** or **VerseCopilot-v0.2.0-win64-Full.zip** from [Releases](https://github.com/fuchunqing/VerseCopilot/releases/tag/v0.2.0), extract the entire archive and launch `VerseCopilot.exe`.
2. Try **Mock** for a preview. For **Live**, enable Telemetry under Settings → Comms, then paste the passphrase into the bridge dashboard. The default port is `2942`.
3. Hold `V` to ask a question and release to submit. Local recognition may download a model on first use. Review key bindings before using pilot commands. Some commands send simulated keystrokes.

Hear approach warnings, altitude callouts, environmental briefings, shield status and mission updates. Check estimated jump time and return fuel before departure. Estimates depend on telemetry and ship configuration.

The interface and built-in callouts are primarily Chinese. Selecting a different voice does not translate the text. Edge TTS sends text online and caches speech locally. Windows SAPI5 provides a fallback. Optional AI chat requires your own API key. Only Full bundles the two additional offline voices. Keep your keys and configuration private.

[Detailed release notes](https://github.com/fuchunqing/VerseCopilot/releases/tag/v0.2.0) · [Changelog](CHANGELOG.md)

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
powershell -ExecutionPolicy Bypass -File build\build_exe.ps1 -Version 0.2.0
```

- `releases/VerseCopilot-v0.2.0-win64.zip` — 对外发布包 · Public build
- `personal/` — 自用目录，请勿分享 · Private installation

## 后续计划 · Roadmap

计划探索可配置的语音合成接口和中英文播报包。具体功能与时间尚未确定。

Configurable speech providers and bilingual callout packs are under consideration for a future release.

## 自愿赞赏 · Support

如果这些播报让你的飞行更轻松，欢迎请作者喝杯咖啡。赞赏完全自愿，所有功能免费开放。

If the callouts help on your flights, you’re welcome to buy the developer a coffee. Donations are optional and unlock no extra features.

| 微信支付 · WeChat Pay | 支付宝 · Alipay |
| :---: | :---: |
| <img src="docs/donate/wechat.png" width="200" alt="微信赞赏二维码"> | <img src="docs/donate/alipay.png" width="200" alt="支付宝赞赏二维码"> |
