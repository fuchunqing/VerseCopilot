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
    el.style.color = isSaving ? "#ffb020" : "#22d3a6";
  }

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

    $("cfg-host").value = cfg.telemetry_host || "127.0.0.1";
    $("cfg-port").value = cfg.telemetry_port || 2942;
    $("cfg-passphrase").value = cfg.passphrase || "";

    $("cfg-en-landing").checked = th.enable_landing_callouts !== false;
    $("cfg-en-shield").checked = th.enable_shield_alerts !== false;
    $("cfg-en-fuel").checked = th.enable_fuel_alerts !== false;
    $("cfg-en-vitals").checked = th.enable_vitals_alerts !== false;
    $("cfg-en-warnlights").checked = th.enable_warning_lights !== false;
    $("cfg-en-cm").checked = th.enable_countermeasure_alerts !== false;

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
    if ($("cfg-urgent-hp")) $("cfg-urgent-hp").checked = th.urgent_health_interrupt !== false;
    if ($("cfg-suit-mode")) $("cfg-suit-mode").value = th.suit_mode || "flight_suit";
    if ($("cfg-qt-drive")) $("cfg-qt-drive").value = th.quantum_drive || "auto";

    $("cfg-ds-key").value = cfg.deepseek_api_key || "";
    $("cfg-ds-url").value = cfg.deepseek_base_url || "https://api.deepseek.com";
    $("cfg-ds-model").value = cfg.deepseek_model || "deepseek-chat";
    $("cfg-offline-fallback").checked = cfg.offline_fallback !== false;
    $("cfg-persona").value = cfg.persona_prompt || "";

    const ttsEngine = tts.engine || "edge_tts";
    const ttsVoice = tts.voice_name || "zh-CN-XiaoyiNeural";
    const voiceSel = $("cfg-tts-voice");
    if (voiceSel) {
      const val = ttsEngine === "soft_v2" ? "soft_v2|soft_v2" : ttsEngine === "sapi5" ? "sapi5|sapi5" : `edge_tts|${ttsVoice}`;
      voiceSel.value = [...voiceSel.options].some((o) => o.value === val) ? val : "edge_tts|zh-CN-XiaoyiNeural";
    }
    if ($("cfg-tts-fx")) $("cfg-tts-fx").value = tts.voice_fx || "titan_v2";
    setSlider("cfg-tts-rate", "lbl-tts-rate", tts.voice_rate ?? 190, "");
    setSlider("cfg-tts-vol", "lbl-tts-vol", Math.round((tts.voice_volume ?? 0.9) * 100), "%");
    if ($("cfg-sfx-enabled")) $("cfg-sfx-enabled").checked = tts.sfx_enabled !== false;
    setSlider("cfg-sfx-vol", "lbl-sfx-vol", Math.round((tts.sfx_volume ?? 0.7) * 100), "%");
    $("cfg-tts-mute").checked = Boolean(tts.mute);

    if ($("cfg-ptt-enabled")) $("cfg-ptt-enabled").checked = ctrl.ptt_enabled !== false;
    $("cfg-ptt").value = ctrl.ptt_hotkey || "V";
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
        quantum_drive: $("cfg-qt-drive")?.value || "auto",
        enable_landing_callouts: $("cfg-en-landing").checked,
        enable_shield_alerts: $("cfg-en-shield").checked,
        enable_fuel_alerts: $("cfg-en-fuel").checked,
        enable_vitals_alerts: $("cfg-en-vitals").checked,
        enable_warning_lights: $("cfg-en-warnlights").checked,
        enable_countermeasure_alerts: $("cfg-en-cm").checked,
      },
      controls: {
        ptt_enabled: $("cfg-ptt-enabled") ? $("cfg-ptt-enabled").checked : true,
        ptt_hotkey: $("cfg-ptt").value.trim() || "V",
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
    ];

    sliderPairs.forEach(([id, lblId, suffix]) => {
      const el = $(id);
      if (!el) return;
      el.addEventListener("input", () => {
        $(lblId).textContent = `${el.value}${suffix}`;
        scheduleSave();
      });
    });

    const directIds = [
      "cfg-host", "cfg-port", "cfg-passphrase",
      "cfg-en-landing", "cfg-en-shield", "cfg-en-fuel", "cfg-en-vitals", "cfg-en-warnlights", "cfg-en-cm",
      "cfg-urgent-hp", "cfg-suit-mode", "cfg-qt-drive",
      "cfg-landing-nodes", "cfg-ds-key", "cfg-ds-url", "cfg-ds-model", "cfg-offline-fallback",
      "cfg-persona", "cfg-tts-voice", "cfg-tts-fx", "cfg-tts-mute", "cfg-sfx-enabled",
      "cfg-ptt-enabled", "cfg-ptt", "cfg-whisper-model", "cfg-mic-device",
      "cfg-pip-wpn", "cfg-pip-thr", "cfg-pip-shd", "cfg-pip-rst",
      "cfg-pip-wpn-max", "cfg-pip-thr-max", "cfg-pip-shd-max",
    ];

    directIds.forEach((id) => {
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
    $("gear-tag").textContent = s.landing_gear_down ? "起落架：放下" : "起落架：收起";

    const altVal = s.altitude_m;
    $("val-alt").innerHTML = altVal == null ? `-- <small>m</small>` : `${Number(altVal).toFixed(1)} <small>m</small>`;
    $("val-spd").innerHTML = `${Number(s.speed_mps || 0).toFixed(1)} <small>m/s</small>`;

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
        vsiEl.style.color = s.impact_risk === "pull_up" ? "#ff3b5c" : (s.impact_risk === "caution" ? "#ffb020" : "");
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

    const warnBar = $("warnings-bar");
    const warns = Array.isArray(s.warnings) ? s.warnings : [];
    if (!warns.length) {
      warnBar.innerHTML = `<span class="warn-chip ok">ALL SYSTEMS NOMINAL</span>`;
    } else {
      warnBar.innerHTML = warns
        .map((w) => {
          const isCrit = String(w).includes("CRITICAL");
          return `<span class="warn-chip ${isCrit ? "crit" : "amber"}">${escapeHtml(w)}</span>`;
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
  }

  async function init() {
    setupTabs();
    bindConfigInputs();
    bindButtons();

    const api = getApi();
    if (!api) return;

    const [meta, cfg, mics] = await Promise.all([
      api.get_meta(),
      api.get_config(),
      api.list_microphones ? api.list_microphones() : Promise.resolve([]),
    ]);
    const micSel = $("cfg-mic-device");
    if (micSel && Array.isArray(mics)) {
      micSel.innerHTML = `<option value="">系统默认麦克风</option>` +
        mics.map((m) => `<option value="${m.id}">${escapeHtml(m.name)}</option>`).join("");
    }
    if (meta) {
      $("app-version").textContent = `v${meta.version}`;
      $("about-meta").textContent = `版本 v${meta.version} | 配置文件: ${meta.config_path}`;
    }
    if (meta?.soft_v2) {
      const voice = $("cfg-tts-voice");
      const fx = $("cfg-tts-fx");
      voice.prepend(new Option("低电音 V2 · 本地舰载男声", "soft_v2|soft_v2"));
      const syncEffect = () => {
        fx.disabled = voice.value === "soft_v2|soft_v2";
        if (fx.disabled) fx.value = "none";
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
