# VerseCopilot v0.1.2 · 进近减速提醒与加压空间播报

**2026-12-21** · Star Citizen 5.0 · Windows x64 · [English](#english)

[下载免安装版](https://github.com/fuchunqing/VerseCopilot/releases/tag/v0.1.2) · [项目主页](https://github.com/fuchunqing/VerseCopilot) · [更新历史](https://github.com/fuchunqing/VerseCopilot/blob/v0.1.2/CHANGELOG.md)

> 非官方、非商业的独立社区开源工具，与 Cloud Imperium Games（CIG）无隶属关系。飞行由玩家操作，不提供自动开火或自动释放反制弹药等战斗自动化功能。

## 中文更新公告

**“当前空速偏高，已进入建议减速距离，请提前减速进近。”**

v0.1.2 新增进近减速提醒，也修正了步行进出加压区域时的播报。下面同时列出自上次公开版 v0.1.0 以来的主要变化。

### 本版新增

- **提前减速**　SCM 和 NAV 模式下，速度达到 80 m/s、下降率达到 12 m/s、高度大于 120 米且不超过预计刹停距离的 2.2 倍时，可触发语音提醒。量子跃迁途中不触发，紧急近地警报优先。提示只提供信息，减速由玩家操作。
- **进出加压空间**　步行进入封闭区域时，播报室温与呼吸环境。离开加压区域时，播报外部环境。经过空间站气闸时也能听到对应提示。

### 自 v0.1.0 以来的主要变化

#### 01　进近与着陆

- 近地预警会结合当地重力、下降速度和预计撞地时间，提示下降过快、立即拉起、起飞后下沉或低空未放起落架。
- 可配置分级高度播报。公开版配置预设为 100、50、30、20、10、5、2 米。近地警报与安全接地提示使用独立音效通道。

#### 02　量子航线与燃料

- 锁定目标后，起跳前即可估算距离、耗时、燃料消耗和抵达后的余量。若预计不足以返程，会建议在目的地补油。
- 支持 Stanton、Pyro、Nyx 星图，内置 22 款量子引擎和 50 条飞船默认配置。改装后可手动选择引擎，完整跃迁记录用于校准油耗。
- 跃迁与导航模式下减少因引擎暂停产生的误报。估算结果会随载具配置和遥测质量变化。

#### 03　登离舰与环境

- 结合气压与温度判断舱内、室内或室外，过滤离座瞬间的旧读数。
- 登舰时播报维生状态和内外温差。离舰时提示位置、温度、重力、气压（kPa）、可呼吸性及毒性或辐射风险。
- 舱温达到 **45 °C** 时提示异常高温。请结合游戏仪表判断是否起火。

#### 04　通电自检与飞行预测

- 通电后等待约 2.5 秒，再播报武器组就绪情况和诱饵弹、噪声干扰弹库存，减少初始化误报。
- 高重力起飞时提示 VTOL，爬升时提醒即将脱离大气层。按住说话键可查询刹停距离。
- 增加过载累积、氢燃料续航、饥饿与水分余量、护盾各面预计击穿时间及承伤面建议。

#### 05　语音与音效

- 可选择钛核 V2、战术无线电等滤镜或关闭滤镜，使用原声。应用图标更新。
- **仅限另装 SoftVoice 的用户**　低电音 V2 可复用语音进程，空闲时预生成并备份 83 条固定提示。优化了数字与英文读法，并限制运算线程。缓存未命中时仍需合成。
- 公共 ZIP 不含 SoftVoice、参考音频、个人模型或语音缓存。基础播报不需要 DeepSeek API Key。

### 安装与升级

下载 **VerseCopilot-v0.1.2-win64.zip**，解压后启动 `VerseCopilot.exe`。升级前先备份配置，建议解压到新目录。可先用 Mock 试听，再通过游戏内 Telemetry 口令连接 Live。口令与 API Key 请勿公开。

## English

**Approach braking and pressure transitions** · [Download for Windows x64](https://github.com/fuchunqing/VerseCopilot/releases/tag/v0.1.2)

VerseCopilot is an unofficial, non-commercial, open-source community project independent of Cloud Imperium Games. The pilot controls the ship. Combat, weapon fire and countermeasures are never automated.

**New in v0.1.2** · In SCM and NAV, a braking cue can sound when speed reaches 80 m/s, descent reaches 12 m/s and altitude is above 120 m but within 2.2 times the estimated stopping distance. Urgent terrain warnings take priority. The cue is suppressed during quantum travel. You control the brakes.

On foot, entering a pressurized area now triggers an indoor temperature and air report. Leaving it triggers an outdoor briefing.

### Highlights since the last public release (v0.1.0)

1. **Approach and landing.** Gravity-aware warnings cover excessive descent, pull-up, altitude loss after takeoff and low flight with gear up. Default callouts are at 100, 50, 30, 20, 10, 5 and 2 metres. Terrain and touchdown cues use a separate audio channel.
2. **Quantum travel.** Check distance, travel time, burn and return fuel before jumping. The estimator covers Stanton, Pyro and Nyx with 22 drives and 50 ship presets. Select a custom drive after upgrades. Completed jumps help calibrate fuel use. Navigation and jump transitions trigger fewer false engine warnings.
3. **Cabin and EVA.** Boarding reports cover life support and temperature differences. Exit reports include location, gravity, temperature, pressure in kPa, breathability, toxicity and radiation. Cabin temperatures of **45 °C or above** trigger a heat warning. Check the instruments to confirm a fire.
4. **Ship and crew.** Weapon group readiness and countermeasure stock are checked about 2.5 seconds after power-up. New advisories cover high-gravity VTOL, atmospheric exit, braking distance, G-load, hydrogen endurance, hunger, hydration and shield breach estimates.
5. **Audio.** Choose Titan V2, tactical radio or unfiltered speech. A new app icon is included. Separately installed SoftVoice engines can reuse a worker, pre-render and back up 83 fixed prompts, and pronounce numbers and English terms in Chinese. Uncached speech still takes time to generate.

**Upgrade** · Back up your settings and extract the ZIP into a new folder. Run `VerseCopilot.exe` and try Mock before connecting to Live. The default callouts are Chinese. Basic alerts require no DeepSeek key. The optional SoftVoice engine, reference recordings, personal voice models and caches are excluded.

## 自愿赞赏 · Support

如果这些播报让你的飞行更轻松，欢迎请作者喝杯咖啡。赞赏完全自愿，所有功能免费开放。

If the callouts help on your flights, you’re welcome to buy the developer a coffee. Donations are optional and unlock no extra features.

| 微信支付 · WeChat Pay | 支付宝 · Alipay |
| :---: | :---: |
| <img src="https://raw.githubusercontent.com/fuchunqing/VerseCopilot/v0.1.2/docs/donate/wechat.png" width="200" alt="微信赞赏二维码"> | <img src="https://raw.githubusercontent.com/fuchunqing/VerseCopilot/v0.1.2/docs/donate/alipay.png" width="200" alt="支付宝赞赏二维码"> |
