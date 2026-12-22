"""
Multi-Channel Safety Control Center & Publish Hub Web UI (`publish_dashboard_ui.py`).

Provides 3 dedicated management views at `http://127.0.0.1:8787/`:
  1. Ma Trận Video & Xuất Bản: Ownership clarity (which video belongs to which channel),
     lifecycle status (building / ready / uploaded / scheduled / published), MP4 fingerprint
     duplicate detection, and wrong-channel lockouts.
  2. Quản Lý Trạng Thái Kênh (9 Kênh): Operational status (`active`/`warming_up`/`paused`/`standby`),
     hard-locked YouTube `UC...` Channel ID & `@handle`, Chrome Profile mapping, and per-channel inventory counts.
  3. Nhật Ký Kiểm Toán An Toàn (`Audit Log`): Full trail of uploads, channel bindings, and blocked mistakes.
"""

from __future__ import annotations


import html as _html


def render_dashboard_html(csrf_token: str = "") -> str:
    tok_escaped = _html.escape(csrf_token, quote=True)
    return r"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="svp-hub-token" content="__SVP_HUB_TOKEN__" />
  <title>SVP Multi-Channel Safety & Publish Control Center</title>""".replace("__SVP_HUB_TOKEN__", tok_escaped) + r"""
  <style>
    :root {
      --bg: #0D1117;
      --surface: #161B22;
      --surface-2: #1F2630;
      --border: #30363D;
      --text: #F0F6FC;
      --muted: #8B949E;
      --amber: #F59E0B;
      --emerald: #10B981;
      --red: #EF4444;
      --blue: #3B82F6;
      --purple: #8B5CF6;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 13.5px;
      line-height: 1.45;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 11px 20px;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      gap: 14px;
      flex-wrap: wrap;
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15.5px; }
    .brand-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--emerald); box-shadow: 0 0 8px var(--emerald); }
    .nav-tabs { display: flex; gap: 6px; }
    .nav-tab {
      background: var(--surface-2);
      border: 1px solid var(--border);
      color: var(--muted);
      padding: 6px 14px;
      border-radius: 6px;
      font-weight: 600;
      cursor: pointer;
    }
    .nav-tab.active { background: #1d4ed8; border-color: #3b82f6; color: #fff; }
    .stats-row { display: flex; gap: 8px; flex-wrap: wrap; }
    .stat-pill {
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 4px 10px;
      font-size: 12px;
      color: var(--muted);
    }
    .stat-pill b { color: var(--text); margin-left: 4px; }

    .toolbar {
      display: flex;
      gap: 9px;
      padding: 9px 20px;
      background: #11161d;
      border-bottom: 1px solid var(--border);
      align-items: center;
      flex-wrap: wrap;
    }
    select, input[type="text"], input[type="datetime-local"], textarea {
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 9px;
      font-size: 13px;
      font-family: inherit;
    }
    select:focus, input:focus, textarea:focus { outline: none; border-color: var(--blue); }
    button {
      background: var(--surface-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 12px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
    }
    button:hover:not(:disabled) { border-color: var(--muted); background: #28313e; }
    button:disabled { opacity: 0.45; cursor: not-allowed; }
    button.btn-primary { background: #1d4ed8; border-color: #2563eb; color: #fff; }
    button.btn-emerald { background: #059669; border-color: #10b981; color: #fff; }
    button.btn-amber { background: #b45309; border-color: #f59e0b; color: #fff; }
    button.btn-danger { background: #991b1b; border-color: #ef4444; color: #fff; }

    .layout { display: grid; grid-template-columns: 415px 1fr; height: calc(100vh - 104px); }
    .sidebar { border-right: 1px solid var(--border); overflow-y: auto; padding: 10px; display: flex; flex-direction: column; gap: 8px; }
    .ep-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px;
      cursor: pointer;
      display: flex;
      gap: 10px;
      align-items: flex-start;
    }
    .ep-card:hover { border-color: #4b5563; }
    .ep-card.selected { border-color: var(--blue); background: #172030; }
    .ep-card.active-ext { box-shadow: inset 3px 0 0 var(--amber); }
    .ep-card.blocked-dup { border-color: #dc2626; }
    .ep-thumb { width: 92px; height: 52px; border-radius: 5px; object-fit: cover; background: #090c10; border: 1px solid var(--border); flex-shrink: 0; }
    .ep-meta { flex: 1; min-width: 0; }
    .ep-owner-line { font-size: 11px; font-weight: 700; margin-bottom: 2px; display: flex; justify-content: space-between; align-items: center; }
    .ep-title { font-weight: 600; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-bottom: 4px; }
    .badges { display: flex; gap: 5px; flex-wrap: wrap; align-items: center; }
    .badge { font-size: 10.5px; padding: 1px 6px; border-radius: 4px; font-weight: 600; border: 1px solid transparent; }
    .b-mkt-vi { background: #3f1d1d; color: #fca5a5; border-color: #7f1d1d; }
    .b-mkt-ja { background: #1e293b; color: #93c5fd; border-color: #334155; }
    .b-mkt-pl { background: #3b0764; color: #e9d5ff; border-color: #6b21a8; }
    .b-mkt-de { background: #1c2b1a; color: #fde047; border-color: #a16207; }
    .b-long { background: #1e1b4b; color: #c4b5fd; }
    .b-short { background: #311042; color: #f0abfc; }
    .b-ready { background: #052e16; color: #86efac; border-color: #166534; }
    .b-building { background: #1f2937; color: #9ca3af; }
    .b-scheduled { background: #451a03; color: #fcd34d; border-color: #92400e; }
    .b-published { background: #064e3b; color: #6ee7b7; border-color: #059669; }
    .b-uploaded { background: #172554; color: #93c5fd; }
    .b-danger { background: #450a0a; color: #fca5a5; border-color: #dc2626; }

    .detail { overflow-y: auto; padding: 16px 24px 48px; display: flex; flex-direction: column; gap: 14px; }
    .full-page { padding: 20px 26px 60px; max-width: 1440px; margin: 0 auto; }
    .panel { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
    .panel-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 10px; flex-wrap: wrap; }
    .panel-title { font-weight: 700; font-size: 14px; color: var(--text); }
    .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
    .ch-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(410px, 1fr)); gap: 14px; }

    .alert-danger { background: #450a0a; border: 1px solid #ef4444; color: #fecaca; padding: 10px 14px; border-radius: 8px; }
    .alert-warn { background: #422006; border: 1px solid #f59e0b; color: #fde68a; padding: 10px 14px; border-radius: 8px; }
    .alert-safe { background: #052e16; border: 1px solid #10b981; color: #a7f3d0; padding: 9px 14px; border-radius: 8px; }
    .vi-gloss-box {
      user-select: none;
      -webkit-user-select: none;
      background: #172554;
      border: 1px dashed #3b82f6;
      color: #bfdbfe;
      padding: 8px 12px;
      border-radius: 7px;
      font-size: 12px;
      margin-top: 6px;
    }
    .vi-subgloss {
      user-select: none;
      -webkit-user-select: none;
      color: #93c5fd;
      font-size: 11.5px;
      margin-top: 3px;
      padding-left: 22px;
    }

    .owner-banner {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      padding: 10px 14px;
      border-radius: 8px;
      background: #111827;
      border: 1px solid #374151;
      margin-bottom: 10px;
    }

    .title-opt { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; margin-bottom: 6px; background: var(--bg); }
    .title-opt.chosen { border-color: var(--amber); background: #1c1917; }
    .thumb-grid { display: flex; gap: 10px; flex-wrap: wrap; }
    .thumb-item { border: 2px solid var(--border); border-radius: 8px; padding: 6px; background: var(--bg); cursor: pointer; width: 185px; }
    .thumb-item.chosen { border-color: var(--amber); }
    .thumb-item img { width: 100%; height: 98px; object-fit: cover; border-radius: 4px; display: block; margin-bottom: 5px; }
    .path-row { display: flex; gap: 6px; align-items: center; margin-bottom: 6px; }
    .path-row input { flex: 1; font-family: Consolas, monospace; font-size: 12px; }
    .checklist-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 8px; }
    .chk-item { display: flex; align-items: center; gap: 8px; padding: 7px 10px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; cursor: pointer; }
    .progress-bar { height: 8px; background: var(--bg); border-radius: 4px; overflow: hidden; margin-top: 8px; }
    .progress-fill { height: 100%; background: var(--emerald); width: 0%; transition: width 0.25s; }
    table.audit-tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    table.audit-tbl th, table.audit-tbl td { border-bottom: 1px solid var(--border); padding: 8px 10px; text-align: left; }
    table.audit-tbl th { color: var(--muted); background: #11161d; }
    .toast { position: fixed; bottom: 18px; right: 20px; background: #065f46; color: #ecfdf5; border: 1px solid #10b981; padding: 9px 15px; border-radius: 8px; font-weight: 600; display: none; z-index: 9999; }
    .muted { color: var(--muted); font-size: 12px; }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span class="brand-dot"></span>
      <span>SVP Multi-Channel Safety & Publish Hub</span>
    </div>
    <div class="nav-tabs">
      <button class="nav-tab active" id="tabVideos" onclick="switchMainView('videos')">🎬 Ma Trận Video & Xuất Bản</button>
      <button class="nav-tab" id="tabChannels" onclick="switchMainView('channels')">📺 Trạng Thái Kênh & Khóa UC</button>
      <button class="nav-tab" id="tabComments" onclick="switchMainView('comments')">💬 Bình Luận & Khán Giả Muốn Gì</button>
      <button class="nav-tab" id="tabAudit" onclick="switchMainView('audit')">🛡 Nhật Ký An Toàn</button>
    </div>
    <div class="stats-row" id="statsRow"></div>
  </header>

  <!-- VIEW 1: VIDEOS MATRIX -->
  <div id="viewVideos">
    <div class="toolbar">
      <select id="filterChannel"><option value="">Tất cả kênh</option></select>
      <select id="filterSafety">
        <option value="">Mọi tình trạng đăng</option>
        <option value="fresh_ready">🟢 Chưa đăng & Sẵn sàng MP4 (Safe to Publish)</option>
        <option value="already_done">🔒 Đã đăng / Đã hẹn giờ / Nháp Studio</option>
        <option value="blocked_issue">⛔ Cảnh báo Trùng MP4 / Lệch Kênh / Lỗi SEO</option>
        <option value="building">⏳ Đang dựng (Chưa có MP4)</option>
      </select>
      <select id="filterFormat">
        <option value="">Mọi định dạng (16:9 + 9:16)</option>
        <option value="long_16x9">Video dài 16:9</option>
        <option value="short_9x16">Shorts 9:16</option>
      </select>
      <input type="text" id="searchBox" placeholder="Tìm tiêu đề, slug, mã video..." style="min-width:220px;" />
      <button onclick="reloadAll()">↻ Làm mới</button>
    </div>

    <div class="layout">
      <div class="sidebar" id="episodeList"></div>
      <div class="detail" id="detailPane"></div>
    </div>
  </div>

  <!-- VIEW 2: CHANNELS REGISTRY & IDENTITY BINDING -->
  <div id="viewChannels" class="full-page" style="display:none;"></div>

  <!-- VIEW 3: COMMENTS & AUDIENCE INSIGHTS -->
  <div id="viewComments" class="full-page" style="display:none;"></div>

  <!-- VIEW 4: AUDIT LOG -->
  <div id="viewAudit" class="full-page" style="display:none;"></div>

  <div class="toast" id="toast"></div>

  <script>
    let MAIN_VIEW = "videos";
    let CHANNELS = [];
    let EPISODES = [];
    let AUDIT_LOGS = [];
    let ACTIVE_EXT_KEY = "";
    let SELECTED_KEY = "";
    const SVP_HUB_TOKEN = (document.querySelector('meta[name="svp-hub-token"]') || {}).content || "";
    const _origFetch = window.fetch.bind(window);
    window.fetch = function(input, init) {
      const opts = Object.assign({}, init || {});
      const method = String(opts.method || "GET").toUpperCase();
      const urlStr = typeof input === "string" ? input : (input && input.url ? input.url : "");
      if (method === "POST" && SVP_HUB_TOKEN && urlStr.startsWith("/api/")) {
        const hdrs = new Headers(opts.headers || {});
        hdrs.set("X-SVP-Hub-Token", SVP_HUB_TOKEN);
        opts.headers = hdrs;
      }
      return _origFetch(input, opts);
    };

    function showToast(msg, isErr = false) {
      const el = document.getElementById("toast");
      el.textContent = msg;
      el.style.background = isErr ? "#7f1d1d" : "#065f46";
      el.style.borderColor = isErr ? "#ef4444" : "#10b981";
      el.style.display = "block";
      clearTimeout(window._toastTimer);
      window._toastTimer = setTimeout(() => { el.style.display = "none"; }, 2800);
    }

    async function copyText(txt, label = "Đã copy") {
      await navigator.clipboard.writeText(txt || "");
      showToast(`${label} (${(txt || "").length} ký tự)`);
    }

    function esc(s) {
      return String(s ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function mktBadgeClass(m) {
      if (m === "ja") return "b-mkt-ja";
      if (m === "pl") return "b-mkt-pl";
      if (m === "de") return "b-mkt-de";
      return "b-mkt-vi";
    }

    function statusBadgeClass(st) {
      if (st === "published") return "b-published";
      if (st === "scheduled") return "b-scheduled";
      if (st && st.startsWith("uploaded")) return "b-uploaded";
      if (st === "ready") return "b-ready";
      if (st === "failed") return "b-danger";
      return "b-building";
    }

    function switchMainView(view, optionalChannel = "") {
      MAIN_VIEW = view;
      document.getElementById("tabVideos").classList.toggle("active", view === "videos");
      document.getElementById("tabChannels").classList.toggle("active", view === "channels");
      document.getElementById("tabComments").classList.toggle("active", view === "comments");
      document.getElementById("tabAudit").classList.toggle("active", view === "audit");
      document.getElementById("viewVideos").style.display = view === "videos" ? "block" : "none";
      document.getElementById("viewChannels").style.display = view === "channels" ? "block" : "none";
      document.getElementById("viewComments").style.display = view === "comments" ? "block" : "none";
      document.getElementById("viewAudit").style.display = view === "audit" ? "block" : "none";

      if (optionalChannel && view === "videos") {
        document.getElementById("filterChannel").value = optionalChannel;
        renderList();
        const first = getFilteredEpisodes()[0];
        if (first) { SELECTED_KEY = first.episode_key; renderDetail(); }
      }
      if (view === "channels") renderChannelsView();
      if (view === "comments") loadAndRenderComments();
      if (view === "audit") loadAndRenderAudit();
    }

    async function reloadAll() {
      const [chRes, epRes] = await Promise.all([
        fetch("/api/channels").then(r => r.json()),
        fetch("/api/episodes").then(r => r.json()),
      ]);
      CHANNELS = chRes.channels || [];
      EPISODES = epRes.episodes || [];
      ACTIVE_EXT_KEY = epRes.active_episode_key || "";

      const sel = document.getElementById("filterChannel");
      const curVal = sel.value;
      sel.innerHTML = `<option value="">Tất cả kênh (${CHANNELS.length})</option>` +
        CHANNELS.map(c => {
          const cReady = (c.counts && c.counts.ready) || 0;
          const cPub = ((c.counts && c.counts.published) || 0) + ((c.counts && c.counts.scheduled) || 0);
          return `<option value="${esc(c.channel_id)}">[${esc(c.target_market.toUpperCase())}] ${esc(c.channel_name)} (Chờ:${cReady} | Đã đăng:${cPub})</option>`;
        }).join("");
      sel.value = curVal;

      renderStats();
      renderList();
      if (!SELECTED_KEY && EPISODES.length) {
        SELECTED_KEY = ACTIVE_EXT_KEY || EPISODES[0].episode_key;
      }
      renderDetail();
      if (MAIN_VIEW === "channels") renderChannelsView();
      if (MAIN_VIEW === "audit") loadAndRenderAudit();
    }

    function renderStats() {
      const readyFresh = EPISODES.filter(e => e.mp4_exists && !e.safety_guard.already_uploaded && !e.safety_guard.duplicate_mp4_of.length).length;
      const done = EPISODES.filter(e => e.safety_guard.already_uploaded).length;
      const dupOrMis = EPISODES.filter(e => e.safety_guard.duplicate_mp4_of.length || e.safety_guard.channel_mismatch_reasons.length).length;
      const lockedCh = CHANNELS.filter(c => c.binding && c.binding.is_uc_locked).length;

      document.getElementById("statsRow").innerHTML = `
        <div class="stat-pill">Sẵn sàng chưa đăng: <b style="color:var(--emerald)">${readyFresh}</b></div>
        <div class="stat-pill">Đã đăng / Hẹn giờ: <b style="color:var(--amber)">${done}</b></div>
        <div class="stat-pill">Cảnh báo Trùng/Lệch: <b style="color:${dupOrMis ? 'var(--red)' : 'var(--emerald)'}">${dupOrMis}</b></div>
        <div class="stat-pill">Kênh đã khóa UC: <b>${lockedCh}/${CHANNELS.length}</b></div>
      `;
    }

    function getFilteredEpisodes() {
      const ch = document.getElementById("filterChannel").value;
      const safety = document.getElementById("filterSafety").value;
      const fmt = document.getElementById("filterFormat").value;
      const q = document.getElementById("searchBox").value.trim().toLowerCase();

      return EPISODES.filter(e => {
        if (ch && e.channel_id !== ch) return false;
        if (fmt && e.video_format !== fmt) return false;
        const sg = e.safety_guard;
        if (safety === "fresh_ready") {
          if (!e.mp4_exists || sg.already_uploaded || sg.duplicate_mp4_of.length || sg.channel_mismatch_reasons.length) return false;
        } else if (safety === "already_done") {
          if (!sg.already_uploaded) return false;
        } else if (safety === "blocked_issue") {
          const pvErrs = (e.param_verification && e.param_verification.errors) || [];
          if (!sg.duplicate_mp4_of.length && !sg.channel_mismatch_reasons.length && !sg.duplicate_title_of.length && !e.metadata_audit.hard_errors.length && !pvErrs.length) return false;
        } else if (safety === "building") {
          if (e.mp4_exists) return false;
        }
        if (q) {
          const hay = `${e.selected_title} ${e.episode_slug} ${e.channel_id} ${e.channel_name} ${e.publication.youtube_video_id}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
    }

    function renderList() {
      const list = getFilteredEpisodes();
      const box = document.getElementById("episodeList");
      if (!list.length) {
        box.innerHTML = `<div class="panel"><span class="muted">Không có video nào khớp bộ lọc.</span></div>`;
        return;
      }
      box.innerHTML = list.map(e => {
        const isSel = e.episode_key === SELECTED_KEY ? "selected" : "";
        const isExt = e.episode_key === ACTIVE_EXT_KEY ? "active-ext" : "";
        const sg = e.safety_guard;
        const hasSevere = sg.duplicate_mp4_of.length || sg.channel_mismatch_reasons.length;
        const thumbUrl = e.selected_thumb_path ? `/api/thumb?path=${encodeURIComponent(e.selected_thumb_path)}` : "";
        const st = e.publication.publish_status;

        let safetyPill = "";
        if (hasSevere) {
          safetyPill = `<span class="badge b-danger">⛔ TRÙNG / LỆCH KÊNH</span>`;
        } else if (sg.already_uploaded) {
          safetyPill = `<span class="badge b-scheduled">🔒 ĐÃ ĐĂNG (${esc(st)})</span>`;
        } else if (e.mp4_exists) {
          safetyPill = `<span class="badge b-ready">✓ CHƯA ĐĂNG</span>`;
        } else {
          safetyPill = `<span class="badge b-building">Chờ MP4</span>`;
        }

        return `
          <div class="ep-card ${isSel} ${isExt} ${hasSevere ? 'blocked-dup' : ''}" onclick="selectEpisode('${esc(e.episode_key)}')">
            ${thumbUrl ? `<img class="ep-thumb" src="${thumbUrl}" loading="lazy" />` : `<div class="ep-thumb"></div>`}
            <div class="ep-meta">
              <div class="ep-owner-line">
                <span class="badge ${mktBadgeClass(e.target_market)}">📺 ${esc(e.channel_name)} (${esc(e.channel_id)})</span>
                <span class="badge ${e.is_long_16x9 ? 'b-long' : 'b-short'}">${e.is_long_16x9 ? '16:9' : '9:16'}</span>
              </div>
              <div class="ep-title" title="${esc(e.selected_title)}">${esc(e.selected_title)}</div>
              <div class="badges">
                ${safetyPill}
                ${((e.param_verification && e.param_verification.errors) || []).length ? `<span class="badge b-danger">⛔ Lỗi Ngôn ngữ/Thumb</span>` : ""}
                ${e.metadata_audit.hard_errors.length ? `<span class="badge b-danger">${e.metadata_audit.hard_errors.length} lỗi SEO</span>` : ""}
                ${e.mp4_exists ? `<span class="muted">${e.mp4_size_mb}MB</span>` : ""}
              </div>
            </div>
          </div>
        `;
      }).join("");
    }

    function selectEpisode(key) {
      SELECTED_KEY = key;
      renderList();
      renderDetail();
    }

    async function pinForExtension(openStudio = false) {
      const ep = EPISODES.find(x => x.episode_key === SELECTED_KEY);
      if (!ep) return;
      await fetch("/api/set-active", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ episode_key: ep.episode_key }),
      });
      ACTIVE_EXT_KEY = ep.episode_key;
      renderList();
      renderDetail();
      showToast(`Đã ghim [${ep.channel_id}] cho Chrome Extension!`);
      if (openStudio) {
        const b = ep.channel_binding || {};
        const fallbackStudio = b.bound_yt_channel_id
          ? `https://studio.youtube.com/channel/${b.bound_yt_channel_id}/videos/upload`
          : "https://studio.youtube.com";
        window.open(ep.publication.studio_url || fallbackStudio, "_blank");
      }
    }

    async function updateEpRecord(updates, silent = false) {
      const ep = EPISODES.find(x => x.episode_key === SELECTED_KEY);
      if (!ep) return;
      const res = await fetch("/api/update-record", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ episode_key: ep.episode_key, updates }),
      }).then(r => r.json());
      if (!res.ok) {
        showToast(res.error || "Lỗi cập nhật!", true);
        alert(res.error || "Không thể lưu do vi phạm chống trùng/sai kênh!");
        return;
      }
      await reloadAll();
      if (!silent) showToast("Đã lưu & đồng bộ trạng thái video!");
    }

    async function startApiUpload() {
      const ep = EPISODES.find(x => x.episode_key === SELECTED_KEY);
      if (!ep) return;
      const privacy = document.getElementById("upPrivacy").value;
      const schedAt = document.getElementById("upScheduleAt").value;
      const catId = document.getElementById("upCategory").value;
      const synth = document.getElementById("upSynthetic").checked;
      const allowReupEl = document.getElementById("chkAllowReupload");
      const allowReupload = allowReupEl ? allowReupEl.checked : false;

      if (privacy === "scheduled" && !schedAt) {
        alert("Vui lòng chọn ngày giờ hẹn đăng (giờ Việt Nam UTC+7) khi chọn Scheduled!");
        return;
      }

      const box = document.getElementById("uploadJobBox");
      box.style.display = "block";
      document.getElementById("uploadJobMsg").textContent = "Đang kiểm tra khóa kênh & chống trùng...";

      const res = await fetch("/api/start-upload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          plan_path: ep.plan_path,
          privacy_mode: privacy,
          scheduled_publish_at: schedAt,
          selected_title_index: ep.selected_title_index,
          selected_thumb_name: ep.selected_thumb_name,
          category_id: catId,
          contains_synthetic_media: synth,
          allow_reupload: allowReupload,
        }),
      }).then(r => r.json());

      if (!res.ok) {
        document.getElementById("uploadJobMsg").textContent = "Bị chặn: " + (res.error || "Không rõ");
        return;
      }
      const timer = setInterval(async () => {
        const r = await fetch(`/api/upload-job?job_id=${encodeURIComponent(res.job_id)}`).then(x => x.json());
        if (!r.ok) { clearInterval(timer); return; }
        const j = r.job;
        document.getElementById("uploadJobFill").style.width = `${j.percent || 0}%`;
        document.getElementById("uploadJobMsg").textContent = j.message || "";
        if (j.state === "done" || j.state === "error") {
          clearInterval(timer);
          await reloadAll();
          showToast(j.state === "done" ? "Upload hoàn tất đúng kênh!" : j.message, j.state === "error");
        }
      }, 1000);
    }

    function renderDetail() {
      const ep = EPISODES.find(x => x.episode_key === SELECTED_KEY);
      const pane = document.getElementById("detailPane");
      if (!ep) {
        pane.innerHTML = `<div class="panel"><span class="muted">Chọn một video ở cột trái để kiểm tra kênh sở hữu và xuất bản.</span></div>`;
        return;
      }

      const chInfo = CHANNELS.find(c => c.channel_id === ep.channel_id) || {};
      const b = ep.channel_binding || {};
      const oauthOk = chInfo.oauth && chInfo.oauth.authorized;
      const isPinned = ep.episode_key === ACTIVE_EXT_KEY;
      const pub = ep.publication;
      const sg = ep.safety_guard;
      const chk = pub.checklist || {};
      const errs = ep.metadata_audit.hard_errors || [];
      const pv = ep.param_verification || { passed: true, errors: [], warnings: [], thumbnail_text_layers: {}, thumbnail_inspection: {} };
      const pvErrs = pv.errors || [];
      const pvWarns = pv.warnings || [];
      const viGuide = ep.bilingual_vi_guide || {};
      const titleGlosses = viGuide.title_glosses_vi || [];
      const thumbLayers = pv.thumbnail_text_layers || {};
      const thumbGloss = viGuide.thumbnail_gloss_vi || {};
      const thumbInsp = pv.thumbnail_inspection || {};

      const hasDuplicateOrDone = sg.already_uploaded || sg.duplicate_mp4_of.length > 0 || sg.duplicate_title_of.length > 0;
      const hasChannelBlock = sg.channel_mismatch_reasons.length > 0 || chInfo.oauth_mismatch || pvErrs.length > 0;

      let safetyBannerHtml = "";
      if (hasChannelBlock) {
        safetyBannerHtml = `<div class="alert-danger">
          <b>⛔ CHẶN CỨNG SAI KÊNH / TẠM DỪNG:</b>
          <ul style="margin:4px 0 0 18px;">
            ${sg.channel_mismatch_reasons.map(r => `<li>${esc(r)}</li>`).join("")}
            ${chInfo.oauth_mismatch ? `<li>Token OAuth hiện tại đang trỏ sai kênh YouTube!</li>` : ""}
          </ul>
        </div>`;
      } else if (sg.duplicate_mp4_of.length) {
        safetyBannerHtml = `<div class="alert-danger">
          <b>⛔ CẢNH BÁO TRÙNG NỘI DUNG FILE MP4:</b> File MP4 của tập này trùng mã băm nhị phân với:
          <b>${esc(sg.duplicate_mp4_of.join(", "))}</b> — Hệ thống tự động khóa Upload để tránh lỗi Reused Content / Đăng trùng!
        </div>`;
      } else if (sg.already_uploaded) {
        safetyBannerHtml = `<div class="alert-warn">
          <b>🔒 VIDEO NÀY ĐÃ ĐĂNG / ĐÃ TẢI LÊN (${esc(pub.publish_status.toUpperCase())}):</b>
          ${pub.youtube_url ? `<a href="${esc(pub.youtube_url)}" target="_blank" style="color:#fff;font-weight:700;">${esc(pub.youtube_url)}</a>` : ""}
          ${pub.scheduled_publish_at ? ` · Lịch mở: <b>${esc(pub.scheduled_publish_at)}</b>` : ""}
          — Đã khóa nút Upload lại để tránh đăng trùng 2 lần.
        </div>`;
      } else if (ep.mp4_exists && !errs.length) {
        safetyBannerHtml = `<div class="alert-safe">
          <b>✓ AN TOÀN XUẤT BẢN (CHƯA ĐĂNG · KHÔNG TRÙNG MP4 · ĐÚNG KÊNH):</b>
          Mã vân tay MP4 duy nhất (<code>${esc(ep.mp4_fingerprint)}</code>). Sẵn sàng đăng lên kênh <b>${esc(ep.channel_name)}</b>.
        </div>`;
      }

      const titlesHtml = ep.title_options.map((t, idx) => `
        <div class="title-opt ${idx === ep.selected_title_index ? 'chosen' : ''}" style="flex-direction:column;align-items:stretch;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <label style="display:flex;align-items:center;gap:8px;flex:1;cursor:pointer;">
              <input type="radio" name="titleOpt" ${idx === ep.selected_title_index ? 'checked' : ''}
                onchange="updateEpRecord({selected_title_index: ${idx}}, true)" />
              <span><b>#${idx + 1}</b> (${t.length}c): ${esc(t)}</span>
            </label>
            <button onclick="copyText(${JSON.stringify(t)}, 'Đã copy Tiêu đề sạch #' + (${idx + 1}))">Copy Sạch</button>
          </div>
          ${titleGlosses[idx] ? `<div class="vi-subgloss">🇻🇳 Nghĩa Việt (chỉ đọc, chống copy): ${esc(titleGlosses[idx])}</div>` : ""}
        </div>
      `).join("");

      const thumbsHtml = ep.thumbnails.length ? ep.thumbnails.map(th => `
        <div class="thumb-item ${th.name === ep.selected_thumb_name ? 'chosen' : ''}"
             onclick="updateEpRecord({selected_thumb_name: ${JSON.stringify(th.name)}}, true)">
          <img src="/api/thumb?path=${encodeURIComponent(th.path)}" />
          <div style="font-size:11.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(th.name)}</div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:4px;">
            <span class="muted">${th.width && th.height ? th.width + 'x' + th.height + ' · ' : ''}${th.size_kb} KB</span>
            <button onclick="event.stopPropagation();copyText(${JSON.stringify(th.path)}, 'Đã copy Thumb Path')">Copy Path</button>
          </div>
        </div>
      `).join("") : `<span class="muted">Chưa có thumbnail.</span>`;

      const checklistItems = [
        ["mp4_uploaded", "Đã tải file MP4"],
        ["thumbnail_uploaded", "Đã gắn Thumbnail / A-B Test"],
        ["srt_uploaded", "Đã tải phụ đề sạch (.srt)"],
        ["end_screen_done", "Đã gắn End Screen"],
        ["info_cards_done", "Đã gắn Thẻ chữ (i)"],
        ["video_quiz_done", "Đã tạo Câu đố vui (Quiz)"],
        ["related_video_done", "Shorts: Đã trỏ Related Video 16:9"],
        ["pinned_comment_done", "Đã ghim Bình luận đầu tiên"],
      ];

      pane.innerHTML = `
        <div class="panel">
          <!-- Explicit Channel Ownership Banner -->
          <div class="owner-banner">
            <div>
              <div class="muted">KÊNH SỞ HỮU BẮT BUỘC (CHỐNG ĐĂNG NHẦM KÊNH):</div>
              <div style="font-size:16px;font-weight:800;color:#93c5fd;">
                📺 ${esc(ep.channel_name)} · <code>${esc(b.bound_yt_handle || ep.brand_tag || ep.channel_id)}</code>
                <span class="badge ${mktBadgeClass(ep.target_market)}" style="margin-left:6px;">Thị trường ${esc(ep.target_market.toUpperCase())}</span>
              </div>
              <div class="muted" style="margin-top:2px;">
                Mã YouTube UC khóa cứng: <b>${esc(b.bound_yt_channel_id || 'Chưa khóa — Bấm sang tab Trạng Thái Kênh hoặc dùng Extension để khóa!')}</b>
                ${b.chrome_profile_label ? ` · Mở trình duyệt: <b style="color:var(--amber)">${esc(b.chrome_profile_label)}</b>` : ""}
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button class="btn-amber" onclick="pinForExtension(false)">
                ${isPinned ? '⚡ Đang ghim trên Extension' : '⚡ Ghim cho Chrome Extension'}
              </button>
              <button class="btn-primary" onclick="pinForExtension(true)">
                ↗ Mở Đúng YouTube Studio Của Kênh Này
              </button>
            </div>
          </div>

          <div style="font-size:16.5px;font-weight:700;margin-bottom:6px;">${esc(ep.selected_title)}</div>
          <div class="muted" style="margin-bottom:10px;">
            Slug: <code>${esc(ep.episode_slug)}</code> · Định dạng: <b>${esc(ep.video_format)}</b> · Thời lượng: <b>${esc(ep.duration_mmss)}</b>
          </div>

          ${safetyBannerHtml}
          ${pvErrs.length ? `<div class="alert-danger" style="margin-top:8px;">
            <b>⛔ CHẶN LỖI NGÔN NGỮ KÊNH / RÁC COPY-PASTE / THUMBNAIL (${pvErrs.length}):</b>
            <ul style="margin:4px 0 0 18px;">${pvErrs.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
          </div>` : `<div class="alert-safe" style="margin-top:8px;">
            <b>✓ ĐÃ KIỂM TRA NGÔN NGỮ [${esc(ep.language.toUpperCase())}] & THUMBNAIL:</b>
            100% văn bản đúng ngôn ngữ kênh (0 lọt tiếng Việt, 0 rác copy-paste)
            ${thumbInsp.width ? ` · Thumbnail chuẩn <b>${thumbInsp.width}x${thumbInsp.height}px (${thumbInsp.size_kb} KB &lt; 2MB)</b>` : ""}.
          </div>`}
          ${errs.length ? `<div class="alert-danger" style="margin-top:8px;">
            <b>Lỗi SEO Metadata (${errs.length}):</b> ${errs.map(e => esc(e)).join(" | ")}
          </div>` : ""}
          ${pvWarns.length ? `<div class="alert-warn" style="margin-top:8px;font-size:12px;">
            <b>Lưu ý Thumbnail / Độ dài (${pvWarns.length}):</b> ${pvWarns.map(w => esc(w)).join(" · ")}
          </div>` : ""}

          ${ep.language !== 'vi' ? `
            <div class="vi-gloss-box">
              <b>🇻🇳 HỘP ĐỐI CHIẾU TIẾNG VIỆT DÀNH CHO NGƯỜI VẬN HÀNH (Khóa bôi đen chuột — không sợ copy nhầm):</b>
              ${viGuide.episode_summary_vi ? `<div style="margin-top:4px;">• <b>Nội dung tập này:</b> ${esc(viGuide.episode_summary_vi)}</div>` : ""}
              ${(thumbLayers.kicker || thumbLayers.highlight_metric || thumbLayers.headline) ? `
                <div style="margin-top:4px;">
                  • <b>Chữ in trên Thumbnail gốc:</b>
                  [${esc(thumbLayers.kicker)}] <b>${esc(thumbLayers.highlight_metric)}</b> — ${esc(thumbLayers.headline)}
                  ${(thumbGloss.kicker || thumbGloss.highlight_metric || thumbGloss.headline)
                    ? ` → <i>Nghĩa Việt: [${esc(thumbGloss.kicker || '')}] ${esc(thumbGloss.highlight_metric || '')} — ${esc(thumbGloss.headline || '')}</i>`
                    : ""}
                </div>
              ` : ""}
            </div>
          ` : ""}
        </div>

        <!-- Quick Copy File Paths -->
        <div class="panel">
          <div class="panel-title" style="margin-bottom:8px;">1. Đường Dẫn Tệp Thành Phẩm Của Tập Này</div>
          <div class="path-row">
            <span style="width:90px;font-weight:600;">Video MP4:</span>
            <input type="text" readonly value="${esc(ep.mp4_path || 'Chưa render MP4')}" />
            <button onclick="copyText(${JSON.stringify(ep.mp4_path)}, 'Đã copy MP4 Path')">Copy MP4</button>
          </div>
          <div class="path-row">
            <span style="width:90px;font-weight:600;">Thumbnail:</span>
            <input type="text" readonly value="${esc(ep.selected_thumb_path || '')}" />
            <button onclick="copyText(${JSON.stringify(ep.selected_thumb_path)}, 'Đã copy Thumb Path')">Copy Thumb</button>
          </div>
          <div class="path-row">
            <span style="width:90px;font-weight:600;">Phụ đề SRT:</span>
            <input type="text" readonly value="${esc(ep.srt_path || '')}" />
            <button onclick="copyText(${JSON.stringify(ep.srt_path)}, 'Đã copy SRT Path')">Copy SRT</button>
          </div>
        </div>

        <div class="grid-2">
          <!-- Status & Anti-Duplicate Link Record -->
          <div class="panel">
            <div class="panel-title" style="margin-bottom:8px;">2. Cập Nhật Trạng Thái Video & Khóa Mã Video Đã Đăng</div>
            <div class="muted" style="margin-bottom:8px;">
              Mỗi <code>Video ID</code> là duy nhất toàn hệ thống — nếu dán trùng link của tập khác hệ thống sẽ chặn ngay.
            </div>
            <div style="display:grid;grid-template-columns:165px 1fr;gap:8px;margin-bottom:8px;">
              <select id="manStatus">
                <option value="ready" ${pub.publish_status === 'ready' ? 'selected' : ''}>ready (Chờ đăng)</option>
                <option value="uploaded_private" ${pub.publish_status === 'uploaded_private' ? 'selected' : ''}>uploaded_private (Nháp)</option>
                <option value="uploaded_unlisted" ${pub.publish_status === 'uploaded_unlisted' ? 'selected' : ''}>uploaded_unlisted</option>
                <option value="scheduled" ${pub.publish_status === 'scheduled' ? 'selected' : ''}>scheduled (Đã hẹn giờ)</option>
                <option value="published" ${pub.publish_status === 'published' ? 'selected' : ''}>published (Đã công khai)</option>
                <option value="failed" ${pub.publish_status === 'failed' ? 'selected' : ''}>failed</option>
              </select>
              <input type="text" id="manUrl" placeholder="https://youtu.be/... hoặc Video ID 11 ký tự" value="${esc(pub.youtube_url)}" />
            </div>
            <textarea id="manNotes" rows="2" style="width:100%;margin-bottom:8px;" placeholder="Ghi chú tập này...">${esc(pub.notes)}</textarea>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button class="btn-primary" onclick="updateEpRecord({
                publish_status: document.getElementById('manStatus').value,
                youtube_url: document.getElementById('manUrl').value,
                notes: document.getElementById('manNotes').value
              })">💾 Lưu Trạng Thái & Khóa Chống Trùng</button>
              ${pub.youtube_url ? `<a href="${esc(pub.youtube_url)}" target="_blank"><button type="button">Xem Video ↗</button></a>` : ""}
            </div>
          </div>

          <!-- Official API Upload with Safety Interlocks -->
          <div class="panel">
            <div class="panel-header">
              <span class="panel-title">3. Upload API Chính Thức (Có Chặn Sai Kênh & Trùng Tập)</span>
              <span class="badge ${oauthOk ? 'b-published' : 'b-building'}">
                ${oauthOk ? 'OAuth: ' + esc(chInfo.oauth.yt_channel_title) : 'Chưa nối OAuth'}
              </span>
            </div>
            <div class="muted" style="margin-bottom:6px;">
              Giờ vàng (${esc(ep.schedule_recommendation.market_label)}) quy đổi giờ VN:
              <b style="color:var(--amber)">${esc(ep.schedule_recommendation.vn_time_window)}</b>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
              <select id="upPrivacy">
                <option value="scheduled" ${pub.privacy_mode === 'scheduled' ? 'selected' : ''}>Đã lên lịch (Scheduled)</option>
                <option value="private" ${pub.privacy_mode === 'private' ? 'selected' : ''}>Riêng tư (Private)</option>
                <option value="unlisted" ${pub.privacy_mode === 'unlisted' ? 'selected' : ''}>Không công khai (Unlisted)</option>
                <option value="public" ${pub.privacy_mode === 'public' ? 'selected' : ''}>Công khai (Public)</option>
              </select>
              <input type="datetime-local" id="upScheduleAt" value="${esc((pub.scheduled_publish_at || '').slice(0, 16))}" />
            </div>
            <div style="display:flex;justify-content:space-between;margin-bottom:8px;">
              <label>Category: <input type="text" id="upCategory" value="${esc(ep.category_id)}" style="width:55px;" /></label>
              <label style="cursor:pointer;"><input type="checkbox" id="upSynthetic" ${ep.contains_synthetic_media ? 'checked' : ''} /> Nhãn AI</label>
            </div>
            ${hasDuplicateOrDone ? `
              <label style="display:flex;align-items:center;gap:6px;margin-bottom:8px;color:#fcd34d;font-size:12px;cursor:pointer;">
                <input type="checkbox" id="chkAllowReupload" onchange="document.getElementById('btnApiUpload').disabled = !this.checked" />
                Tôi xác nhận mở khóa để tải lại tập đã đăng / trùng này
              </label>
            ` : ""}
            <button id="btnApiUpload" class="btn-emerald" style="width:100%;padding:8px;" onclick="startApiUpload()"
              ${(!ep.mp4_exists || hasChannelBlock || hasDuplicateOrDone) ? 'disabled' : ''}>
              🚀 Đẩy MP4 + Thumbnail + SRT Đúng Lên Kênh [${esc(ep.channel_id)}]
            </button>
            <div id="uploadJobBox" style="display:none;margin-top:8px;">
              <div id="uploadJobMsg" class="muted"></div>
              <div class="progress-bar"><div class="progress-fill" id="uploadJobFill"></div></div>
            </div>
          </div>
        </div>

        <div class="grid-2">
          <div class="panel">
            <div class="panel-title" style="margin-bottom:8px;">4. Phương Án Tiêu Đề A/B/C</div>
            ${titlesHtml}
          </div>
          <div class="panel">
            <div class="panel-title" style="margin-bottom:8px;">5. Thumbnail</div>
            <div class="thumb-grid">${thumbsHtml}</div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-title" style="margin-bottom:8px;">6. Checklist 8 Hạng Mục Hậu Kỳ YouTube Studio</div>
          <div class="checklist-grid">
            ${checklistItems.map(([k, label]) => `
              <label class="chk-item">
                <input type="checkbox" ${chk[k] ? 'checked' : ''} onchange="updateEpRecord({checklist: {'${k}': this.checked}}, true)" />
                <span>${esc(label)}</span>
              </label>
            `).join("")}
          </div>
        </div>
      `;
    }

    // ---------------- VIEW 2: CHANNELS OVERVIEW & UC LOCKING ----------------
    function renderChannelsView() {
      const box = document.getElementById("viewChannels");
      box.innerHTML = `
        <div class="panel" style="margin-bottom:16px;">
          <div class="panel-title">📺 Quản Trị Trạng Thái 9 Kênh & Khóa Cứng Mã YouTube UC (Chống Đăng Nhầm Kênh 100%)</div>
          <div class="muted" style="margin-top:4px;">
            Gán mã <code>UC...</code> (lấy trên URL <code>studio.youtube.com/channel/UC...</code>) và tên <code>Chrome Profile</code> cho từng kênh.
            Khi đã khóa, cả <b>API Upload</b> lẫn <b>Chrome Extension</b> sẽ chặn cứng ngay lập tức nếu bạn mở nhầm tab YouTube Studio của kênh khác!
          </div>
        </div>
        <div class="ch-grid">
          ${CHANNELS.map(ch => {
            const b = ch.binding || {};
            const c = ch.counts || {};
            return `
              <div class="panel">
                <div class="panel-header">
                  <div>
                    <span class="badge ${mktBadgeClass(ch.target_market)}">${esc(ch.target_market.toUpperCase())}</span>
                    <b style="font-size:15px;margin-left:6px;">${esc(ch.channel_name)}</b>
                    <div class="muted">ID nội bộ: <code>${esc(ch.channel_id)}</code> · Archetype: <code>${esc(ch.production_archetype)}</code></div>
                  </div>
                  <button onclick="switchMainView('videos', '${esc(ch.channel_id)}')">Xem ${c.total || 0} video →</button>
                </div>

                <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-bottom:12px;text-align:center;">
                  <div style="background:var(--bg);padding:6px;border-radius:6px;border:1px solid var(--border);">
                    <div class="muted">Chờ đăng</div><b style="color:var(--emerald);font-size:15px;">${c.ready || 0}</b>
                  </div>
                  <div style="background:var(--bg);padding:6px;border-radius:6px;border:1px solid var(--border);">
                    <div class="muted">Nháp/Hẹn</div><b style="color:var(--amber);font-size:15px;">${(c.uploaded_draft || 0) + (c.scheduled || 0)}</b>
                  </div>
                  <div style="background:var(--bg);padding:6px;border-radius:6px;border:1px solid var(--border);">
                    <div class="muted">Đã đăng</div><b style="color:var(--blue);font-size:15px;">${c.published || 0}</b>
                  </div>
                  <div style="background:var(--bg);padding:6px;border-radius:6px;border:1px solid var(--border);">
                    <div class="muted">Đang dựng</div><b>${c.building || 0}</b>
                  </div>
                </div>

                <div style="display:grid;grid-template-columns:135px 1fr;gap:8px;margin-bottom:8px;">
                  <div>
                    <div class="muted">Tình trạng kênh:</div>
                    <select id="chOp_${esc(ch.channel_id)}" style="width:100%;">
                      <option value="active" ${b.operational_status === 'active' ? 'selected' : ''}>🟢 active</option>
                      <option value="warming_up" ${b.operational_status === 'warming_up' ? 'selected' : ''}>🟡 warming_up</option>
                      <option value="paused" ${b.operational_status === 'paused' ? 'selected' : ''}>🔴 paused (Khóa đăng)</option>
                      <option value="standby" ${b.operational_status === 'standby' ? 'selected' : ''}>⚪ standby</option>
                    </select>
                  </div>
                  <div>
                    <div class="muted">Mã YouTube UC khóa cứng (UC...):</div>
                    <input type="text" id="chUc_${esc(ch.channel_id)}" style="width:100%;font-family:Consolas,monospace;"
                      placeholder="VD: UCxxxxxxxxxxxxxxxxxxxxxx" value="${esc(b.bound_yt_channel_id || '')}" />
                  </div>
                </div>

                <div style="display:grid;grid-template-columns:145px 1fr;gap:8px;margin-bottom:8px;">
                  <div>
                    <div class="muted">@Handle YouTube:</div>
                    <input type="text" id="chHd_${esc(ch.channel_id)}" style="width:100%;" value="${esc(b.bound_yt_handle || '')}" />
                  </div>
                  <div>
                    <div class="muted">Chrome Profile sử dụng:</div>
                    <input type="text" id="chPr_${esc(ch.channel_id)}" style="width:100%;"
                      placeholder="VD: Profile 1 - Vũ VN" value="${esc(b.chrome_profile_label || '')}" />
                  </div>
                </div>

                <input type="text" id="chNt_${esc(ch.channel_id)}" style="width:100%;margin-bottom:8px;"
                  placeholder="Ghi chú kênh (bật kiếm tiền YPP, lịch đăng Thứ 3-5-CN...)" value="${esc(b.notes || '')}" />

                <button class="btn-primary" style="width:100%;" onclick="saveChannelBinding('${esc(ch.channel_id)}')">
                  🔒 Lưu Trạng Thái & Khóa Định Danh Kênh [${esc(ch.channel_id)}]
                </button>
              </div>
            `;
          }).join("")}
        </div>
      `;
    }

    async function saveChannelBinding(cid) {
      const updates = {
        operational_status: document.getElementById(`chOp_${cid}`).value,
        bound_yt_channel_id: document.getElementById(`chUc_${cid}`).value.trim(),
        bound_yt_handle: document.getElementById(`chHd_${cid}`).value.trim(),
        chrome_profile_label: document.getElementById(`chPr_${cid}`).value.trim(),
        notes: document.getElementById(`chNt_${cid}`).value.trim(),
      };
      const res = await fetch("/api/update-channel-binding", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel_id: cid, updates }),
      }).then(r => r.json());
      if (!res.ok) {
        showToast(res.error || "Lỗi khóa kênh!", true);
        alert(res.error);
        return;
      }
      await reloadAll();
      showToast(`Đã lưu khóa định danh cho kênh ${cid}!`);
    }

    // ---------------- VIEW 3: COMMENTS & AUDIENCE PSYCHOLOGY ----------------
    let CM_FILTER_CHANNEL = "";
    let CM_FILTER_INTENT = "";
    let CM_FILTER_REPLY = "";

    async function syncCommentsNow(specificUrl = "") {
      showToast("Đang kéo & dịch bình luận khán giả...");
      const res = await fetch("/api/comments/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel_id: CM_FILTER_CHANNEL, video_url: specificUrl, max_comments: 40 }),
      }).then(r => r.json());
      if (!res.ok) {
        showToast(res.error || "Lỗi kéo bình luận!", true);
        return;
      }
      showToast(`Đã đồng bộ xong ${res.synced_videos} video!`);
      await loadAndRenderComments();
    }

    async function promoteCommentIdea(commentId) {
      const res = await fetch("/api/comments/promote-idea", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ comment_id: commentId }),
      }).then(r => r.json());
      if (!res.ok) {
        showToast(res.error || "Lỗi lưu ý tưởng!", true);
        return;
      }
      showToast(`Đã lưu vào Ideas DB kênh [${res.channel_id}] (#${res.idea_id})!`);
      await loadAndRenderComments();
    }

    async function translateReplyIdeaVi(commentId, channelId) {
      const viInput = document.getElementById(`viIdea_${commentId}`);
      const replyBox = document.getElementById(`replyBox_${commentId}`);
      const backViBox = document.getElementById(`backVi_${commentId}`);
      if (!viInput || !viInput.value.trim()) return;
      backViBox.textContent = "Đang dịch sang ngôn ngữ kênh & kiểm tra chống lọt Tiếng Việt...";
      const res = await fetch("/api/comments/draft-translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel_id: channelId, vi_idea: viInput.value.trim() }),
      }).then(r => r.json());
      if (!res.ok) {
        backViBox.textContent = "⛔ " + (res.safety_errors || []).join(" | ");
        return;
      }
      replyBox.value = res.reply_text || "";
      backViBox.textContent = `🇻🇳 Kiểm tra dịch ngược: ${res.back_translation_vi || ''} (✓ Đạt chuẩn ngôn ngữ ${res.channel_language.toUpperCase()})`;
    }

    async function sendOrMarkReply(commentId, mode) {
      const replyBox = document.getElementById(`replyBox_${commentId}`);
      const txt = replyBox ? replyBox.value.trim() : "";
      const res = await fetch("/api/comments/reply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ comment_id: commentId, reply_text: txt, mode }),
      }).then(r => r.json());
      if (!res.ok) {
        showToast(res.error || "Bị chặn bởi cổng ngôn ngữ!", true);
        alert(res.error);
        return;
      }
      showToast(mode === "api" ? "Đã gửi phản hồi trực tiếp lên YouTube!" : "Đã cập nhật trạng thái bình luận!");
      await loadAndRenderComments();
    }

    async function loadAndRenderComments() {
      const qs = new URLSearchParams({
        channel: CM_FILTER_CHANNEL,
        intent: CM_FILTER_INTENT,
        reply_status: CM_FILTER_REPLY,
      });
      const res = await fetch(`/api/comments?${qs.toString()}`).then(r => r.json());
      const ins = res.insights || { intent_breakdown: {}, what_viewers_want_next: [], viewer_critiques_to_fix: [], hot_questions_and_debates: [] };
      const list = res.comments || [];
      const box = document.getElementById("viewComments");

      const intentLabelMap = {
        topic_request: ["💡 Đòi làm chủ đề mới", "b-scheduled"],
        question_debate: ["❓ Hỏi / Tranh luận", "b-uploaded"],
        feedback_critique: ["🛠 Góp ý kỹ thuật / Sửa lỗi", "b-danger"],
        praise: ["❤️ Khen ngợi / Đồng cảm", "b-published"],
        general_thought: ["💬 Chia sẻ cá nhân", "b-building"],
        spam_or_toxic: ["⚠️ Spam", "b-danger"],
      };

      box.innerHTML = `
        <div class="panel" style="margin-bottom:14px;">
          <div class="panel-header">
            <div>
              <div class="panel-title">💬 Lắng Nghe Khán Giả Đa Ngôn Ngữ: Họ Nghĩ Gì Về Video & Muốn Xem Chủ Đề Gì Tiếp Theo?</div>
              <div class="muted">Tự động kéo bình luận (yt-dlp / OAuth / Chrome Extension), dịch sang Tiếng Việt chỉ đọc, phân tích nhu cầu và kiểm định câu trả lời chuẩn giọng kênh.</div>
            </div>
            <button class="btn-emerald" onclick="syncCommentsNow('')">🔄 Quét Bình Luận Mọi Video Đã Đăng</button>
          </div>

          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px;">
            <select onchange="CM_FILTER_CHANNEL=this.value;loadAndRenderComments()">
              <option value="">Tất cả kênh</option>
              ${CHANNELS.map(c => `<option value="${esc(c.channel_id)}" ${CM_FILTER_CHANNEL===c.channel_id?'selected':''}>[${esc(c.target_market.toUpperCase())}] ${esc(c.channel_name)}</option>`).join("")}
            </select>
            <select onchange="CM_FILTER_INTENT=this.value;loadAndRenderComments()">
              <option value="">Mọi nhóm ý kiến (${ins.total_genuine_comments || 0})</option>
              <option value="topic_request" ${CM_FILTER_INTENT==='topic_request'?'selected':''}>💡 Yêu cầu chủ đề mới (${ins.intent_breakdown.topic_request || 0})</option>
              <option value="question_debate" ${CM_FILTER_INTENT==='question_debate'?'selected':''}>❓ Câu hỏi / Tranh luận (${ins.intent_breakdown.question_debate || 0})</option>
              <option value="feedback_critique" ${CM_FILTER_INTENT==='feedback_critique'?'selected':''}>🛠 Góp ý kỹ thuật / Sửa lỗi (${ins.intent_breakdown.feedback_critique || 0})</option>
              <option value="praise" ${CM_FILTER_INTENT==='praise'?'selected':''}>❤️ Khen ngợi (${ins.intent_breakdown.praise || 0})</option>
            </select>
            <select onchange="CM_FILTER_REPLY=this.value;loadAndRenderComments()">
              <option value="">Mọi trạng thái trả lời</option>
              <option value="needs_reply" ${CM_FILTER_REPLY==='needs_reply'?'selected':''}>⚡ Ưu tiên cần trả lời (${ins.needs_reply_count || 0})</option>
              <option value="replied" ${CM_FILTER_REPLY==='replied'?'selected':''}>✓ Đã trả lời (${ins.replied_count || 0})</option>
            </select>
            <input type="text" id="manualCommentVideoUrl" placeholder="Hoặc dán link YouTube bất kỳ để kéo comment ngay..." style="flex:1;min-width:240px;" />
            <button class="btn-primary" onclick="syncCommentsNow(document.getElementById('manualCommentVideoUrl').value)">📥 Kéo Link Này</button>
          </div>
        </div>

        <!-- 3-Column Executive Insights -->
        <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:16px;">
          <div class="panel">
            <div class="panel-title" style="color:var(--amber);margin-bottom:8px;">💡 Khán Giả Đang Muốn Xem Gì Tiếp? (${(ins.what_viewers_want_next || []).length})</div>
            ${(ins.what_viewers_want_next || []).length ? ins.what_viewers_want_next.map(x => `
              <div style="background:var(--bg);border:1px solid var(--border);border-radius:6px;padding:8px;margin-bottom:6px;font-size:12px;">
                <div class="vi-gloss-box" style="margin:0 0 6px 0;">🇻🇳 ${esc(x.text_vi)}</div>
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <span class="muted">${esc(x.channel_id)} · 👍 ${x.likes}</span>
                  ${x.promoted_idea_id
                    ? `<span class="badge b-published">Đã lưu Idea #${x.promoted_idea_id}</span>`
                    : `<button onclick="promoteCommentIdea('${esc(x.comment_id)}')">➕ Lưu Thành Ý Tưởng Tập Mới</button>`}
                </div>
              </div>
            `).join("") : `<div class="muted">Chưa có yêu cầu chủ đề mới.</div>`}
          </div>

          <div class="panel">
            <div class="panel-title" style="color:#fca5a5;margin-bottom:8px;">🛠 Góp Ý Kỹ Thuật / Nội Dung Cần Chỉnh (${(ins.viewer_critiques_to_fix || []).length})</div>
            ${(ins.viewer_critiques_to_fix || []).length ? ins.viewer_critiques_to_fix.map(x => `
              <div style="background:var(--bg);border:1px solid #7f1d1d;border-radius:6px;padding:8px;margin-bottom:6px;font-size:12px;">
                <div class="vi-gloss-box" style="margin:0 0 4px 0;">🇻🇳 ${esc(x.text_vi)}</div>
                <div class="muted">${esc(x.channel_id)} · Video <code>${esc(x.youtube_video_id)}</code> · 👍 ${x.likes}</div>
              </div>
            `).join("") : `<div class="muted">Không có phàn nàn kỹ thuật/âm thanh nào.</div>`}
          </div>

          <div class="panel">
            <div class="panel-title" style="color:#93c5fd;margin-bottom:8px;">❓ Câu Hỏi & Tranh Luận Đáng Trả Lời (${(ins.hot_questions_and_debates || []).length})</div>
            ${(ins.hot_questions_and_debates || []).length ? ins.hot_questions_and_debates.map(x => `
              <div style="background:var(--bg);border:1px solid var(--border);border-radius:6px;padding:8px;margin-bottom:6px;font-size:12px;">
                <div class="vi-gloss-box" style="margin:0 0 4px 0;">🇻🇳 ${esc(x.text_vi)}</div>
                <div class="muted">${esc(x.channel_id)} · ${esc(x.author)} · 👍 ${x.likes}</div>
              </div>
            `).join("") : `<div class="muted">Chưa có câu hỏi tranh luận.</div>`}
          </div>
        </div>

        <!-- Detailed Comment Stream & Safe Reply Composer -->
        <div style="display:flex;flex-direction:column;gap:10px;">
          ${list.length ? list.map(c => {
            const [iLabel, iBadge] = intentLabelMap[c.intent_category] || [c.intent_category, "b-building"];
            const cid = c.comment_id;
            const suggestions = c.reply_suggestions || [];
            const defaultReply = c.our_reply_text || (suggestions[0] ? suggestions[0].reply_text : "");
            return `
              <div class="panel">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:6px;">
                  <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                    <span class="badge b-ch">${esc(c.channel_id)} (${esc((c.channel_language || 'vi').toUpperCase())})</span>
                    <span class="badge ${iBadge}">${esc(iLabel)}</span>
                    <b>${esc(c.author || 'Khán giả')}</b>
                    <span class="muted">👍 ${c.likes} · 💬 ${c.reply_count} · Video: <a href="https://youtu.be/${esc(c.youtube_video_id)}" target="_blank" style="color:#93c5fd;">${esc(c.youtube_video_id)}</a></span>
                  </div>
                  <div style="display:flex;gap:6px;align-items:center;">
                    <span class="badge ${c.reply_status === 'replied' ? 'b-published' : (c.reply_status === 'needs_reply' ? 'b-scheduled' : 'b-building')}">${esc(c.reply_status)}</span>
                    ${!c.promoted_idea_id ? `<button onclick="promoteCommentIdea('${esc(cid)}')">💡 Lưu thành Idea</button>` : `<span class="badge b-published">Idea #${c.promoted_idea_id}</span>`}
                  </div>
                </div>

                <div style="font-size:13.5px;padding:6px 10px;background:var(--bg);border-radius:6px;border:1px solid var(--border);">
                  ${esc(c.text_original)}
                </div>
                ${(c.channel_language !== "vi" && c.text_vi_translated) ? `
                  <div class="vi-gloss-box">
                    <b>🇻🇳 Dịch nghĩa Tiếng Việt cho bạn hiểu (Khóa chuột chống copy nhầm):</b> ${esc(c.text_vi_translated)}
                  </div>
                ` : ""}

                <!-- Reply Composer -->
                <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--border);">
                  <div class="muted" style="margin-bottom:6px;">
                    <b>Soạn phản hồi chuẩn ngôn ngữ [${esc((c.channel_language || 'vi').toUpperCase())}]</b> (Chọn mẫu chuẩn giọng kênh bên dưới hoặc gõ ý bằng Tiếng Việt để dịch tự động):
                  </div>
                  <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;">
                    ${suggestions.map(s => `
                      <button onclick="document.getElementById('replyBox_${esc(cid)}').value = ${JSON.stringify(s.reply_text)}; document.getElementById('backVi_${esc(cid)}').textContent = '🇻🇳 Nghĩa mẫu: ' + ${JSON.stringify(s.vi_meaning)};">
                        ✨ ${esc(s.label)}
                      </button>
                    `).join("")}
                  </div>
                  ${c.channel_language !== "vi" ? `
                    <div style="display:flex;gap:6px;margin-bottom:6px;">
                      <input type="text" id="viIdea_${esc(cid)}" style="flex:1;" placeholder="Gõ ý bạn muốn trả lời bằng Tiếng Việt tại đây -> bấm Dịch sang ${esc(c.channel_language.toUpperCase())}..." />
                      <button class="btn-amber" onclick="translateReplyIdeaVi('${esc(cid)}', '${esc(c.channel_id)}')">🌐 Dịch Chuẩn & Kiểm Định</button>
                    </div>
                  ` : ""}
                  <textarea id="replyBox_${esc(cid)}" rows="2" style="width:100%;margin-bottom:4px;">${esc(defaultReply)}</textarea>
                  <div id="backVi_${esc(cid)}" class="vi-subgloss" style="padding-left:0;margin-bottom:8px;">
                    ${suggestions[0] ? '🇻🇳 Nghĩa câu đang chọn: ' + esc(suggestions[0].vi_meaning) : ''}
                  </div>
                  <div style="display:flex;gap:8px;flex-wrap:wrap;">
                    <button class="btn-primary" onclick="copyText(document.getElementById('replyBox_${esc(cid)}').value, 'Đã copy câu trả lời sạch')">📋 Copy Câu Trả Lời Sạch</button>
                    <button class="btn-emerald" onclick="sendOrMarkReply('${esc(cid)}', 'api')">🚀 Gửi Trả Lời Qua YouTube API</button>
                    <button onclick="sendOrMarkReply('${esc(cid)}', 'mark_replied')">✓ Đánh Dấu Đã Trả Lời Trên Studio</button>
                    <button onclick="sendOrMarkReply('${esc(cid)}', 'ignore')">Bỏ qua</button>
                  </div>
                </div>
              </div>
            `;
          }).join("") : `<div class="panel"><span class="muted">Chưa có bình luận nào. Hãy bấm <b>🔄 Quét Bình Luận Mọi Video Đã Đăng</b> hoặc dán 1 link YouTube lên thanh công cụ phía trên!</span></div>`}
        </div>
      `;
    }

    // ---------------- VIEW 4: AUDIT LOG ----------------
    async function loadAndRenderAudit() {
      const res = await fetch("/api/audit-logs").then(r => r.json());
      AUDIT_LOGS = res.logs || [];
      const box = document.getElementById("viewAudit");
      box.innerHTML = `
        <div class="panel">
          <div class="panel-title" style="margin-bottom:10px;">🛡 Nhật Ký Kiểm Toán Xuất Bản & Lịch Sử Chặn Trùng / Sai Kênh</div>
          ${AUDIT_LOGS.length ? `
            <table class="audit-tbl">
              <thead>
                <tr><th>Thời gian</th><th>Sự kiện</th><th>Kênh</th><th>Tập (Episode Key)</th><th>Chi tiết</th></tr>
              </thead>
              <tbody>
                ${AUDIT_LOGS.map(l => {
                  const isBlock = (l.event_type || "").startsWith("blocked");
                  return `<tr style="${isBlock ? 'background:#2a0a0a;color:#fecaca;' : ''}">
                    <td style="white-space:nowrap;">${esc(l.created_at)}</td>
                    <td><b>${esc(l.event_type)}</b></td>
                    <td><code>${esc(l.channel_id || '-')}</code></td>
                    <td><code>${esc(l.episode_key || '-')}</code></td>
                    <td>${esc(l.detail)}</td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          ` : `<div class="muted">Chưa có bản ghi kiểm toán nào.</div>`}
        </div>
      `;
    }

    ["filterChannel", "filterSafety", "filterFormat"].forEach(id => {
      document.getElementById(id).addEventListener("change", renderList);
    });
    document.getElementById("searchBox").addEventListener("input", renderList);

    reloadAll();
  </script>
</body>
</html>
"""
