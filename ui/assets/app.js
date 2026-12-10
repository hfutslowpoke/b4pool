/* B4Pool dashboard — zero dependencies, no cookies, no tokens. */
(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);
  const REFRESH_MS = 5000;
  const THEME_KEY = "b4pool-theme";

  const state = {
    data: null,
    live: false,
    demoTimer: null,
    lastFetchAt: 0,
    refreshing: false,
  };

  const PHASES = ["queued", "upload", "build", "ready", "npu", "verify", "collect"];
  const PHASE_META = {
    queued: { label: "排队", cls: "is-queued" },
    upload: { label: "上传", cls: "" },
    build: { label: "构建", cls: "is-build" },
    ready: { label: "待跑", cls: "" },
    npu: { label: "NPU", cls: "is-npu" },
    verify: { label: "验证", cls: "is-verify" },
    collect: { label: "收集", cls: "" },
  };
  const STATE_META = {
    online: { label: "在线", cls: "state-online" },
    draining: { label: "收尾中", cls: "state-draining" },
    offline: { label: "离线", cls: "state-offline" },
    checking: { label: "检测中", cls: "state-checking" },
    invalid: { label: "无效", cls: "state-invalid" },
    expired: { label: "已到期", cls: "state-expired" },
    unconfigured: { label: "未配置", cls: "state-unconfigured" },
  };

  const ICONS = {
    server: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01M12 7.5h5M12 16.5h5"/></svg>',
    queue: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h10M4 18h7"/><path d="m17 15 3 3-3 3"/></svg>',
    clock: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>',
    chip: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/><path d="M9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4"/></svg>',
  };

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function num(value, fallback = 0) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
  }

  function formatDuration(seconds, { compact = false } = {}) {
    if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) {
      return "—";
    }
    const total = Math.max(0, Math.round(Number(seconds)));
    if (total < 60) return `${total}s`;
    const minutes = Math.floor(total / 60);
    const secs = total % 60;
    if (minutes < 60) {
      return compact || secs === 0 ? `${minutes}m` : `${minutes}m ${secs}s`;
    }
    const hours = Math.floor(minutes / 60);
    const mins = minutes % 60;
    return mins === 0 ? `${hours}h` : `${hours}h ${mins}m`;
  }

  function formatRelative(epochSeconds) {
    if (!epochSeconds) return "—";
    const diff = Math.max(0, Math.round(Date.now() / 1000 - epochSeconds));
    if (diff < 2) return "刚刚";
    if (diff < 60) return `${diff} 秒前`;
    if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
    return `${Math.floor(diff / 3600)} 小时前`;
  }

  function formatClock(epochSeconds) {
    if (!epochSeconds) return "—";
    const date = new Date(epochSeconds * 1000);
    const today = new Date();
    const sameDay = date.toDateString() === today.toDateString();
    const time = date.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
    return sameDay ? time : `${date.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" })} ${time}`;
  }

  function setConnection(kind, text) {
    const pill = $("#connection");
    const label = $("#connection-text");
    if (!pill || !label) return;
    pill.classList.remove("is-loading", "is-demo", "is-error");
    if (kind === "demo") pill.classList.add("is-demo");
    if (kind === "error") pill.classList.add("is-error");
    if (kind === "loading") pill.classList.add("is-loading");
    label.textContent = text;
  }

  function showBanner(id, visible) {
    const node = $(id);
    if (node) node.classList.toggle("is-hidden", !visible);
  }

  function setText(id, text) {
    const node = $(id);
    if (node) node.textContent = text;
  }

  function buildStat({ label, value, suffix, foot, icon, color, bg, glow, bar }) {
    return `
      <article class="stat" style="--stat-color:${color};--stat-bg:${bg};--stat-glow:${glow}">
        <div class="stat-head">
          <span class="stat-label">${escapeHtml(label)}</span>
          <span class="stat-icon">${icon}</span>
        </div>
        <div class="stat-value">${escapeHtml(value)}${suffix ? `<small>${escapeHtml(suffix)}</small>` : ""}</div>
        <div class="stat-foot"><span class="stat-dot"></span><span>${escapeHtml(foot)}</span></div>
        <div class="stat-bar"><span style="width:${Math.max(0, Math.min(100, num(bar)))}%"></span></div>
      </article>`;
  }

  function renderStats(data) {
    const pool = data.pool || {};
    const eta = data.eta || {};
    const total = num(pool.slots_total);
    const online = num(pool.slots_online);
    const accepting = num(pool.slots_accepting);
    const queue = num(pool.queue_total);
    const jobs = num(pool.jobs_total);
    const activeNpu = num(pool.active_npu);
    const busy = num(pool.slots_busy);
    const nextStart = eta.next_start_sec;
    const clear = eta.queue_clear_sec;
    const nextLabel = !queue
      ? "空闲"
      : nextStart === null || nextStart === undefined
        ? "等待槽位"
        : formatDuration(nextStart, { compact: true });

    $("#stats").innerHTML = [
      buildStat({
        label: "在线槽位",
        value: `${online}/${total || "—"}`,
        foot: `${accepting} 个可接新作业`,
        icon: ICONS.server,
        color: "var(--mint)",
        bg: "var(--mint-dim)",
        glow: "rgba(57,242,194,.12)",
        bar: total ? (online / total) * 100 : 0,
      }),
      buildStat({
        label: "排队作业",
        value: `${queue}`,
        foot: jobs ? `活动作业 ${jobs} 个` : "当前没有活动作业",
        icon: ICONS.queue,
        color: "var(--amber)",
        bg: "var(--amber-dim)",
        glow: "rgba(255,200,87,.12)",
        bar: jobs ? (queue / jobs) * 100 : 0,
      }),
      buildStat({
        label: "下一作业预计",
        value: nextLabel,
        foot: queue ? `队列清空 ${formatDuration(clear, { compact: true })}` : "队列为空",
        icon: ICONS.clock,
        color: "var(--cyan)",
        bg: "var(--cyan-dim)",
        glow: "rgba(87,201,255,.12)",
        bar: nextStart !== null && nextStart !== undefined && clear ? (nextStart / Math.max(1, clear)) * 100 : 0,
      }),
      buildStat({
        label: "运行中 NPU",
        value: `${activeNpu}`,
        foot: `占用槽位 ${busy}/${online || "—"}`,
        icon: ICONS.chip,
        color: "var(--violet)",
        bg: "var(--violet-dim)",
        glow: "rgba(183,155,255,.12)",
        bar: online ? (busy / online) * 100 : 0,
      }),
    ].join("");
  }

  function renderSlots(data) {
    const slots = Array.isArray(data.slots) ? data.slots : [];
    const online = slots.filter((slot) => slot.state === "online").length;
    setText("#slot-summary", `${online}/${slots.length} 在线`);

    if (!slots.length) {
      $("#slots").innerHTML = `<div class="empty-state"><div><div class="empty-icon">+</div><strong>还没有槽位</strong>先按部署文档注册第一台 Notebook。</div></div>`;
      return;
    }

    $("#slots").innerHTML = slots.map((slot) => {
      const meta = STATE_META[slot.state] || { label: slot.state || "未知", cls: "" };
      const remaining = slot.expires_in_sec;
      const pct = remaining === null || remaining === undefined ? 0 : Math.max(2, Math.min(100, (num(remaining) / 36000) * 100));
      const activity = slot.npu_busy
        ? "NPU 运行中"
        : num(slot.upstream_jobs) > 0
          ? `${num(slot.upstream_jobs)} 个上游作业`
          : "空闲";
      const backlog = num(slot.backlog_sec);
      const expiry = remaining === null || remaining === undefined
        ? "—"
        : remaining <= 0
          ? "已到期"
          : formatDuration(remaining, { compact: true });
      return `
        <article class="slot-card ${meta.cls} ${slot.npu_busy ? "is-busy" : ""}">
          <div class="slot-top">
            <span class="slot-name">${escapeHtml(slot.id)}</span>
            <span class="slot-chip">${escapeHtml(meta.label)}</span>
          </div>
          <div class="slot-lease">
            <span>租约剩余</span>
            <strong>${escapeHtml(expiry)}</strong>
          </div>
          <div class="slot-meter" aria-hidden="true"><span style="width:${pct}%"></span></div>
          <div class="slot-foot">
            <span class="slot-activity"><i class="pulse"></i>${escapeHtml(activity)}</span>
            <span class="slot-backlog">${backlog > 0 ? `${formatDuration(backlog, { compact: true })} 队列` : "无待跑"}</span>
          </div>
        </article>`;
    }).join("");
  }

  function renderQueue(data) {
    const queue = Array.isArray(data.queue) ? data.queue : [];
    const eta = data.eta || {};
    setText("#queue-count", `${queue.length}`);
    setText("#queue-foot-eta", queue.length ? formatDuration(eta.queue_clear_sec, { compact: true }) : "空闲");

    if (!queue.length) {
      const emptyTitle = num((data.pool || {}).slots_total) ? "队列为空" : "池尚未就绪";
      const emptyText = num((data.pool || {}).slots_total)
        ? "当前没有排队作业，新提交会直接进入空闲槽位。"
        : "启动协调器并注册槽位后，这里会显示排队作业。";
      $("#queue").innerHTML = `<div class="empty-state"><div><div class="empty-icon">✓</div><strong>${emptyTitle}</strong>${emptyText}</div></div>`;
      return;
    }

    $("#queue").innerHTML = queue.map((job) => {
      const waiting = job.eta_sec === null || job.eta_sec === undefined;
      const phase = PHASE_META[job.phase] || { label: job.phase || "未知" };
      const slot = job.slot ? ` · ${escapeHtml(job.slot)}` : "";
      const sub = `等待 ${formatDuration(job.wait_sec, { compact: true })} · NPU 预算 ${formatDuration(job.npu_budget_sec, { compact: true })}${slot}`;
      const etaText = waiting ? "等待槽位" : formatDuration(job.eta_sec, { compact: true });
      const etaLabel = waiting ? "暂无可接槽位" : `预计完成 ${formatDuration(job.finish_sec, { compact: true })}`;
      return `
        <div class="queue-item ${waiting ? "is-waiting" : ""}">
          <div class="queue-pos">${num(job.position, 0)}</div>
          <div class="queue-main">
            <div class="queue-title">
              <span class="queue-ref">${escapeHtml(job.ref)}</span>
              <span class="phase-badge">${escapeHtml(phase.label)}</span>
            </div>
            <div class="queue-sub">${sub}</div>
          </div>
          <div class="queue-eta">
            <strong>${escapeHtml(etaText)}</strong>
            <span>${escapeHtml(etaLabel)}</span>
          </div>
        </div>`;
    }).join("");
  }

  function renderActive(data) {
    const active = Array.isArray(data.active) ? data.active : [];
    setText("#active-count", `${active.length}`);
    if (!active.length) {
      $("#active-jobs").innerHTML = `<div class="active-empty">当前没有正在执行的作业</div>`;
      return;
    }
    $("#active-jobs").innerHTML = active.map((job) => {
      const phase = PHASE_META[job.phase] || { label: job.phase || "未知" };
      const budget = num(job.npu_budget_sec);
      const elapsed = job.npu_elapsed_sec;
      const remaining = job.npu_remaining_sec;
      const pct = budget && elapsed !== null && elapsed !== undefined ? Math.min(100, (num(elapsed) / budget) * 100) : 0;
      const detail = job.phase === "npu"
        ? `NPU 剩余 ${formatDuration(remaining, { compact: true })}${job.slot ? ` · ${job.slot}` : ""}`
        : `${phase.label}中${job.slot ? ` · ${job.slot}` : ""}`;
      return `
        <div class="active-item">
          <div>
            <div class="active-ref">${escapeHtml(job.ref)}</div>
            <div class="active-sub">${escapeHtml(detail)}</div>
          </div>
          <div class="active-progress">
            <strong>${budget ? `${Math.round(pct)}%` : "—"}</strong>
            <div class="active-track"><span style="width:${pct}%"></span></div>
          </div>
        </div>`;
    }).join("");
  }

  function renderPhases(data) {
    const counts = data.by_phase || {};
    const max = Math.max(1, ...PHASES.map((phase) => num(counts[phase])));
    $("#phases").innerHTML = PHASES.map((phase) => {
      const meta = PHASE_META[phase];
      const count = num(counts[phase]);
      return `
        <div class="phase-row ${meta.cls}">
          <span class="phase-name">${escapeHtml(meta.label)}</span>
          <span class="phase-track"><span style="width:${(count / max) * 100}%"></span></span>
          <span class="phase-count">${count}</span>
        </div>`;
    }).join("");
  }

  function renderMeta(data) {
    const updated = num(data.updated_at || data.generated_at);
    const relative = formatRelative(updated);
    const clock = formatClock(updated);
    setText("#updated-at", `${relative} · ${clock}`);
    setText("#source-label", state.live ? "公开状态 API" : "内置演示数据");
    setText("#guard-value", formatDuration((data.eta || {}).guard_sec || 900, { compact: true }));
    setText("#transfer-value", formatDuration((data.eta || {}).transfer_sec || 30, { compact: true }));
  }

  function render(data) {
    if (!data || !Array.isArray(data.slots)) return;
    renderStats(data);
    renderSlots(data);
    renderQueue(data);
    renderActive(data);
    renderPhases(data);
    renderMeta(data);
    showBanner("#stale-banner", Boolean(data.stale) && state.live);
    showBanner("#demo-banner", !state.live);
    document.body.classList.toggle("is-demo", !state.live);
  }

  function fetchJson(url, timeoutMs = 4500) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    return fetch(url, { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
      })
      .finally(() => clearTimeout(timer));
  }

  async function load({ manual = false } = {}) {
    if (state.refreshing) return;
    state.refreshing = true;
    if (manual) $("#refresh")?.classList.add("is-spinning");
    setConnection(state.data ? (state.live ? "loading" : "demo") : "loading", state.data ? "刷新中" : "连接中");

    const apiUrl = new URL("v1/public/status", location.href);
    try {
      const data = await fetchJson(apiUrl);
      if (!data || !Array.isArray(data.slots)) throw new Error("invalid payload");
      state.data = data;
      state.live = true;
      state.lastFetchAt = Date.now();
      render(data);
      setConnection("live", "实时");
    } catch (error) {
      if (state.live && state.data) {
        setConnection("error", "连接中断");
        showBanner("#stale-banner", true);
      } else {
        state.live = false;
        state.data = demoStatus();
        render(state.data);
        setConnection("demo", "演示数据");
      }
    } finally {
      state.refreshing = false;
      if (manual) {
        setTimeout(() => $("#refresh")?.classList.remove("is-spinning"), 350);
      }
    }
  }

  function demoStatus() {
    const now = Date.now() / 1000;
    const slots = [
      ["b4-a", "online", 12600, true, 0, 430],
      ["b4-b", "online", 8100, true, 1, 310],
      ["b4-c", "online", 10920, false, 0, 0],
      ["b4-d", "online", 6300, false, 2, 180],
      ["b4-e", "invalid", null, false, 0, 0],
      ["b4-f", "online", 14700, true, 0, 620],
      ["b4-g", "online", 5460, false, 0, 0],
      ["b4-h", "online", 3000, false, 0, 0],
      ["b4-i", "online", 9000, true, 0, 240],
      ["b4-j", "online", 10500, false, 0, 0],
      ["b4-k", "online", 7200, false, 1, 90],
      ["b4-l", "online", 11700, false, 0, 0],
      ["b4-m", "draining", 420, false, 0, 0],
      ["b4-n", "offline", 3600, false, 0, 0],
    ].map(([id, state, expires, npuBusy, upstream, backlog]) => ({
      id,
      state,
      expires_at: expires === null ? null : now + expires,
      expires_in_sec: expires,
      npu_busy: npuBusy,
      upstream_jobs: upstream,
      backlog_sec: backlog,
      accepting: state === "online" && expires !== null && expires > 0,
    }));

    const queue = [
      [1, "job-7f3a91c2d0", "queued", 92, 128, 640, 300, "b4-c"],
      [2, "job-1b90e4a772", "queued", 486, 74, 920, 600, "b4-g"],
      [3, "job-93c1a0ff11", "queued", 1180, 31, 1680, 900, "b4-l"],
      [4, "job-44e2dd108a", "queued", 2240, 12, 3120, 1200, null],
    ].map(([position, ref, phase, eta, wait, finish, budget, slot]) => ({
      ref,
      phase,
      position,
      queued_at: now - wait,
      wait_sec: wait,
      build_budget_sec: 120,
      npu_budget_sec: budget,
      npu_elapsed_sec: null,
      npu_remaining_sec: null,
      slot,
      eta_sec: eta,
      eta_start_at: now + eta,
      finish_sec: finish,
    }));

    const active = [
      { ref: "job-a1c9d3e5f2", phase: "npu", slot: "b4-c", npu_budget_sec: 900, npu_elapsed_sec: 280, npu_remaining_sec: 620, wait_sec: 640, build_budget_sec: 180 },
      { ref: "job-0d2b4c8e61", phase: "build", slot: "b4-a", npu_budget_sec: 600, npu_elapsed_sec: null, npu_remaining_sec: null, wait_sec: 95, build_budget_sec: 120 },
    ];

    const byPhase = { queued: queue.length, upload: 0, build: 1, ready: 0, npu: 1, verify: 0, collect: 0 };
    return {
      schema: "b4pool.public-status.v1",
      generated_at: now,
      updated_at: now,
      age_sec: 0,
      stale: false,
      privacy: { mode: "aggregate", identities: "hashed", owners: false, job_ids: false, boards: false },
      pool: {
        state: "online",
        slots_total: slots.length,
        slots_online: slots.filter((slot) => slot.state === "online").length,
        slots_draining: 1,
        slots_offline: 1,
        slots_invalid: 1,
        slots_busy: slots.filter((slot) => slot.npu_busy).length,
        slots_accepting: slots.filter((slot) => slot.accepting).length,
        jobs_total: queue.length + active.length,
        jobs_active: active.length,
        queue_total: queue.length,
        active_npu: 1,
        upstream_jobs: 1,
      },
      eta: { next_start_sec: 92, queue_clear_sec: 3120, guard_sec: 900, transfer_sec: 30, confidence: "estimate" },
      slots,
      queue,
      active,
      by_phase: byPhase,
      notes: ["Demo payload for the dashboard preview."],
    };
  }

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem(THEME_KEY, theme); } catch (_) { /* private mode */ }
  }

  function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem(THEME_KEY); } catch (_) { /* private mode */ }
    const preferred = window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
    document.documentElement.dataset.theme = saved || preferred;
  }

  function bindEvents() {
    $("#refresh")?.addEventListener("click", () => load({ manual: true }));
    $("#theme-toggle")?.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
      applyTheme(next);
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) load();
    });
  }

  function init() {
    initTheme();
    bindEvents();
    load();
    setInterval(() => {
      if (!document.hidden) load();
    }, REFRESH_MS);
    setInterval(() => {
      if (state.data) renderMeta(state.data);
    }, 1000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
