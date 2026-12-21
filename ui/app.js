(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  let currentConfig = null;
  let saveTimer = null;
  let pollTimer = null;

  function getApi() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
  }

  function setSaveStatus(text, isSaving = false) {
    const el = $("save-indicator");
    if (!el) return;
    el.textContent = text;
    el.style.color = isSaving ? "#ffb454" : "#7df5c9";
  }

  const ALERT_SWITCH_MAP = [
    ["cfg-v-landing", "enable_landing_callouts", "cfg-en-landing"],
    ["cfg-v-braking", "enable_braking_alerts", null],
    ["cfg-v-shield", "enable_shield_alerts", "cfg-en-shield"],
    ["cfg-v-fuel", "enable_fuel_alerts", "cfg-en-fuel"],
    ["cfg-v-quantum", "enable_quantum_alerts", null],
    ["cfg-v-warnlights", "enable_warning_lights", "cfg-en-warnlights"],
    ["cfg-v-vitals", "enable_vitals_alerts", "cfg-en-vitals"],
    ["cfg-v-cm", "enable_countermeasure_alerts", "cfg-en-cm"],
    ["cfg-v-cabin", "enable_cabin_env_alerts", null],
    ["cfg-v-weapon", "enable_weapon_self_check", null],
    ["cfg-v-contract", "enable_contract_alerts", null],
    ["cfg-v-shipstate", "enable_ship_state_alerts", null],
    ["cfg-v-egg", "enable_traffic_easter_egg", null],
    ["cfg-v-gearcheck", "enable_gear_check", null],
  ];

  const SYNCED_CHECKBOX_PAIRS = [
    ["cfg-tts-mute", "cfg-master-mute"],
    ["cfg-sfx-enabled", "cfg-master-sfx"],
    ["cfg-en-landing", "cfg-v-landing"],
    ["cfg-en-shield", "cfg-v-shield"],
    ["cfg-en-fuel", "cfg-v-fuel"],
    ["cfg-en-vitals", "cfg-v-vitals"],
    ["cfg-en-warnlights", "cfg-v-warnlights"],
    ["cfg-en-cm", "cfg-v-cm"],
  ];

  function setupTabs() {
    const buttons = document.querySelectorAll(".mg-nav-btn");
    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        buttons.forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".mg-tab").forEach((sec) => {
          sec.classList.toggle("active", sec.id === `tab-${target}`);
        });
      });
    });

    document.querySelectorAll("[data-toggle-pw]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const input = $(btn.dataset.togglePw);
        if (!input) return;
        const hidden = input.type === "password";
        input.type = hidden ? "text" : "password";
        btn.textContent = hidden ? "隐藏" : "显示";
      });
    });
  }

  function populateConfig(cfg) {
    currentConfig = JSON.parse(JSON.stringify(cfg));
    const th = cfg.alert_thresholds || {};
    const tts = cfg.tts || {};
    const ctrl = cfg.controls || {};
    const pips = ctrl.power_pips_hotkeys || {};
    const mb = cfg.mobile_bridge || {};
    const al = cfg.auto_landing || {};

    $("cfg-host").value = cfg.telemetry_host || "127.0.0.1";
    $("cfg-port").value = cfg.telemetry_port || 2942;
    $("cfg-passphrase").value = cfg.passphrase || "";

    ALERT_SWITCH_MAP.forEach(([vId, key, tab2Id]) => {
      const enabled = th[key] !== false;
      if ($(vId)) $(vId).checked = enabled;
      if (tab2Id && $(tab2Id)) $(tab2Id).checked = enabled;
    });

    const nodes = Array.isArray(th.landing_callouts_m) ? th.landing_callouts_m : [100, 50, 30, 20, 10, 5, 2];
    $("cfg-landing-nodes").value = nodes.join(", ");

    setSlider("cfg-shield-low", "lbl-shield-low", th.shield_low_pct ?? 35, "%");
    setSlider("cfg-shield-crit", "lbl-shield-crit", th.shield_critical_pct ?? 15, "%");
    setSlider("cfg-h2-low", "lbl-h2-low", th.hydrogen_fuel_low_pct ?? 25, "%");
    setSlider("cfg-qt-low", "lbl-qt-low", th.quantum_fuel_low_pct ?? 20, "%");
    setSlider("cfg-health-low", "lbl-health-low", th.health_low_pct ?? 50, "%");
    setSlider("cfg-cm-low", "lbl-cm-low", th.countermeasure_low_count ?? 2, " 发");
    setSlider("cfg-cooldown", "lbl-cooldown", th.cooldown_seconds ?? 8.0, " 秒");
    setSlider("cfg-fast-ms", "lbl-fast-ms", th.fast_refresh_ms ?? 100, " ms");
    setSlider("cfg-slow-ms", "lbl-slow-ms", th.slow_refresh_ms ?? 800, " ms");
    if ($("cfg-v-egg-every") && $("cfg-v-egg-first")) {
      const everySeat = th.easter_egg_every_seat !== false;
      $("cfg-v-egg-every").checked = everySeat;
      $("cfg-v-egg-first").checked = !everySeat;
    }
    if ($("cfg-v-gear-every") && $("cfg-v-gear-first")) {
      const gearEvery = Boolean(th.gear_check_every_seat);
      $("cfg-v-gear-every").checked = gearEvery;
      $("cfg-v-gear-first").checked = !gearEvery;
    }
    if ($("cfg-urgent-hp")) $("cfg-urgent-hp").checked = th.urgent_health_interrupt !== false;
    if ($("cfg-suit-mode")) $("cfg-suit-mode").value = th.suit_mode || "flight_suit";
    if ($("cfg-rwr-style")) $("cfg-rwr-style").value = th.rwr_style || "sc_copilot";
    if ($("cfg-qt-drive")) $("cfg-qt-drive").value = th.quantum_drive || "auto";

    $("cfg-ds-key").value = cfg.deepseek_api_key || "";
    const dsUrl = cfg.deepseek_base_url || "https://api.deepseek.com";
    $("cfg-ds-url").value = dsUrl;
    $("cfg-ds-model").value = cfg.deepseek_model || "deepseek-chat";
    if ($("cfg-ai-provider")) {
      const u = dsUrl.toLowerCase();
      $("cfg-ai-provider").value = u.includes("deepseek")
        ? "deepseek"
        : u.includes("openai.com")
          ? "openai"
          : u.includes("generativelanguage.googleapis.com")
            ? "gemini"
            : "custom";
    }
    $("cfg-offline-fallback").checked = cfg.offline_fallback !== false;
    $("cfg-persona").value = cfg.persona_prompt || "";

    const ttsEngine = tts.engine || "edge_tts";
    const ttsVoice = tts.voice_name || "zh-CN-XiaoyiNeural";
    const voiceSel = $("cfg-tts-voice");
    if (voiceSel) {
      const val = ttsEngine === "custom_voice"
        ? `custom_voice|${ttsVoice}`
        : ttsEngine === "beichen_1978_v2"
          ? "beichen_1978_v2|beichen_1978_v2"
          : ttsEngine === "soft_v2"
            ? "soft_v2|soft_v2"
            : ttsEngine === "sapi5"
              ? "sapi5|sapi5"
              : `edge_tts|${ttsVoice}`;
      voiceSel.value = [...voiceSel.options].some((o) => o.value === val) ? val : "edge_tts|zh-CN-XiaoyiNeural";
    }
    if ($("cfg-tts-fx")) $("cfg-tts-fx").value = tts.voice_fx || "titan_v2";
    setSlider("cfg-tts-rate", "lbl-tts-rate", tts.voice_rate ?? 190, "");
    setSlider("cfg-tts-vol", "lbl-tts-vol", Math.round((tts.voice_volume ?? 0.9) * 100), "%");
    const sfxEnabled = tts.sfx_enabled !== false;
    const ttsMuted = Boolean(tts.mute);
    if ($("cfg-sfx-enabled")) $("cfg-sfx-enabled").checked = sfxEnabled;
    if ($("cfg-master-sfx")) $("cfg-master-sfx").checked = sfxEnabled;
    if ($("cfg-rwr-sfx-pack")) $("cfg-rwr-sfx-pack").value = tts.rwr_sfx_pack || "modern_digital";
    setSlider("cfg-sfx-vol", "lbl-sfx-vol", Math.round((tts.sfx_volume ?? 0.7) * 100), "%");
    $("cfg-tts-mute").checked = ttsMuted;
    if ($("cfg-master-mute")) $("cfg-master-mute").checked = ttsMuted;

    if ($("cfg-mobile-enabled")) $("cfg-mobile-enabled").checked = mb.enabled !== false;
    if ($("cfg-mobile-port")) $("cfg-mobile-port").value = mb.port || 8787;

    if ($("cfg-al-enabled")) $("cfg-al-enabled").checked = al.enabled !== false;
    if ($("cfg-al-engoff")) $("cfg-al-engoff").checked = al.auto_engine_off !== false;
    setSlider("cfg-al-alt", "lbl-al-alt", al.gear_deploy_alt_m ?? 80, " m");

    const wakeMode = ctrl.wake_mode || (ctrl.ptt_enabled === false ? "off" : "ptt");
    if ($("cfg-wake-mode")) $("cfg-wake-mode").value = wakeMode;
    if ($("cfg-wake-words")) $("cfg-wake-words").value = ctrl.wake_words || "北辰, 副驾, 领航员, Jarvis";
    if ($("row-wake-words")) $("row-wake-words").style.opacity = wakeMode === "wakeword" ? "1" : "0.55";
    $("cfg-ptt").value = ctrl.ptt_hotkey || "V";
    if ($("cfg-ui-lang")) $("cfg-ui-lang").value = ctrl.ui_language || "zh";
    if ($("cfg-rec-lang")) $("cfg-rec-lang").value = ctrl.recognition_language || "zh";
    applyUiLanguage(ctrl.ui_language || "zh");
    if ($("cfg-whisper-model")) $("cfg-whisper-model").value = ctrl.whisper_model || "base";
    if ($("cfg-mic-device")) $("cfg-mic-device").value = ctrl.mic_device != null ? String(ctrl.mic_device) : "";
    $("cfg-pip-wpn").value = pips.weapons_inc || "F5";
    $("cfg-pip-thr").value = pips.thrusters_inc || "F6";
    $("cfg-pip-shd").value = pips.shields_inc || "F7";
    $("cfg-pip-rst").value = pips.reset_balance || "F8";
    $("cfg-pip-wpn-max").value = pips.weapons_max || "Shift+F5";
    $("cfg-pip-thr-max").value = pips.thrusters_max || "Shift+F6";
    $("cfg-pip-shd-max").value = pips.shields_max || "Shift+F7";
  }

  function setSlider(inputId, labelId, val, suffix) {
    const el = $(inputId);
    const lbl = $(labelId);
    if (el) el.value = val;
    if (lbl) lbl.textContent = `${val}${suffix}`;
  }

  function collectConfig() {
    const rawNodes = ($("cfg-landing-nodes").value || "")
      .split(/[,，\s]+/)
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isFinite(n) && n > 0)
      .sort((a, b) => b - a);

    return {
      ...(currentConfig || {}),
      telemetry_host: $("cfg-host").value.trim() || "127.0.0.1",
      telemetry_port: Math.max(1, Math.min(65535, Number($("cfg-port").value) || 2942)),
      passphrase: $("cfg-passphrase").value,
      deepseek_api_key: $("cfg-ds-key").value.trim(),
      deepseek_base_url: $("cfg-ds-url").value.trim() || "https://api.deepseek.com",
      deepseek_model: $("cfg-ds-model").value.trim() || "deepseek-chat",
      offline_fallback: $("cfg-offline-fallback").checked,
      persona_prompt: $("cfg-persona").value,
      tts: {
        ...(currentConfig?.tts || {}),
        engine: ($("cfg-tts-voice")?.value || "edge_tts|zh-CN-XiaoyiNeural").split("|")[0],
        voice_name: ($("cfg-tts-voice")?.value || "edge_tts|zh-CN-XiaoyiNeural").split("|")[1] || "zh-CN-XiaoyiNeural",
        voice_fx: $("cfg-tts-fx")?.value || "titan_v2",
        voice_rate: Number($("cfg-tts-rate").value) || 190,
        voice_volume: Number($("cfg-tts-vol").value) / 100.0,
        sfx_enabled: $("cfg-sfx-enabled") ? $("cfg-sfx-enabled").checked : true,
        sfx_volume: $("cfg-sfx-vol") ? Number($("cfg-sfx-vol").value) / 100.0 : 0.7,
        rwr_sfx_pack: $("cfg-rwr-sfx-pack")?.value || "modern_digital",
        mute: $("cfg-tts-mute").checked,
      },
      alert_thresholds: {
        ...(currentConfig?.alert_thresholds || {}),
        landing_callouts_m: rawNodes.length ? rawNodes : [100, 50, 30, 20, 10, 5, 2],
        shield_low_pct: Number($("cfg-shield-low").value),
        shield_critical_pct: Number($("cfg-shield-crit").value),
        hydrogen_fuel_low_pct: Number($("cfg-h2-low").value),
        quantum_fuel_low_pct: Number($("cfg-qt-low").value),
        health_low_pct: Number($("cfg-health-low").value),
        countermeasure_low_count: Number($("cfg-cm-low").value),
        cooldown_seconds: Number($("cfg-cooldown").value),
        fast_refresh_ms: Number($("cfg-fast-ms")?.value || 100),
        slow_refresh_ms: Number($("cfg-slow-ms")?.value || 800),
        urgent_health_interrupt: $("cfg-urgent-hp") ? $("cfg-urgent-hp").checked : true,
        suit_mode: $("cfg-suit-mode")?.value || "flight_suit",
        rwr_style: $("cfg-rwr-style")?.value || "sc_copilot",
        quantum_drive: $("cfg-qt-drive")?.value || "auto",
        enable_landing_callouts: $("cfg-v-landing") ? $("cfg-v-landing").checked : $("cfg-en-landing").checked,
        enable_braking_alerts: $("cfg-v-braking") ? $("cfg-v-braking").checked : true,
        enable_shield_alerts: $("cfg-v-shield") ? $("cfg-v-shield").checked : $("cfg-en-shield").checked,
        enable_fuel_alerts: $("cfg-v-fuel") ? $("cfg-v-fuel").checked : $("cfg-en-fuel").checked,
        enable_quantum_alerts: $("cfg-v-quantum") ? $("cfg-v-quantum").checked : true,
        enable_warning_lights: $("cfg-v-warnlights") ? $("cfg-v-warnlights").checked : $("cfg-en-warnlights").checked,
        enable_vitals_alerts: $("cfg-v-vitals") ? $("cfg-v-vitals").checked : $("cfg-en-vitals").checked,
        enable_countermeasure_alerts: $("cfg-v-cm") ? $("cfg-v-cm").checked : $("cfg-en-cm").checked,
        enable_cabin_env_alerts: $("cfg-v-cabin") ? $("cfg-v-cabin").checked : true,
        enable_weapon_self_check: $("cfg-v-weapon") ? $("cfg-v-weapon").checked : true,
        enable_contract_alerts: $("cfg-v-contract") ? $("cfg-v-contract").checked : true,
        enable_ship_state_alerts: $("cfg-v-shipstate") ? $("cfg-v-shipstate").checked : true,
        enable_traffic_easter_egg: $("cfg-v-egg") ? $("cfg-v-egg").checked : true,
        easter_egg_every_seat: $("cfg-v-egg-every") ? $("cfg-v-egg-every").checked : true,
        enable_gear_check: $("cfg-v-gearcheck") ? $("cfg-v-gearcheck").checked : true,
        gear_check_every_seat: $("cfg-v-gear-every") ? $("cfg-v-gear-every").checked : false,
      },
      mobile_bridge: {
        ...(currentConfig?.mobile_bridge || {}),
        enabled: $("cfg-mobile-enabled") ? $("cfg-mobile-enabled").checked : true,
        port: Math.max(1024, Math.min(65535, Number($("cfg-mobile-port")?.value) || 8787)),
      },
      auto_landing: {
        ...(currentConfig?.auto_landing || {}),
        enabled: $("cfg-al-enabled") ? $("cfg-al-enabled").checked : true,
        gear_deploy_alt_m: Math.max(50, Math.min(150, Number($("cfg-al-alt")?.value) || 80)),
        auto_engine_off: $("cfg-al-engoff") ? $("cfg-al-engoff").checked : true,
      },
      controls: {
        ...(currentConfig?.controls || {}),
        wake_mode: $("cfg-wake-mode")?.value || "ptt",
        wake_words: ($("cfg-wake-words")?.value || "").trim() || "北辰, 副驾, 领航员, Jarvis",
        ptt_enabled: ($("cfg-wake-mode")?.value || "ptt") !== "off",
        ptt_hotkey: $("cfg-ptt").value.trim() || "V",
        ui_language: $("cfg-ui-lang")?.value || "zh",
        recognition_language: $("cfg-rec-lang")?.value || "zh",
        whisper_model: $("cfg-whisper-model")?.value || "base",
        mic_device: $("cfg-mic-device")?.value === "" ? null : Number($("cfg-mic-device")?.value),
        power_pips_hotkeys: {
          weapons_inc: $("cfg-pip-wpn").value.trim() || "F5",
          thrusters_inc: $("cfg-pip-thr").value.trim() || "F6",
          shields_inc: $("cfg-pip-shd").value.trim() || "F7",
          reset_balance: $("cfg-pip-rst").value.trim() || "F8",
          weapons_max: $("cfg-pip-wpn-max").value.trim() || "Shift+F5",
          thrusters_max: $("cfg-pip-thr-max").value.trim() || "Shift+F6",
          shields_max: $("cfg-pip-shd-max").value.trim() || "Shift+F7",
        },
      },
    };
  }

  function scheduleSave() {
    setSaveStatus("正在保存...", true);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(async () => {
      const api = getApi();
      const next = collectConfig();
      currentConfig = next;
      if (!api) {
        setSaveStatus("预览模式");
        return;
      }
      try {
        await api.save_config(next);
        setSaveStatus("配置已同步");
        if (api.get_mobile_bridge_info) {
          const mbInfo = await api.get_mobile_bridge_info();
          if (mbInfo) renderMobileBridge(mbInfo);
        }
      } catch (_err) {
        setSaveStatus("保存失败", true);
      }
    }, 260);
  }

  function bindConfigInputs() {
    const sliderPairs = [
      ["cfg-shield-low", "lbl-shield-low", "%"],
      ["cfg-shield-crit", "lbl-shield-crit", "%"],
      ["cfg-h2-low", "lbl-h2-low", "%"],
      ["cfg-qt-low", "lbl-qt-low", "%"],
      ["cfg-health-low", "lbl-health-low", "%"],
      ["cfg-cm-low", "lbl-cm-low", " 发"],
      ["cfg-cooldown", "lbl-cooldown", " 秒"],
      ["cfg-fast-ms", "lbl-fast-ms", " ms"],
      ["cfg-slow-ms", "lbl-slow-ms", " ms"],
      ["cfg-tts-rate", "lbl-tts-rate", ""],
      ["cfg-tts-vol", "lbl-tts-vol", "%"],
      ["cfg-sfx-vol", "lbl-sfx-vol", "%"],
      ["cfg-al-alt", "lbl-al-alt", " m"],
    ];

    sliderPairs.forEach(([id, lblId, suffix]) => {
      const el = $(id);
      if (!el) return;
      el.addEventListener("input", () => {
        $(lblId).textContent = `${el.value}${suffix}`;
        scheduleSave();
      });
    });

    const syncedIds = new Set();
    SYNCED_CHECKBOX_PAIRS.forEach(([idA, idB]) => {
      const elA = $(idA);
      const elB = $(idB);
      if (elA) syncedIds.add(idA);
      if (elB) syncedIds.add(idB);
      if (elA && elB) {
        elA.addEventListener("change", () => {
          elB.checked = elA.checked;
          scheduleSave();
        });
        elB.addEventListener("change", () => {
          elA.checked = elB.checked;
          scheduleSave();
        });
      } else if (elA) {
        elA.addEventListener("change", scheduleSave);
      } else if (elB) {
        elB.addEventListener("change", scheduleSave);
      }
    });

    const directIds = [
      "cfg-host", "cfg-port", "cfg-passphrase",
      "cfg-en-landing", "cfg-en-shield", "cfg-en-fuel", "cfg-en-vitals", "cfg-en-warnlights", "cfg-en-cm",
      "cfg-v-landing", "cfg-v-braking", "cfg-v-shield", "cfg-v-fuel", "cfg-v-quantum", "cfg-v-warnlights",
      "cfg-v-vitals", "cfg-v-cm", "cfg-v-cabin", "cfg-v-weapon", "cfg-v-contract", "cfg-v-shipstate", "cfg-v-egg", "cfg-v-egg-first", "cfg-v-egg-every", "cfg-v-gearcheck", "cfg-v-gear-first", "cfg-v-gear-every",
      "cfg-master-mute", "cfg-master-sfx", "cfg-mobile-enabled", "cfg-mobile-port",
      "cfg-al-enabled", "cfg-al-engoff", "cfg-ui-lang", "cfg-rec-lang",
      "cfg-urgent-hp", "cfg-suit-mode", "cfg-rwr-style", "cfg-qt-drive",
      "cfg-landing-nodes", "cfg-ds-key", "cfg-ds-url", "cfg-ds-model", "cfg-offline-fallback",
      "cfg-persona", "cfg-tts-voice", "cfg-tts-fx", "cfg-tts-mute", "cfg-sfx-enabled", "cfg-rwr-sfx-pack",
      "cfg-wake-mode", "cfg-wake-words", "cfg-ptt", "cfg-whisper-model", "cfg-mic-device",
      "cfg-pip-wpn", "cfg-pip-thr", "cfg-pip-shd", "cfg-pip-rst",
      "cfg-pip-wpn-max", "cfg-pip-thr-max", "cfg-pip-shd-max",
    ];

    directIds.forEach((id) => {
      if (syncedIds.has(id)) return;
      const el = $(id);
      if (!el) return;
      const evt = el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input";
      el.addEventListener(evt, scheduleSave);
    });
  }

  function shieldClass(val) {
    const low = Number($("cfg-shield-low")?.value || 35);
    const crit = Number($("cfg-shield-crit")?.value || 15);
    if (val <= crit) return "crit";
    if (val <= low) return "warn";
    return "";
  }

  let lastSlowRenderAt = 0;

  const SHIP_THEMES = [
    { re: /drake|德雷克|cutlass|弯刀|corsair|海盗船|vulture|秃鹫|caterpillar|卡特彼勒|buccaneer|海盗|cutter|切割者|herald/i, name: "DRAKE", mint: "#ffba5a", mint2: "#e88d2a", rgb: "255, 186, 90" },
    { re: /origin|起源|300i|315p|325a|350r|400i|600i|890|100i|125a|135c|m50/i, name: "ORIGIN", mint: "#82d8ff", mint2: "#38aef2", rgb: "130, 216, 255" },
    { re: /crusader|十字军|hercules|大力神|c2|m2|a2|mercury|水星|ares|战神|spirit|战灵|c1|a1|e1|intrepid/i, name: "CRUSADER", mint: "#74b9ff", mint2: "#3b82f6", rgb: "116, 185, 255" },
    { re: /rsi|罗伯茨|constellation|星座|polaris|北极星|aurora|极光|mantis|螳螂|scorpius|天蝎|zeus|宙斯|apollo|perseus/i, name: "RSI", mint: "#6ee7f5", mint2: "#28bdd4", rgb: "110, 231, 245" },
    { re: /anvil|铁砧|hornet|大黄蜂|arrow|箭矢|carrack|克拉克|pisces|双鱼|c8|valkyrie|女武神|terrapin|水龟|hawk|猎鹰|gladiator|f8c|paladin/i, name: "ANVIL", mint: "#6bf0a8", mint2: "#28c776", rgb: "107, 240, 168" },
    { re: /aegis|圣盾|gladius|短剑|avenger|复仇者|vanguard|先锋|sabre|军刀|eclipse|日蚀|retaliator|报复|redeemer|救赎|reclaimer|回收|hammerhead|锤头|idris/i, name: "AEGIS", mint: "#7df5c9", mint2: "#38dfae", rgb: "125, 245, 201" },
    { re: /misc|mirai|麦斯|未来|freelancer|自由枪骑兵|prospector|探矿|starfarer|星际远航|hull|货船|fury|怒火|pulse|guardian|守卫/i, name: "MISC", mint: "#ffd166", mint2: "#e6a829", rgb: "255, 209, 102" },
    { re: /kruger|克鲁格|merlin|梅林|archimedes|阿基米德|p-52|p-72|l-22|alpha wolf|头狼/i, name: "KRUGER", mint: "#8ef5e4", mint2: "#42d4be", rgb: "142, 245, 228" },
    { re: /argo|阿尔戈|raft|mole|鼹鼠|srv|mpuv/i, name: "ARGO", mint: "#ff9f43", mint2: "#e67e22", rgb: "255, 159, 67" },
    { re: /aopoa|gatac|xi'?an|希安|syulen|khartu|san'?tok|nox/i, name: "XI'AN", mint: "#ff7b9c", mint2: "#e84870", rgb: "255, 123, 156" },
    { re: /banu|巴努|defender|防卫者|merchantman/i, name: "BANU", mint: "#a3f06c", mint2: "#6cc938", rgb: "163, 240, 108" },
    { re: /esperia|vanduul|埃斯佩里亚|范杜尔|talon|利爪|prowler|徘徊者|glaive|长刀|scythe|镰刀|blade|刀锋/i, name: "ESPERIA", mint: "#ff7070", mint2: "#e04040", rgb: "255, 112, 112" },
    { re: /consolidated|c\.?o\.?|联合外域|nomad|游牧|mustang|野马/i, name: "C.O.", mint: "#a78bfa", mint2: "#7c5dfa", rgb: "167, 139, 250" },
  ];
  let _lastShipThemeKey = "";

  function applyShipTheme(shipName) {
    const raw = String(shipName || "").trim();
    const matched = SHIP_THEMES.find((t) => t.re.test(raw)) || {
      name: "DEFAULT", mint: "#7df5c9", mint2: "#38dfae", rgb: "125, 245, 201",
    };
    if (matched.name === _lastShipThemeKey) return;
    _lastShipThemeKey = matched.name;
    const root = document.documentElement.style;
    root.setProperty("--mint", matched.mint);
    root.setProperty("--mint-2", matched.mint2);
    root.setProperty("--cyan", matched.mint);
    root.setProperty("--blue", matched.mint2);
    root.setProperty("--border", `rgba(${matched.rgb}, 0.16)`);
    root.setProperty("--border-strong", `rgba(${matched.rgb}, 0.36)`);
    root.setProperty("--glow-mint", `0 0 18px rgba(${matched.rgb}, 0.22)`);
    root.setProperty("--glow-cyan", `0 0 18px rgba(${matched.rgb}, 0.22)`);
  }

  function renderState(s) {
    if (!s || typeof s !== "object") return;
    const nowMs = performance.now();
    const slowInterval = Math.max(200, Number($("cfg-slow-ms")?.value || 800));
    const updateSlow = (nowMs - lastSlowRenderAt) >= slowInterval;
    if (updateSlow) lastSlowRenderAt = nowMs;

    const dot = $("conn-dot");
    dot.className = "dot " + (s.connected ? (s.mode === "live" ? "dot-ok" : "dot-amber") : "dot-off");
    $("conn-text").textContent = s.status_text || (s.connected ? "已连接" : "未连接");

    const pttDot = $("ptt-dot");
    const pttText = $("ptt-status-text");
    if (pttDot && pttText) {
      const p = s.ptt_status || "ready";
      const key = ($("cfg-ptt")?.value || "V").trim();
      if (p === "listening") {
        pttDot.className = "dot dot-rec";
        pttText.textContent = "🎤 正在聆听...";
      } else if (p === "transcribing") {
        pttDot.className = "dot dot-amber";
        pttText.textContent = "识别指令中...";
      } else if (p === "disabled") {
        pttDot.className = "dot dot-off";
        pttText.textContent = "语音已关";
      } else if (p === "unavailable") {
        pttDot.className = "dot dot-off";
        pttText.textContent = "麦克风不可用";
      } else {
        pttDot.className = "dot dot-cyan";
        pttText.textContent = `语音待命 (${key})`;
      }
    }
    $("backend-source-text").textContent =
      s.backend_source === "core.bridge" ? "后端: core/bridge" : "后端: UI Mock 兜底";

    $("ship-name").textContent = s.ship_name || "待机";
    applyShipTheme(s.ship_name || "");
    $("gear-tag").textContent = s.landing_gear_down ? "起落架：放下" : "起落架：收起";

    const altVal = s.altitude_m;
    $("val-alt").innerHTML = altVal == null ? `-- <small>m</small>` : `${Number(altVal).toFixed(1)} <small>m</small>`;
    $("val-spd").innerHTML = `${Number(s.speed_mps || 0).toFixed(1)} <small>m/s</small>`;

    // Attitude Gyroscope & Compass Rose update
    const compassEl = $("gyro-compass-ring");
    const pitchGroup = $("gyro-pitch-group");
    const hdgTag = $("gyro-hdg-tag");
    const pitchVal = $("gyro-pitch-val");
    const gyroG = $("gyro-g-val");
    const gyroBrake = $("gyro-brake-val");
    const hLine = $("gyro-horizon-line");
    const reticle = $("gyro-reticle");
    if (compassEl && pitchGroup) {
      const hdgNum = s.heading_deg != null && Number.isFinite(Number(s.heading_deg)) ? Number(s.heading_deg) : null;
      if (hdgNum != null) {
        compassEl.setAttribute("transform", `rotate(${(-hdgNum).toFixed(1)} 110 110)`);
        const dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
        const dirTxt = dirs[Math.round(((hdgNum % 360) + 360) % 360 / 45) % 8];
        if (hdgTag) hdgTag.textContent = `HDG ${Math.round(hdgNum)}° ${dirTxt}`;
      } else if (hdgTag) {
        hdgTag.textContent = "HDG ---°";
      }
      const vsiNum = s.vertical_speed_mps != null ? Number(s.vertical_speed_mps) : 0;
      const spdNum = s.speed_mps != null ? Number(s.speed_mps) : 0;
      const eff = Math.max(spdNum, Math.abs(vsiNum));
      const pitchDeg = eff > 0.8 ? (Math.asin(Math.max(-1, Math.min(1, vsiNum / eff))) * 180) / Math.PI : 0;
      const dy = Math.max(-48, Math.min(48, pitchDeg * 1.2));
      pitchGroup.setAttribute("transform", `translate(0 ${dy.toFixed(1)})`);
      if (pitchVal) {
        const pSign = pitchDeg > 0.2 ? "+" : "";
        pitchVal.textContent = `${pSign}${pitchDeg.toFixed(1)}°`;
        pitchVal.style.color = pitchDeg <= -25 || s.impact_risk === "pull_up" ? "#ff6666" : "";
      }
      const dangerPitch = pitchDeg <= -25 || s.impact_risk === "pull_up";
      const accentStroke = dangerPitch ? "#ff6666" : "var(--mint)";
      if (hLine) hLine.setAttribute("stroke", accentStroke);
      if (reticle) reticle.setAttribute("stroke", accentStroke);
      const gv = (s.vitals || {}).g_force;
      if (gyroG) gyroG.textContent = `${Number(gv ?? 0).toFixed(2)} G`;
      const bd = s.braking_distance_m;
      if (gyroBrake) gyroBrake.textContent = bd != null && Number.isFinite(Number(bd)) ? `${Math.round(Number(bd))} m` : "-- m";
      // Left SPD tape & Right VSI bidirectional tape
      const spdFill = $("hud-spd-fill");
      const spdValEl = $("hud-spd-val");
      const spdCap = s.master_mode === "navigation" ? 1200 : 300;
      const spdPct = Math.max(0, Math.min(100, (spdNum / spdCap) * 100));
      if (spdFill) spdFill.style.height = `${spdPct.toFixed(1)}%`;
      if (spdValEl) spdValEl.textContent = `${Math.round(spdNum)}`;
      const vsiFill = $("hud-vsi-fill");
      const vsiValEl = $("hud-vsi-val");
      const vsiPct = Math.max(0, Math.min(50, (Math.abs(vsiNum) / 80) * 50));
      if (vsiFill) {
        if (vsiNum >= 0) {
          vsiFill.style.top = `${(50 - vsiPct).toFixed(1)}%`;
          vsiFill.style.height = `${vsiPct.toFixed(1)}%`;
          vsiFill.style.background = "var(--mint)";
        } else {
          vsiFill.style.top = "50%";
          vsiFill.style.height = `${vsiPct.toFixed(1)}%`;
          vsiFill.style.background = vsiNum <= -20 ? "#ff6666" : "#ffb454";
        }
      }
      if (vsiValEl) {
        const vs = vsiNum > 0.4 ? "+" : "";
        vsiValEl.textContent = `${vs}${Math.round(vsiNum)}`;
        vsiValEl.style.color = vsiNum <= -20 ? "#ff6666" : vsiNum < -1 ? "#ffb454" : "";
      }
    }

    const vsiEl = $("val-vsi");
    if (vsiEl) {
      const vsi = s.vertical_speed_mps;
      const dive = s.dive_angle_deg;
      const tti = s.tti_seconds;
      if (vsi == null) {
        vsiEl.textContent = "--";
        vsiEl.style.color = "";
      } else {
        const diveTxt = dive != null && vsi < -1 ? ` · 俯冲 ${dive}°` : "";
        const ttiTxt = tti != null && s.impact_risk && s.impact_risk !== "safe" ? ` · 撞地 ${tti}s` : "";
        vsiEl.textContent = `${Number(vsi).toFixed(1)} m/s${diveTxt}${ttiTxt}`;
        vsiEl.style.color = s.impact_risk === "pull_up" ? "#ff6666" : (s.impact_risk === "caution" ? "#ffb454" : "");
      }
    }
    const modeTag = $("val-mode-tag");
    if (modeTag) {
      const m = s.master_mode || "";
      modeTag.textContent = m === "navigation" ? "NAV 量子" : (m === "stealth" ? "STEALTH" : "SCM 战斗");
    }
    const hdgEl = $("val-hdg-msl");
    if (hdgEl) {
      const bits = [];
      if (s.heading_deg != null) bits.push(`HDG ${Math.round(s.heading_deg)}°`);
      if (s.sea_altitude_m != null) bits.push(`MSL ${Math.round(s.sea_altitude_m)}m`);
      const bst = s.boost && s.boost.reserves_pct != null ? Math.round(s.boost.reserves_pct) : null;
      if (bst != null) bits.push(`加力 ${bst}%`);
      hdgEl.textContent = bits.length ? bits.join(" · ") : "--";
    }
    const perfEl = $("val-perf");
    if (perfEl) {
      const p = s.perf || {};
      const pb = [];
      if (p.fps != null) pb.push(`FPS ${Math.round(p.fps)}`);
      if (p.sfps != null) pb.push(`SFPS ${Number(p.sfps).toFixed(1)}`);
      if (p.ping_ms != null) pb.push(`${Math.round(p.ping_ms)}ms`);
      if (p.shard_name) pb.push(p.shard_name);
      perfEl.textContent = pb.length ? pb.join(" · ") : "--";
    }
    const locEl = $("val-location");
    if (locEl) {
      const loc = s.location_path || s.location_name || "";
      const jur = s.jurisdiction ? ` [${s.jurisdiction}]` : "";
      const arm = s.armistice_zone ? " · 停火区" : "";
      locEl.textContent = loc ? `${loc}${jur}${arm}` : "--";
    }
    const envEl = $("val-env");
    if (envEl) {
      const env = s.environment || {};
      const bits = [];
      if (env.temperature_c != null) bits.push(`${Math.round(env.temperature_c)}°C`);
      if (env.gravity_g != null) bits.push(`${Number(env.gravity_g).toFixed(2)}G`);
      if (env.pressure_atm != null) bits.push(`${Number(env.pressure_atm).toFixed(2)}atm`);
      if (env.breathable === true) bits.push("可呼吸");
      else if (env.breathable === false) bits.push("需头盔");
      if (env.radiation != null && env.radiation > 0.1) bits.push(`辐射 ${env.radiation}`);
      envEl.textContent = bits.length ? bits.join(" · ") : "--";
    }
    const destEl = $("val-qt-dest");
    if (destEl) {
      const dest = (s.quantum_destination || "").trim();
      destEl.textContent = dest || "未锁定（游戏未上报）";
      destEl.classList.toggle("locked", Boolean(dest));
    }
    const qtDet = $("val-qt-detail");
    if (qtDet) {
      const qs = (s.quantum_state || "off").toUpperCase();
      const sp = s.quantum_spool_pct != null ? `${Math.round(s.quantum_spool_pct)}%` : "--";
      const ca = s.quantum_cal_pct != null ? `${Math.round(s.quantum_cal_pct)}%` : "--";
      const eta = s.quantum_eta_s != null && s.quantum_eta_s > 0 ? ` · ETA ${Math.round(s.quantum_eta_s)}s` : "";
      qtDet.textContent = `${qs} · 充能 ${sp} · 校准 ${ca}${eta}`;
    }

    const sh = s.shields || {};
    $("val-shield-avg").textContent = `AVG ${Math.round(sh.avg ?? 0)}%`;
    ["front", "back", "left", "right"].forEach((side) => {
      const v = Math.round(sh[side] ?? 0);
      const numEl = $(`sh-${side}`);
      if (!numEl) return;
      numEl.textContent = `${v}%`;
      const cell = numEl.closest(".shield-cell");
      cell.classList.remove("warn", "crit");
      const cls = shieldClass(v);
      if (cls) cell.classList.add(cls);
    });

    if (updateSlow) {
      const fuel = s.fuel || {};
      const h2 = Math.max(0, Math.min(100, Number(fuel.hydrogen_pct ?? 0)));
      const qt = Math.max(0, Math.min(100, Number(fuel.quantum_pct ?? 0)));
      const h2Eta = fuel.h2_eta_s != null && fuel.h2_eta_s > 0
        ? ` · 约${Math.floor(fuel.h2_eta_s / 60) > 0 ? `${Math.floor(fuel.h2_eta_s / 60)}分${Math.round(fuel.h2_eta_s % 60)}秒` : `${Math.round(fuel.h2_eta_s)}秒`}`
        : "";
      $("val-h2").textContent = `${h2.toFixed(0)}%${h2Eta}`;
      $("bar-h2").style.width = `${h2}%`;

      const uecEl = $("val-uec");
      if (uecEl) {
        uecEl.textContent = s.uec_balance != null ? `aUEC ${Number(s.uec_balance).toLocaleString()}` : "aUEC --";
      }
      const csEl = $("val-crimestat");
      if (csEl) {
        const cs = Number(s.crime_stat || 0);
        csEl.textContent = `CS ${cs}`;
        csEl.classList.toggle("cs-alert", cs > 0);
      }
      const c = s.contract;
      const cProg = $("val-contract-prog");
      const cTitle = $("val-contract-title");
      const cMeta = $("val-contract-meta");
      const cObj = $("val-contract-obj");
      if (cTitle && cObj) {
        if (c && (c.title || c.id)) {
          cTitle.textContent = c.title || c.id;
          const total = Number(c.total || 0);
          const done = Number(c.completed || 0);
          if (cProg) cProg.textContent = total > 0 ? `进度 ${done} / ${total}` : "进行中";
          const metaBits = [];
          if (c.giver) metaBits.push(`发布方：${c.giver}`);
          if (c.remaining_s != null && c.remaining_s > 0) {
            const m = Math.floor(c.remaining_s / 60);
            const sec = Math.floor(c.remaining_s % 60);
            metaBits.push(`剩余 ${m > 0 ? `${m}分${sec}秒` : `${sec}秒`}`);
          }
          if (cMeta) cMeta.textContent = metaBits.join(" · ") || "无时间限制";
          cObj.textContent = c.objective || "等待下一步任务目标…";
        } else {
          if (cProg) cProg.textContent = "未追踪";
          cTitle.textContent = "当前未追踪任何合约";
          if (cMeta) cMeta.textContent = "--";
          cObj.textContent = "在游戏 mobiGlas 中接取并追踪任务后，此处将实时显示任务目标、进度与限时倒计时。";
        }
      }
      $("bar-h2").className = "mg-progress-fill " + (h2 <= Number($("cfg-h2-low").value || 25) ? "amber" : "cyan");
      $("val-qt").textContent = `${qt.toFixed(0)}%`;
      $("bar-qt").style.width = `${qt}%`;
      $("bar-qt").className = "mg-progress-fill " + (qt <= Number($("cfg-qt-low").value || 20) ? "amber" : "blue");

      const cm = s.countermeasures || {};
      $("val-flares").textContent = String(cm.flares ?? 0);
      $("val-noise").textContent = String(cm.noise ?? 0);
    }

    const vit = s.vitals || {};
    const fmtMin = (sec) => {
      if (sec == null || sec <= 0) return "";
      const mins = Math.max(1, Math.round(sec / 60));
      return mins >= 60 ? ` · ~${Math.floor(mins / 60)}h${mins % 60}m` : ` · ~${mins}m`;
    };
    if ($("val-btemp")) $("val-btemp").textContent = vit.body_temp_c != null ? `${Number(vit.body_temp_c).toFixed(1)}°C` : "--";
    if ($("val-hunger")) $("val-hunger").textContent = vit.hunger_pct != null ? `${Math.round(vit.hunger_pct)}%${fmtMin(vit.hunger_eta_s)}` : "--";
    if ($("val-thirst")) $("val-thirst").textContent = vit.thirst_pct != null ? `${Math.round(vit.thirst_pct)}%${fmtMin(vit.thirst_eta_s)}` : "--";
    if ($("val-g")) $("val-g").textContent = `${Number(vit.g_force ?? 0).toFixed(2)} G`;

    const WARN_LABELS = {
      PWR: "电源告警", PWR_CRITICAL: "电源危急",
      WPN: "武器告警", WPN_CRITICAL: "武器危急",
      THR: "推进器告警", THR_CRITICAL: "推进器危急",
      SHLD: "护盾灯告警", SHLD_CRITICAL: "护盾灯危急",
      COOL: "冷却告警", COOL_CRITICAL: "冷却危急",
      QDRV: "量子引擎告警", QDRV_CRITICAL: "量子引擎危急",
      RADR: "雷达告警", RADR_CRITICAL: "雷达危急",
      PROX: "近地碰撞预警", PROX_CRITICAL: "严重碰撞预警",
      HIT: "机体受击", HIT_CRITICAL: "机体严重受击",
      MISL: "导弹来袭", MISL_CRITICAL: "导弹逼近危急",
      SHIELD_LOW: "护盾偏低", SHIELD_CRITICAL: "护盾濒临失效",
      SHIELD_BREACH_ETA: "护盾即将击穿",
      HULL_DAMAGED: "船体受损", HULL_CRITICAL: "船体严重受损", HULL_DESTROYED: "飞船严重损毁",
      PULL_UP: "立即拉起！", SINK_RATE: "下降过快",
      HYDROGEN_LOW: "氢燃料不足", QUANTUM_LOW: "量子燃料不足",
      HEALTH_LOW: "生命值偏低", OXYGEN_LOW: "血氧偏低",
      G_FORCE_HIGH: "高过载/黑视警告", BODY_TEMP_HIGH: "体温过高", BODY_TEMP_LOW: "体温过低",
      FLARES_LOW: "热诱弹偏低", NOISE_LOW: "噪声干扰弹偏低",
      CABIN_FIRE: "疑似舱内起火！", CABIN_COLD: "舱内失温",
      ENG_DAMAGED: "引擎受损失效", PWR_DAMAGED: "主电源受损失效",
      LIFE_SUPPORT_DAMAGED: "维生系统受损", GRAVITY_GEN_DAMAGED: "人工重力受损",
      ACTOR_DOWNED: "驾驶员倒地", LOW_ALTITUDE: "低空预警",
    };
    const CRIT_SET = new Set([
      "PULL_UP", "HULL_DESTROYED", "HULL_CRITICAL", "CABIN_FIRE",
      "G_FORCE_HIGH", "ENG_DAMAGED", "PWR_DAMAGED", "ACTOR_DOWNED",
      "SHIELD_BREACH_ETA",
    ]);
    const warnBar = $("warnings-bar");
    const warns = Array.isArray(s.warnings) ? s.warnings : [];
    if (!warns.length) {
      warnBar.innerHTML = `<span class="warn-chip ok">全系统正常 · NOMINAL</span>`;
    } else {
      warnBar.innerHTML = warns
        .map((w) => {
          const code = String(w);
          const isCrit = code.includes("CRITICAL") || CRIT_SET.has(code);
          const label = WARN_LABELS[code] || code;
          return `<span class="warn-chip ${isCrit ? "crit" : "amber"}" title="${escapeHtml(code)}">${escapeHtml(label)}</span>`;
        })
        .join("");
    }

    if (updateSlow) {
      const logEl = $("log-stream");
      const logs = Array.isArray(s.recent_logs) ? s.recent_logs : [];
      const atBottom = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 28;
      logEl.innerHTML = logs
        .map(
          (l) =>
            `<div class="log-line ${escapeHtml(l.level || "info")}">` +
            `<span class="log-ts">${escapeHtml(l.ts || "")}</span>` +
            `<span class="log-src">[${escapeHtml(l.source || "sys")}]</span>` +
            `<span class="log-msg">${escapeHtml(l.message || "")}</span>` +
            `</div>`
        )
        .join("");
      if (atBottom) logEl.scrollTop = logEl.scrollHeight;

      if (s.mobile_bridge) {
        renderMobileBridge(s.mobile_bridge);
      }
      const alPill = $("al-status-pill");
      if (alPill && s.auto_landing) {
        const st = s.auto_landing.stage || "idle";
        if (s.auto_landing.active) {
          alPill.textContent = st === "gear_deployed" ? "起落架已部署 · 等待接地" : "进近引导中";
          alPill.className = "status-pill ok";
        } else {
          alPill.textContent = "待命";
          alPill.className = "status-pill off";
        }
      }
    }

    const actionEl = $("action-list");
    const actions = Array.isArray(s.available_actions) ? s.available_actions : [];
    if (actionEl && actionEl.dataset.count !== String(actions.length)) {
      actionEl.dataset.count = String(actions.length);
      actionEl.innerHTML = actions
        .map((a) => `<button type="button" class="action-chip" data-action="${escapeHtml(a)}">${escapeHtml(a)}</button>`)
        .join("");
      actionEl.querySelectorAll(".action-chip").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const api = getApi();
          if (api) await api.trigger_action(btn.dataset.action);
        });
      });
    }
  }

  function renderMobileBridge(mb) {
    if (!mb || typeof mb !== "object") return;
    const statusEl = $("mobile-bridge-status");
    const urlsEl = $("mobile-bridge-urls");
    const codeEl = $("mobile-bridge-code");
    const clientsEl = $("mobile-bridge-clients");
    const cardBadge = $("plugin-mobile-badge");
    const cardMeta = $("plugin-mobile-meta");

    const running = Boolean(mb.running);
    const statusTargets = [statusEl, cardBadge].filter(Boolean);
    for (const el of statusTargets) {
      if (mb.error) {
        el.textContent = "异常";
        el.className = "status-pill bad";
      } else if (running) {
        el.textContent = "运行中";
        el.className = "status-pill ok";
      } else {
        el.textContent = "未启动";
        el.className = "status-pill off";
      }
    }
    if (cardMeta) {
      const cnt = Number.isFinite(Number(mb.clients)) ? Number(mb.clients) : 0;
      cardMeta.textContent = `端口 ${mb.port || 8787} · ${cnt} 台在线`;
    }

    if (urlsEl) {
      const urls = (Array.isArray(mb.urls) ? mb.urls : [mb.url])
        .map(u => typeof u === "string" ? u : u?.url)
        .filter(u => /^http:\/\/(?!127\.|0\.0\.0\.0)\d+(?:\.\d+){3}:\d+\/?$/.test(u))
        .map(u => u.replace(/\/$/, ""))
        .sort((a,b) => Number(b.startsWith("http://192.168.")) - Number(a.startsWith("http://192.168.")));
      const addr = running ? urls[0] || "" : "";
      urlsEl.dataset.primaryUrl = addr;
      urlsEl.textContent = addr ? urls.join("\n") : (_uiLang === "en" ? "No LAN address" : "尚无可用局域网地址");
      $("btn-copy-mobile-url").disabled = !addr;
    }
    const secret = $("sb-secret");
    if (secret) {
      const value = $("cfg-passphrase").value;
      if (secret.value !== value) secret.value = value;
      secret.placeholder = _uiLang === "en" ? "Set in Bridge Overview" : "请先在舰桥总览填写";
    }

    if (codeEl) {
      const code = mb.pair_code || mb.pairing_code || mb.code || "";
      codeEl.textContent = running && code ? String(code) : "------";
    }

    if (clientsEl) {
      const count = Number(mb.clients ?? mb.client_count ?? mb.connected_clients ?? 0);
      clientsEl.textContent = `${Number.isFinite(count) ? count : 0} 台`;
    }
  }

  let _uiLang = "zh";

  const UI_EN_TEXT = {
    "① 桥接地址 // BRIDGE ADDRESS": "1 · Bridge address",
    "② 遥测口令 // GAME PASSPHRASE": "2 · Game passphrase",
    "③ 配对码 // PAIRING CODE": "3 · Pairing code",
    "已连接会话 // STREAMS": "Active streams",
    "按住查看口令": "Hold to reveal",
    "与舰桥总览中的游戏口令一致": "Same as the game passphrase in Bridge Overview",
    "星盒 → 游戏连接：按上方顺序填写三项。配对码为六位数字，请勿填端口。使用同一可信局域网，VPN 需允许本地访问。手机浏览器只填地址和配对码。": "Enter these three fields in StarBox → Game connection. Use the six-digit code, not the port. Allow LAN access on trusted networks. The browser only needs the address and pairing code.",
    // Nav & Header
    "舰桥总览": "Bridge Overview",
    "播报规则": "Alert Rules",
    "AI 大脑与音色": "AI Brain & Voice",
    "控船与按键": "Controls & Keys",
    "语音与告警总控": "Voice & Alerts",
    "辅助功能": "Flight Assist",
    "语言与模型": "Language & Models",
    "插件中心": "Plugin Hub",
    "关于与合规": "About & Compliance",
    "STAR CITIZEN 5.0 // MOBIGLAS AI 语音副驾": "STAR CITIZEN 5.0 // MOBIGLAS AI VOICE CO-PILOT",
    "配置已同步": "Config Synced",
    // Card headers
    "遥测链路 // TELEMETRY LINK": "TELEMETRY LINK",
    "告警灯与体征 // WARNINGS & VITALS": "WARNINGS & VITALS",
    "飞行高度与量子导航": "ALTITUDE & QUANTUM NAV",
    "姿态陀螺仪 // ATTITUDE GYRO": "ATTITUDE GYRO",
    "四向护盾 // SHIELDS": "4-WAY SHIELDS",
    "燃料与反制余量": "FUEL & COUNTERMEASURES",
    "当前追踪任务 // ACTIVE CONTRACT": "ACTIVE CONTRACT",
    "实时播报与副驾日志流 // COMMS LOG": "COMMS LOG",
    "快通道播报规则 // FAST ALERT ENGINE": "FAST ALERT ENGINE",
    "DeepSeek 慢通道大脑 // AI BRAIN": "DEEPSEEK AI BRAIN",
    "自然中文音色 // VOICE SYNTHESIS": "VOICE SYNTHESIS",
    "副驾人设提示词 // PERSONA PROMPT": "PERSONA PROMPT",
    "语音唤醒与电源键位 // PTT & POWER PIPS": "PTT & POWER PIPS",
    "官方非战斗动作白名单 // TRIGGERABLE ACTIONS": "OFFICIAL NON-COMBAT WHITELIST",
    "语音与音效总开关 // MASTER VOICE & SFX CONTROL": "MASTER VOICE & SFX CONTROL",
    "全部分类告警独立开关 // GRANULAR ALERT SWITCHES": "GRANULAR ALERT SWITCHES",
    "辅助功能 // FLIGHT ASSIST SUITE": "FLIGHT ASSIST SUITE",
    "辅助降落 // VOICE-INITIATED AUTO-LANDING ASSIST": "VOICE-INITIATED AUTO-LANDING ASSIST",
    "识别语言与开源语音模型 // LANGUAGE & OPEN-SOURCE ASR": "LANGUAGE & OPEN-SOURCE ASR",
    "外部插件与中转站 // PLUGIN HUB & BRIDGE RELAY": "PLUGIN HUB & BRIDGE RELAY",
    "手机端遥控与星盒兼容桥接 // MOBILE MFD & STARBOX BRIDGE": "MOBILE MFD & STARBOX BRIDGE",
    "星盒 StarBox 安卓客户端 // GITHUB 实时更新与一键下载": "STARBOX ANDROID APK // GITHUB DOWNLOAD",
    "关于 VERSECOPILOT // ABOUT & COMPLIANCE": "ABOUT VERSECOPILOT & COMPLIANCE",
    // Buttons & tags
    "连接实盘 (Live)": "Connect Live",
    "启动模拟 (Mock)": "Start Mock",
    "断开": "Disconnect",
    "热接入后端": "Rebind Backend",
    "测试播报": "Test TTS",
    "🎤 按住说话": "🎤 Hold to Talk",
    "发送指令": "Send",
    "测试连通": "Test API",
    "试听当前音色": "Preview Voice",
    "试听近地警报": "Test GPWS",
    "试听安全着陆": "Test Touchdown",
    "一键全开告警": "Enable All Alerts",
    "一键全关告警": "Disable All Alerts",
    "手动启动辅助降落": "Start Auto-Landing",
    "取消 / 复飞 (Abort)": "Cancel / Go Around",
    "进入配置 →": "Configure →",
    "← 返回插件中心": "← Back to Plugin Hub",
    "使用 VerseCopilot 中转（推荐）": "Use VerseCopilot Relay (Recommended)",
    "退回原版星盒桥接（释放端口）": "Revert to Original StarBox (Release Port)",
    "复制地址": "Copy URL",
    "一键下载 / 更新 StarBox.apk": "Download / Update StarBox.apk",
    "检查 GitHub 最新版本": "Check GitHub Update",
    "公式计算 · 白名单合规": "Formula-Based · Whitelist Only",
    "按需下载 · 轻量发行": "On-Demand · Lightweight",
    "可扩展架构": "Extensible Relay",
    "本地零延迟": "Zero-Latency Local",
    "玩家主动触发": "Player-Initiated",
    "即时生效": "Instant",
    "仅播报": "Read-Only Alerts",
    "非官方独立社区开源工具，非商业用途": "Unofficial Independent Community Open-Source Tool · Non-Commercial",
    // Tab 01 labels
    "遥测地址": "Telemetry Host",
    "端口": "Port",
    "游戏 Passphrase（鉴权口令）": "Game Passphrase",
    "核心体温": "Body Temp",
    "饥饿度": "Hunger",
    "水分": "Thirst",
    "过载 G 力": "G-Force",
    "雷达高度 ALT": "RADAR ALT",
    "空速 SPD": "AIRSPEED SPD",
    "垂直速度 / 俯冲": "VSI / Dive",
    "航向 / 海拔 / 加力": "HDG / MSL / Boost",
    "当前位置 / 辖区": "Location / Jurisdiction",
    "室外环境": "Outside Env",
    "瞄准目的地": "QT Destination",
    "量子状态": "Quantum State",
    "量子引擎": "Quantum Drive",
    "系统性能": "Performance",
    "俯仰轨迹": "Pitch",
    "实时过载": "Live G",
    "刹停距离": "Brake Dist",
    "氢燃料 H2": "Hydrogen H2",
    "量子燃料 QT": "Quantum QT",
    "热诱弹 FLARE": "FLARES",
    "干扰弹 NOISE": "NOISE",
    // Tab 06 Flight Assist
    "启用语音辅助降落程序": "Enable Voice-Initiated Auto-Landing Assist",
    "开启后响应「准备自动降落 / Auto Land」指令，全程仅使用非战斗官方白名单接口": "Responds to 'Auto Land' / '准备自动降落' using official non-combat whitelist actions only.",
    "着陆稳定后自动关闭引擎（保留主电源）": "Auto-Shutdown Engines on Touchdown (Keep Main Power ON)",
    "检测到接地且空速低于 2.5 m/s 持续 0.8 秒后自动关闭引擎，绝不切断全舰主电源": "Turns off engines only after settled touchdown (<2.5 m/s for 0.8s); main powerplants remain online.",
    "自动放下起落架触发高度（建议 50 ~ 100 米）": "Auto-Deploy Landing Gear Altitude (50–100 m recommended)",
    // Tab 07 Language & Models
    "界面显示语言 // UI DISPLAY LANGUAGE": "UI DISPLAY LANGUAGE",
    "语音识别语言 // RECOGNITION LANGUAGE": "VOICE RECOGNITION LANGUAGE",
    "中文 / 多语识别模型 (base)": "Chinese / Multilingual Model (base)",
    "English 专用识别模型 (base.en)": "English-Only Model (base.en)",
    "Français 法语语音识别包": "Français French Pack",
    // Tab 08 Plugin Hub
    "导入自定义音色包 (.vcvoice.zip / .zip / .exe)": "Import Custom Voice Pack (.vcvoice.zip / .zip / .exe)",
    "语音唤醒模式（按需选择，平衡性能）": "Voice Wake Mode (Performance Choice)",
    "自定义唤醒词（逗号分隔，如 北辰, 副驾, Jarvis）": "Custom Wake Words (comma-separated, e.g. Jarvis, Copilot)",
    "手机互通 & 星盒 StarBox 桥接": "Mobile MFD & StarBox Bridge",
    "StarDeck / Stream Deck 硬件面板": "StarDeck / Stream Deck Hardware Panel",
    "社区自定义插件中转接口": "Community Custom Plugin Relay API",
  };

  const UI_EN_HTML = {
    "#tab-controls .mg-compliance-box":
      "<strong>Compliance Statement:</strong> All ship control actions must be actively initiated by the player via voice. Automated firing, auto-countermeasures, and any combat automation are strictly prohibited.",
    "#tab-autoland .mg-compliance-box":
      "<strong>Compliance &amp; Formula Safety Statement:</strong> All features in Flight Assist are computed strictly from official 5.0 telemetry using our own physics formulas. <strong>No game memory reading, no excessive private data access, and zero ban risk.</strong> All ship actions strictly reference the official non-combat whitelist and require active player initiation.",
    "#tab-autoland .mg-hint":
      "Player-initiated non-combat landing assist: hold PTT and say <code>Auto Land</code> (or <code>准备自动降落</code>) to enter glide-slope deceleration guidance. Between 100m and 50m radar altitude (default 80m), landing gear deploys automatically via the official whitelist. Once settled on the ground, engines shut down automatically while <strong>keeping main power ON</strong>. Say <code>Abort Land</code> / <code>Go Around</code> anytime to cancel.",
    "#tab-autoland .mg-voice-tip":
      "Voice Commands: Say <code>Auto Land</code> / <code>Prepare to Land</code> to start; say <code>Abort Landing</code> / <code>Go Around</code> anytime to return to manual control.",
    "#tab-lang .mg-hint":
      "Built for international Star Citizen pilots: switch UI and voice recognition between Chinese and English (French planned for v0.3). Open-source ASR models from GitHub <code>Systran/faster-whisper</code> (MIT) are NOT bundled in the app—click <strong>Download</strong> on demand to install locally into <code>models/</code>.",
    "#tab-about .mg-about-list":
      "<li><strong>Project Nature:</strong> VerseCopilot is an independent community open-source AI voice co-pilot for Star Citizen 5.0, unaffiliated with Cloud Imperium Games (CIG), for personal and non-commercial use only.</li>" +
      "<li><strong>Zero-Intrusion Policy:</strong> Reads telemetry exclusively through the official Star Citizen 5.0 gRPC interface (<code>127.0.0.1:2942</code>) with formula-based local calculations; never reads game memory or modifies game files.</li>" +
      "<li><strong>Fair-Play Red Line:</strong> Never provides auto-fire, auto-countermeasures, or any automated combat scripts; all non-combat actions strictly follow the official whitelist and player voice initiation.</li>" +
      "<li><strong>Privacy &amp; Credentials:</strong> Passphrase and API keys stay strictly in local <code>config.json</code> and are never uploaded or logged.</li>" +
      "<li><strong>Open-Source Credits (MIT):</strong> Thanks to <code>Fuyoo-SC/StarBox</code> (MIT) for MFD visual inspiration &amp; LAN mobile bridge compatibility, and <code>Systran/faster-whisper</code> (MIT) for local offline ASR.</li>",
  };

  function applyUiLanguage(lang) {
    _uiLang = String(lang || "zh").toLowerCase().startsWith("en") ? "en" : "zh";
    document.documentElement.lang = _uiLang === "en" ? "en" : "zh-CN";

    // Swap rich HTML blocks (compliance statements, hints, about list)
    Object.entries(UI_EN_HTML).forEach(([selector, enHtml]) => {
      const el = document.querySelector(selector);
      if (!el) return;
      if (el.dataset.zhHtml == null) el.dataset.zhHtml = el.innerHTML;
      el.innerHTML = _uiLang === "en" ? enHtml : el.dataset.zhHtml;
    });

    // Swap plain text labels, headings, buttons, tags
    const selectors = [
      ".nav-label", ".mg-subtitle", ".mg-save-indicator",
      ".mg-card-head h2", ".mg-tag", ".mg-btn", ".mg-btn-ghost",
      ".mg-field > span", ".stat-label", ".readout-label",
      ".qt-row > span", ".gyro-stat > span", ".bar-top > span", ".cm-box > span",
      ".mg-master-switch-title", ".mg-master-switch-sub", ".slider-head > span",
      ".plugin-title", ".mobile-metric-label", ".sb-hint", "#plugin-detail-mobile .mg-hint",
    ];
    document.querySelectorAll(selectors.join(",")).forEach((el) => {
      if (el.children.length > 0) return;
      if (el.dataset.zhText == null) el.dataset.zhText = el.textContent.trim();
      const zh = el.dataset.zhText;
      if (_uiLang === "en" && UI_EN_TEXT[zh]) {
        el.textContent = UI_EN_TEXT[zh];
      } else if (_uiLang === "zh") {
        el.textContent = zh;
      }
    });

    const copilotInput = $("copilot-input");
    if (copilotInput) {
      if (copilotInput.dataset.zhPh == null) copilotInput.dataset.zhPh = copilotInput.placeholder;
      copilotInput.placeholder = _uiLang === "en"
        ? "Type or hold PTT to speak (e.g., Auto Land / Landing Gear Down / Status Report)..."
        : copilotInput.dataset.zhPh;
    }
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function bindButtons() {
    $("btn-start-live").addEventListener("click", async () => {
      const api = getApi();
      if (api) await api.start_telemetry(false);
    });
    $("btn-start-mock").addEventListener("click", async () => {
      const api = getApi();
      if (api) await api.start_telemetry(true);
    });
    $("btn-stop").addEventListener("click", async () => {
      const api = getApi();
      if (api) await api.stop_telemetry();
    });
    $("btn-rebind").addEventListener("click", async () => {
      const api = getApi();
      if (!api) return;
      const res = await api.try_rebind_backend();
      $("backend-source-text").textContent =
        res.backend_source === "core.bridge" ? "后端: core/bridge" : "后端: UI Mock 兜底";
    });

    const runTtsTest = async () => {
      const api = getApi();
      const status = $("tts-test-status");
      if (!api) return;
      clearTimeout(saveTimer);
      const next = collectConfig();
      currentConfig = next;
      await api.save_config(next);
      setSaveStatus("配置已同步");
      const sample = ($("tts-test-text")?.value || "").trim() || "机长您好，护盾充能完毕，祝您飞行顺利。";
      if (status) {
        status.textContent = "正在合成试听...";
        status.className = "mg-inline-status";
      }
      const res = await api.test_tts(sample);
      if (status) {
        status.textContent = res.ok ? `✓ ${res.message || "正在播报"}` : `✕ ${res.message || "播报失败"}`;
        status.className = "mg-inline-status " + (res.ok ? "ok" : "err");
      }
    };
    $("btn-test-tts").addEventListener("click", runTtsTest);
    $("btn-test-tts-quick").addEventListener("click", runTtsTest);
    const runClearSpeech = async () => {
      const api = getApi();
      if (api && api.clear_speech) await api.clear_speech();
    };
    if ($("btn-clear-tts")) $("btn-clear-tts").addEventListener("click", runClearSpeech);
    if ($("btn-clear-tts-hub")) $("btn-clear-tts-hub").addEventListener("click", runClearSpeech);
    document.querySelectorAll("[data-sfx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const api = getApi();
        if (!api || !api.test_sfx) return;
        await api.save_config(collectConfig());
        await api.test_sfx(btn.dataset.sfx);
      });
    });

    $("btn-test-ds").addEventListener("click", async () => {
      const api = getApi();
      const status = $("ds-test-status");
      if (!api) return;
      status.textContent = "正在测试连通...";
      status.className = "mg-inline-status";
      const res = await api.test_deepseek(
        $("cfg-ds-key").value.trim(),
        $("cfg-ds-url").value.trim(),
        $("cfg-ds-model").value.trim()
      );
      status.textContent = res.ok ? `✓ ${res.message}` : `✕ ${res.message}`;
      status.className = "mg-inline-status " + (res.ok ? "ok" : "err");
    });

    $("copilot-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = $("copilot-input");
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      const api = getApi();
      if (api) await api.ask_copilot(text);
    });

    const pttBtn = $("btn-ptt-hold");
    if (pttBtn) {
      let holding = false;
      const startHold = async () => {
        if (holding) return;
        holding = true;
        pttBtn.textContent = "🔴 松开结束说话";
        const api = getApi();
        if (api) await api.ptt_press();
      };
      const endHold = async () => {
        if (!holding) return;
        holding = false;
        pttBtn.textContent = "🎤 按住说话";
        const api = getApi();
        if (api) await api.ptt_release();
      };
      pttBtn.addEventListener("mousedown", startHold);
      window.addEventListener("mouseup", endHold);
    }

    const setAllAlerts = (enabled) => {
      ALERT_SWITCH_MAP.forEach(([vId, _key, tab2Id]) => {
        if ($(vId)) $(vId).checked = enabled;
        if (tab2Id && $(tab2Id)) $(tab2Id).checked = enabled;
      });
      scheduleSave();
    };
    const btnAllOn = $("btn-alerts-all-on");
    if (btnAllOn) btnAllOn.addEventListener("click", () => setAllAlerts(true));
    const btnAllOff = $("btn-alerts-all-off");
    if (btnAllOff) btnAllOff.addEventListener("click", () => setAllAlerts(false));

    // Plugin Hub Level 1 <-> Level 2 navigation
    const pluginList = $("plugin-hub-list");
    const pluginMobile = $("plugin-detail-mobile");
    const showPluginList = () => {
      if (pluginList) pluginList.hidden = false;
      if (pluginMobile) pluginMobile.hidden = true;
    };
    const openPluginDetail = (name) => {
      if (name === "mobile") {
        if (pluginList) pluginList.hidden = true;
        if (pluginMobile) pluginMobile.hidden = false;
        refreshStarBoxPlugin(false);
      }
    };
    document.querySelectorAll("[data-open-plugin]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        openPluginDetail(el.dataset.openPlugin);
      });
    });
    const backBtn = $("btn-plugin-back");
    if (backBtn) backBtn.addEventListener("click", showPluginList);
    document.querySelectorAll('.mg-nav-btn[data-tab="plugins"]').forEach((btn) => {
      btn.addEventListener("click", showPluginList);
    });

    // StarBox GitHub one-click download & update
    let _sbLatestUrl = "";
    let _sbLatestVer = "";
    async function refreshStarBoxPlugin(checkRemote) {
      const api = getApi();
      if (!api) return;
      const stEl = $("sb-apk-status");
      const locEl = $("sb-local-info");
      const latEl = $("sb-latest-ver");
      const lanEl = $("sb-lan-apk-url");
      const msgEl = $("sb-dl-msg");
      const dlBtn = $("btn-sb-download");
      try {
        const res = checkRemote && api.check_starbox_update
          ? await api.check_starbox_update()
          : (api.get_starbox_plugin_status ? await api.get_starbox_plugin_status() : null);
        if (!res) return;
        const installed = Boolean(res.installed);
        if (stEl) {
          if (res.update_available) {
            stEl.textContent = "有新版本";
            stEl.className = "status-pill warn";
          } else if (installed) {
            stEl.textContent = "已下载";
            stEl.className = "status-pill ok";
          } else {
            stEl.textContent = "未下载";
            stEl.className = "status-pill off";
          }
        }
        if (locEl) {
          locEl.textContent = installed
            ? `已安装 ${res.local_version || "本地版"} (${res.apk_size_mb || "?"} MB)`
            : "尚未下载（可选安装）";
        }
        if (latEl && checkRemote) {
          if (res.ok && res.latest) {
            _sbLatestVer = res.latest;
            _sbLatestUrl = res.apk_url || "";
            latEl.textContent = "v" + res.latest;
          } else {
            latEl.textContent = "检查失败";
          }
        }
        if (lanEl) {
          const primary = ($("mobile-bridge-urls") && $("mobile-bridge-urls").dataset.primaryUrl) || "";
          lanEl.textContent = installed && primary ? `${primary.replace(/\/$/, "")}/StarBox.apk` : "下载后自动生成";
        }
        if (dlBtn) {
          dlBtn.textContent = installed ? "检查并更新 StarBox.apk" : "一键下载 StarBox.apk";
        }
        if (msgEl && checkRemote) {
          msgEl.textContent = res.ok ? (res.update_available ? `发现新版本 v${res.latest}，可一键更新` : "当前已是最新或可随时下载") : (res.error || "GitHub 连接失败");
        }
      } catch (err) {
        if (msgEl) msgEl.textContent = "检查状态失败";
      }
    }
    const btnSbCheck = $("btn-sb-check");
    if (btnSbCheck) {
      btnSbCheck.addEventListener("click", async () => {
        const msgEl = $("sb-dl-msg");
        if (msgEl) msgEl.textContent = "正在查询 GitHub 最新版本...";
        await refreshStarBoxPlugin(true);
      });
    }
    const btnSbDl = $("btn-sb-download");
    if (btnSbDl) {
      btnSbDl.addEventListener("click", async () => {
        const api = getApi();
        const msgEl = $("sb-dl-msg");
        if (!api || !api.download_starbox_apk) return;
        btnSbDl.disabled = true;
        if (msgEl) msgEl.textContent = "正在从 GitHub 下载 StarBox.apk 到本地 plugins/StarBox/ ...";
        try {
          const res = await api.download_starbox_apk(_sbLatestUrl, _sbLatestVer);
          if (res && res.ok) {
            if (msgEl) msgEl.textContent = `下载成功！v${res.version || ""} (${res.apk_size_mb || "?"} MB)，手机可直链安装`;
            await refreshStarBoxPlugin(false);
          } else {
            if (msgEl) msgEl.textContent = (res && res.error) ? `下载失败：${res.error}` : "下载失败，请检查网络";
          }
        } finally {
          btnSbDl.disabled = false;
        }
      });
    }

    const btnAlStart = $("btn-al-start");
    const btnAlCancel = $("btn-al-cancel");
    const alMsg = $("al-action-msg");
    if (btnAlStart) {
      btnAlStart.addEventListener("click", async () => {
        const api = getApi();
        if (!api || !api.start_auto_landing) return;
        const res = await api.start_auto_landing();
        if (alMsg) {
          alMsg.textContent = (res && res.message) || "已启动辅助降落";
          alMsg.className = "mg-inline-status " + (res && res.ok ? "ok" : "err");
        }
      });
    }
    if (btnAlCancel) {
      btnAlCancel.addEventListener("click", async () => {
        const api = getApi();
        if (!api || !api.cancel_auto_landing) return;
        const res = await api.cancel_auto_landing();
        if (alMsg) {
          alMsg.textContent = (res && res.message) || "已取消辅助降落";
          alMsg.className = "mg-inline-status " + (res && res.ok ? "ok" : "err");
        }
      });
    }

    async function refreshAsrModels() {
      const api = getApi();
      if (!api || !api.get_asr_models_status) return;
      try {
        const res = await api.get_asr_models_status();
        const models = (res && res.models) || {};
        [
          ["base", "asr-status-base", "asr-meta-base"],
          ["tiny.en", "asr-status-tiny-en", "asr-meta-tiny-en"],
          ["base.en", "asr-status-base-en", "asr-meta-base-en"],
          ["small.en", "asr-status-small-en", "asr-meta-small-en"],
        ].forEach(([key, stId, metaId]) => {
          const info = models[key] || {};
          const stEl = $(stId);
          const metaEl = $(metaId);
          const btn = document.querySelector(`[data-dl-asr="${key}"]`);
          if (stEl) {
            stEl.textContent = info.installed ? "已下载" : "未下载";
            stEl.className = "status-pill " + (info.installed ? "ok" : "off");
          }
          if (metaEl) {
            metaEl.textContent = info.installed ? `本地就绪 (${info.size_mb || "?"} MB)` : (info.size_hint || "~145 MB");
          }
          if (btn) {
            btn.textContent = info.installed ? "重新下载" : "Download";
          }
        });
      } catch (_err) {
        // ignore
      }
    }
    document.querySelectorAll("[data-dl-asr]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const api = getApi();
        const modelName = btn.dataset.dlAsr;
        const msgEl = $("asr-dl-msg");
        if (!api || !api.download_asr_model || !modelName) return;
        btn.disabled = true;
        if (msgEl) {
          msgEl.textContent = `正在从 GitHub / HuggingFace 下载开源模型 ${modelName} 到本地 models/ 目录，请稍候...`;
          msgEl.className = "mg-inline-status";
        }
        try {
          const res = await api.download_asr_model(modelName);
          if (res && res.ok) {
            if (msgEl) {
              msgEl.textContent = `✓ 模型 ${modelName} 下载完成 (${res.size_mb || "?"} MB)，已可本地离线识别！`;
              msgEl.className = "mg-inline-status ok";
            }
            await refreshAsrModels();
          } else if (msgEl) {
            msgEl.textContent = `✕ ${(res && res.error) || "模型下载失败，请检查网络连接"}`;
            msgEl.className = "mg-inline-status err";
          }
        } finally {
          btn.disabled = false;
        }
      });
    });
    document.querySelectorAll('.mg-nav-btn[data-tab="lang"]').forEach((btn) => {
      btn.addEventListener("click", refreshAsrModels);
    });
    const aiProvSel = $("cfg-ai-provider");
    if (aiProvSel) {
      const PRESETS = {
        deepseek: ["https://api.deepseek.com", "deepseek-chat"],
        openai: ["https://api.openai.com/v1", "gpt-4o-mini"],
        gemini: ["https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"],
      };
      aiProvSel.addEventListener("change", () => {
        const pair = PRESETS[aiProvSel.value];
        if (pair) {
          $("cfg-ds-url").value = pair[0];
          $("cfg-ds-model").value = pair[1];
          scheduleSave();
        }
      });
    }
    const uiLangSel = $("cfg-ui-lang");
    if (uiLangSel) {
      uiLangSel.addEventListener("change", () => applyUiLanguage(uiLangSel.value));
    }
    const wakeModeSel = $("cfg-wake-mode");
    if (wakeModeSel) {
      wakeModeSel.addEventListener("change", () => {
        if ($("row-wake-words")) $("row-wake-words").style.opacity = wakeModeSel.value === "wakeword" ? "1" : "0.55";
      });
    }
    const btnImportVoice = $("btn-import-voice");
    if (btnImportVoice) {
      btnImportVoice.addEventListener("click", async () => {
        const api = getApi();
        const stEl = $("voice-import-status");
        if (!api || !api.import_custom_voice) return;
        btnImportVoice.disabled = true;
        if (stEl) {
          stEl.textContent = "等待选择音色包...";
          stEl.className = "mg-inline-status";
        }
        try {
          const res = await api.import_custom_voice();
          if (res && res.ok && res.voice) {
            const voiceSel = $("cfg-tts-voice");
            const optVal = `custom_voice|${res.voice.id}`;
            if (voiceSel && ![...voiceSel.options].some((o) => o.value === optVal)) {
              voiceSel.prepend(new Option(`自定义音色 · ${res.voice.name}`, optVal));
            }
            if (voiceSel) {
              voiceSel.value = optVal;
              voiceSel.dispatchEvent(new Event("change"));
            }
            scheduleSave();
            if (stEl) {
              stEl.textContent = `✓ 已导入并切换至「${res.voice.name}」`;
              stEl.className = "mg-inline-status ok";
            }
          } else if (res && !res.cancelled && stEl) {
            stEl.textContent = `✕ ${res.error || "导入失败"}`;
            stEl.className = "mg-inline-status err";
          } else if (stEl) {
            stEl.textContent = "";
          }
        } finally {
          btnImportVoice.disabled = false;
        }
      });
    }

    const btnVcBridge = $("btn-mode-vc-bridge");
    const btnOrigStarbox = $("btn-mode-orig-starbox");
    const modeMsgEl = $("mobile-mode-msg");
    if (btnVcBridge) {
      btnVcBridge.addEventListener("click", async () => {
        const mbToggle = $("cfg-mobile-enabled");
        if (mbToggle && !mbToggle.checked) {
          mbToggle.checked = true;
          scheduleSave();
        }
        if (modeMsgEl) modeMsgEl.textContent = "已切换为 VerseCopilot 内置中转模式（手机控船与语音联动已开启）";
      });
    }
    if (btnOrigStarbox) {
      btnOrigStarbox.addEventListener("click", async () => {
        const api = getApi();
        const mbToggle = $("cfg-mobile-enabled");
        if (mbToggle) mbToggle.checked = false;
        if (api && api.launch_original_starbox) {
          const res = await api.launch_original_starbox();
          if (modeMsgEl) modeMsgEl.textContent = (res && res.message) || "已释放 8787 端口，可直接使用原版星盒桥接。";
          if (api.get_mobile_bridge_info) {
            const mbInfo = await api.get_mobile_bridge_info();
            if (mbInfo) renderMobileBridge(mbInfo);
          }
        } else {
          scheduleSave();
          if (modeMsgEl) modeMsgEl.textContent = "已关闭内置桥接并释放端口，可使用原版星盒桥接。";
        }
      });
    }

    const reveal = $("sb-reveal");
    const hideSecret = () => { $("sb-secret").type = "password"; };
    reveal.addEventListener("pointerdown", e => {
      reveal.setPointerCapture(e.pointerId);
      $("sb-secret").type = "text";
    });
    for (const ev of ["pointerup","pointercancel","lostpointercapture","blur"])
      reveal.addEventListener(ev,hideSecret);
    window.addEventListener("blur",hideSecret);
    document.addEventListener("visibilitychange",hideSecret);
    const copyBtn = $("btn-copy-mobile-url");
    if (copyBtn) {
      copyBtn.addEventListener("click", async () => {
        const urlsEl = $("mobile-bridge-urls");
        const url = (urlsEl && (urlsEl.dataset.primaryUrl || urlsEl.textContent.trim())) || "";
        if (!url || !url.startsWith("http")) return;
        let copied = false;
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(url);
            copied = true;
          }
        } catch (_err) {
          copied = false;
        }
        if (!copied) {
          const ta = document.createElement("textarea");
          ta.value = url;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          try {
            document.execCommand("copy");
            copied = true;
          } catch (_err) {
            copied = false;
          }
          document.body.removeChild(ta);
        }
        const orig = copyBtn.textContent;
        copyBtn.textContent = copied ? "已复制 ✓" : "复制失败";
        setTimeout(() => {
          copyBtn.textContent = orig;
        }, 1600);
      });
    }
  }

  async function init() {
    setupTabs();
    bindConfigInputs();
    bindButtons();

    const api = getApi();
    if (!api) return;

    const [meta, cfg, mics, mbInfo] = await Promise.all([
      api.get_meta(),
      api.get_config(),
      api.list_microphones ? api.list_microphones() : Promise.resolve([]),
      api.get_mobile_bridge_info ? api.get_mobile_bridge_info() : Promise.resolve(null),
    ]);
    if (mbInfo) renderMobileBridge(mbInfo);
    const micSel = $("cfg-mic-device");
    if (micSel && Array.isArray(mics)) {
      micSel.innerHTML = `<option value="">系统默认麦克风</option>` +
        mics.map((m) => `<option value="${m.id}">${escapeHtml(m.name)}</option>`).join("");
    }
    if (meta) {
      $("app-version").textContent = `v${meta.version}`;
      $("about-meta").textContent = `版本 v${meta.version} | 配置文件: ${meta.config_path}`;
    }
    const customVoices = Array.isArray(meta?.custom_voices) ? meta.custom_voices : [];
    const hasLocalVoice = Boolean(meta?.soft_v2 || meta?.beichen_1978_v2 || customVoices.length);
    if (hasLocalVoice) {
      const voice = $("cfg-tts-voice");
      const fx = $("cfg-tts-fx");
      customVoices.forEach((cv) => {
        const optVal = `custom_voice|${cv.id}`;
        if (![...voice.options].some((o) => o.value === optVal)) {
          voice.prepend(new Option(`自定义音色 · ${cv.name}`, optVal));
        }
      });
      if (meta?.soft_v2) {
        voice.prepend(new Option("低电音 V2 · 本地舰载男声", "soft_v2|soft_v2"));
      }
      if (meta?.beichen_1978_v2) {
        voice.prepend(new Option("北辰 1978 V2 · 独立离线女声（原声去振荡）", "beichen_1978_v2|beichen_1978_v2"));
      }
      const syncEffect = () => {
        const isStandalone = voice.value === "soft_v2|soft_v2"
          || voice.value === "beichen_1978_v2|beichen_1978_v2"
          || voice.value.startsWith("custom_voice|");
        fx.disabled = isStandalone;
        if (isStandalone) fx.value = "none";
      };
      voice.addEventListener("change", syncEffect);
      if (cfg) populateConfig(cfg);
      syncEffect();
      if (fx.disabled) $("tts-test-text").value = "欢迎回来，指挥官。当前位于尼克斯一号，护盾正常。室外温度二十一摄氏度，大气可呼吸。注意，前方地势升高，请拉起。";
    } else if (cfg) populateConfig(cfg);

    let polling = false;
    let lastAlt = null;
    let lastLanded = false;
    const scheduleTick = () => {
      const baseMs = Math.max(50, Math.min(500, Number($("cfg-fast-ms")?.value || 100)));
      // Adaptive altitude refresh: lower altitude -> faster real-time updates (up to 40ms / 25Hz near ground)
      let delayMs = baseMs;
      if (!lastLanded && lastAlt != null) {
        if (lastAlt < 80) {
          delayMs = Math.min(baseMs, 40);
        } else if (lastAlt < 300) {
          delayMs = Math.min(baseMs, 75);
        }
      }
      pollTimer = setTimeout(tick, delayMs);
    };
    const tick = async () => {
      if (polling) {
        scheduleTick();
        return;
      }
      polling = true;
      try {
        const state = await api.get_state();
        lastAlt = state && state.altitude_m != null ? Number(state.altitude_m) : null;
        lastLanded = Boolean(state && state.is_landed);
        renderState(state);
      } catch (_err) {
        // Ignore transient poll errors
      } finally {
        polling = false;
        scheduleTick();
      }
    };
    await tick();
  }

  window.addEventListener("pywebviewready", init);
  if (window.pywebview && window.pywebview.api) {
    init();
  }
})();
