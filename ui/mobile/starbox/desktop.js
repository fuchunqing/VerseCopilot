(() => {
  const button = document.getElementById("sb-stage-desktop");
  const output = document.getElementById("sb-stage-result");
  const en = () => document.documentElement.lang.startsWith("en");
  const label = () => { button.textContent = en() ? "Download desktop ZIP and compare interfaces" : "下载电脑端并比对接口"; };
  new MutationObserver(label).observe(document.documentElement, {attributes:true, attributeFilter:["lang"]});
  label();
  button.addEventListener("click", async () => {
    button.disabled = true;
    output.textContent = en() ? "Checking release…" : "正在下载并校验，当前桥接继续运行…";
    try {
      const r = await window.pywebview.api.stage_starbox_desktop();
      if (!r.ok) throw new Error();
      const status = r.state === "review" ? (en() ? "Review changes" : "接口变化，请复核")
        : r.state === "extend" ? (en() ? "Additional routes" : "发现新增接口")
        : r.server_changed ? (en() ? "Review server changes" : "路由一致，服务端有改动，需复核")
        : (en() ? "Routes and schema unchanged" : "路由与协议未变化");
      output.textContent = [r.version, status, ...r.added, ...r.removed, ...r.changed,
        en() ? "Saved only" : "仅保存，未替换", r.path].join(" · ");
    } catch {
      output.textContent = en() ? "Download or verification failed. Existing bridge unchanged." : "下载或校验未完成，原桥接保持不变。";
    } finally { button.disabled = false; }
  });
})();
