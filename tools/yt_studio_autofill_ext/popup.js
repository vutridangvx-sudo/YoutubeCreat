/**
 * SVP YouTube Studio Publisher, Language/Thumbnail Verifier & Live Form Inspector (`popup.js`)
 *
 * Designed specifically so operators who do NOT read Japanese (`ja`) or Polish (`pl`)
 * never paste wrong-language text, never pick the wrong thumbnail, and can verify the
 * live YouTube Studio form with 1 click before hitting Save/Schedule.
 */

const HUB_BASE = "http://127.0.0.1:8787";

let BRIDGE_ONLINE = false;
let CHANNELS = [];
let EPISODES = [];
let CURRENT_EP = null;
let STUDIO_TAB_IDENTITY = { studio_uc_id: "", studio_channel_title: "", on_studio: false };
let SELECTED_TITLE_IDX = 0;
let OVERRIDE_DUP_LOCK = false;
let CURRENT_TAB = "meta";
let LAST_FILL_MSG = "";
let LAST_FILL_ERR = false;
let LIVE_INSPECT_RESULT = null;
let EXT_COMMENTS = [];
let EXT_INSIGHTS = null;

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(window._svpToast);
  window._svpToast = setTimeout(() => {
    el.style.display = "none";
  }, 2200);
}

async function copyText(text, label = "Đã copy") {
  await navigator.clipboard.writeText(text || "");
  showToast(`${label}!`);
}

async function sendToStudioTab(message) {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (!tab || !tab.id || !(tab.url || "").startsWith("https://studio.youtube.com")) {
    return {
      ok: false,
      not_studio: true,
      error: "Tab hiện tại chưa phải là https://studio.youtube.com",
    };
  }
  try {
    return await chrome.tabs.sendMessage(tab.id, message);
  } catch (_) {
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content.js"],
    });
    return await chrome.tabs.sendMessage(tab.id, message);
  }
}

async function refreshStudioTabIdentity() {
  const res = await sendToStudioTab({ type: "SVP_DETECT_CHANNEL" });
  if (res && res.ok && res.studio_identity) {
    STUDIO_TAB_IDENTITY = { ...res.studio_identity, on_studio: true };
  } else {
    STUDIO_TAB_IDENTITY = { studio_uc_id: "", studio_channel_title: "", on_studio: false };
  }
}

function evaluateChannelMatch(ep) {
  if (!ep) return { state: "unknown", blocked: true };
  const binding = ep.channel_binding || {};
  const expectedUc = (binding.bound_yt_channel_id || "").trim();
  const studioUc = (STUDIO_TAB_IDENTITY.studio_uc_id || "").trim();
  const studioTitle = STUDIO_TAB_IDENTITY.studio_channel_title || studioUc;

  if (!STUDIO_TAB_IDENTITY.on_studio) {
    return {
      state: "not_on_studio",
      message: `Hãy mở tab YouTube Studio của kênh [${ep.channel_name}] (${binding.bound_yt_handle || ep.channel_id}).`,
      blocked: true,
    };
  }

  if (studioUc && CHANNELS.length) {
    const ownerCh = CHANNELS.find(
      (c) => c.binding && c.binding.bound_yt_channel_id === studioUc && c.channel_id !== ep.channel_id
    );
    if (ownerCh) {
      return {
        state: "mismatch",
        owner_channel_id: ownerCh.channel_id,
        message:
          `⛔ SAI KÊNH! Tab Studio đang mở [${studioTitle || ownerCh.channel_name}] (thuộc \`${ownerCh.channel_id}\`), ` +
          `nhưng bạn đang chọn video của [${ep.channel_name}] (\`${ep.channel_id}\`)!`,
        blocked: true,
      };
    }
  }

  if (expectedUc && studioUc) {
    if (expectedUc !== studioUc) {
      return {
        state: "mismatch",
        message:
          `⛔ SAI KÊNH! Video thuộc [${ep.channel_name}] (UC khóa: ${expectedUc}), ` +
          `nhưng Tab Studio đang mở [${studioTitle}] (${studioUc})!`,
        blocked: true,
      };
    }
    return {
      state: "matched",
      message: `✅ ĐÚNG KÊNH: ${studioTitle || ep.channel_name} (${studioUc.slice(0, 12)}...)`,
      blocked: false,
    };
  }

  if (!expectedUc && studioUc) {
    return {
      state: "unbound_can_lock",
      message: `⚠️ Kênh [${ep.channel_id}] chưa khóa mã UC. Tab Studio đang mở: ${studioTitle} (${studioUc.slice(0, 12)}...)`,
      blocked: false,
    };
  }

  return {
    state: "unverified",
    message: `Kênh sở hữu video: [${ep.channel_name}] (${binding.bound_yt_handle || ep.channel_id})`,
    blocked: false,
  };
}

async function lockCurrentStudioChannelToEpisodeChannel() {
  if (!CURRENT_EP || !BRIDGE_ONLINE || !STUDIO_TAB_IDENTITY.studio_uc_id) return;
  const cid = CURRENT_EP.channel_id;
  const res = await fetch(`${HUB_BASE}/api/update-channel-binding`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      channel_id: cid,
      updates: {
        bound_yt_channel_id: STUDIO_TAB_IDENTITY.studio_uc_id,
        bound_yt_title: STUDIO_TAB_IDENTITY.studio_channel_title || CURRENT_EP.channel_name,
      },
    }),
  }).then((r) => r.json());

  if (!res.ok) {
    alert(res.error || "Không thể khóa kênh!");
    return;
  }
  showToast(`Đã khóa cứng ${cid} <-> ${STUDIO_TAB_IDENTITY.studio_uc_id}!`);
  await connectBridge();
}

function normalizeOfflineJson(data, filename) {
  if (data && data.episode_key && Array.isArray(data.title_options)) {
    return data;
  }
  const titles = Array.isArray(data.title_options) && data.title_options.length
    ? data.title_options
    : (data.title ? [data.title] : [filename]);
  const tags = Array.isArray(data.youtube_tags) ? data.youtube_tags : (Array.isArray(data.tags) ? data.tags : []);
  const isLong = (data.video_format || "long_16x9") === "long_16x9";
  const hashtags = (data.hashtags || []).map((h) => String(h).replace(/^#/, ""));
  let desc = (data.video_description || "").trim();
  if (!desc && !isLong) {
    const htLine = hashtags.length ? hashtags.map((h) => `#${h}`).join(" ") : "#Shorts";
    desc = [data.caption || "", htLine].filter(Boolean).join("\n\n");
  }
  const box = data.youtube_studio_elements || {};
  const mkt = data.target_market || data.language || "vi";
  return {
    episode_key: `offline::${data.project_name || filename}::${isLong ? "long" : "short"}`,
    channel_id: data.channel_id || "offline",
    channel_name: data.channel_id || "Offline JSON",
    channel_binding: { bound_yt_channel_id: "", bound_yt_handle: "" },
    target_market: mkt,
    language: data.language || mkt,
    episode_slug: data.project_name || filename,
    stream_type: isLong ? "long" : "short",
    video_format: data.video_format || "long_16x9",
    is_long_16x9: isLong,
    mp4_path: "",
    selected_thumb_path: (data.thumbnail && data.thumbnail.bg_image_path) || "",
    srt_path: "",
    title_options: titles,
    selected_title_index: 0,
    selected_title: titles[0] || "",
    description: desc,
    pinned_comment: data.pinned_comment || "",
    youtube_tags: tags,
    youtube_tags_csv: tags.join(", "),
    made_for_kids: Boolean(data.made_for_kids),
    contains_synthetic_media: Boolean(data.contains_synthetic_media),
    schedule_recommendation: {
      market_label: mkt,
      vn_time_window: "19:30–21:00 giờ VN (UTC+7)",
    },
    studio_elements: {
      publish_schedule: data.publish_schedule || box.publish_schedule || {},
      end_screen: data.end_screen || box.end_screen || {},
      info_cards: data.info_cards || box.info_cards || [],
      video_quizzes: data.video_quizzes || data.quizzes || box.video_quizzes || [],
    },
    companion_posts: data.companion_posts || {},
    param_verification: { passed: true, errors: [], warnings: [], thumbnail_text_layers: data.thumbnail || {} },
    bilingual_vi_guide: { title_glosses_vi: [], thumbnail_gloss_vi: {}, episode_summary_vi: "" },
    publication: { publish_status: "ready", youtube_url: "" },
    safety_guard: { already_uploaded: false, duplicate_mp4_of: [], channel_mismatch_reasons: [] },
  };
}

async function connectBridge() {
  await refreshStudioTabIdentity();
  const dot = document.getElementById("bridgeDot");
  const txt = document.getElementById("bridgeStatusText");
  try {
    const [chRes, epRes] = await Promise.all([
      fetch(`${HUB_BASE}/api/channels`).then((r) => r.json()),
      fetch(`${HUB_BASE}/api/episodes`).then((r) => r.json()),
    ]);
    if (!epRes.ok) throw new Error("Invalid response");
    BRIDGE_ONLINE = true;
    CHANNELS = chRes.channels || [];
    EPISODES = epRes.episodes || [];
    dot.className = "dot online";
    txt.textContent = `Hub Online (${EPISODES.length} luồng · ${CHANNELS.length} kênh)`;

    populateSelectors(epRes.active_episode_key || "");
  } catch (_) {
    BRIDGE_ONLINE = false;
    dot.className = "dot offline";
    txt.textContent = "Hub tắt — dùng Nạp JSON lẻ hoặc bật serve";
    const cached = await chrome.storage.local.get(["svp_offline_ep"]);
    if (cached && cached.svp_offline_ep) {
      CURRENT_EP = cached.svp_offline_ep;
      SELECTED_TITLE_IDX = CURRENT_EP.selected_title_index || 0;
      document.getElementById("hubSelectors").style.display = "none";
      renderEpisode();
    }
  }
}

function populateSelectors(activeKey) {
  const selCh = document.getElementById("selChannel");
  const selEp = document.getElementById("selEpisode");
  document.getElementById("hubSelectors").style.display = "grid";

  const channelIds = [...new Set(EPISODES.map((e) => e.channel_id))];
  let preferredEp = EPISODES.find((e) => e.episode_key === activeKey) || null;
  if (!preferredEp && STUDIO_TAB_IDENTITY.studio_uc_id) {
    const matchedCh = CHANNELS.find(
      (c) => c.binding && c.binding.bound_yt_channel_id === STUDIO_TAB_IDENTITY.studio_uc_id
    );
    if (matchedCh) {
      preferredEp =
        EPISODES.find((e) => e.channel_id === matchedCh.channel_id && e.mp4_exists && !e.safety_guard.already_uploaded) ||
        EPISODES.find((e) => e.channel_id === matchedCh.channel_id) ||
        null;
    }
  }
  if (!preferredEp) preferredEp = EPISODES[0] || null;

  selCh.innerHTML = channelIds
    .map((cid) => `<option value="${esc(cid)}">${esc(cid)}</option>`)
    .join("");
  selCh.value = preferredEp ? preferredEp.channel_id : (channelIds[0] || "");

  function refreshEpisodeDropdown(prefKey = "") {
    const cid = selCh.value;
    const filtered = EPISODES.filter((e) => e.channel_id === cid);
    selEp.innerHTML = filtered
      .map((e) => {
        const fmt = e.is_long_16x9 ? "16:9" : "9:16";
        const sg = e.safety_guard || {};
        const pvErrs = (e.param_verification && e.param_verification.errors) || [];
        let mark = "○";
        if (pvErrs.length) mark = "⛔LỖI NGÔN NGỮ/THUMB";
        else if (sg.duplicate_mp4_of && sg.duplicate_mp4_of.length) mark = "⛔TRÙNG";
        else if (sg.already_uploaded) mark = "🔒ĐÃ ĐĂNG";
        else if (e.mp4_exists) mark = "🟢CHƯA ĐĂNG";
        return `<option value="${esc(e.episode_key)}">${mark} [${fmt}] ${esc(e.episode_slug)}</option>`;
      })
      .join("");

    const chosen = filtered.find((e) => e.episode_key === prefKey) || filtered[0] || null;
    if (chosen) {
      selEp.value = chosen.episode_key;
      CURRENT_EP = chosen;
      SELECTED_TITLE_IDX = chosen.selected_title_index || 0;
      OVERRIDE_DUP_LOCK = false;
      LAST_FILL_MSG = "";
      LIVE_INSPECT_RESULT = null;
    } else {
      CURRENT_EP = null;
    }
    renderEpisode();
  }

  selCh.onchange = () => refreshEpisodeDropdown("");
  selEp.onchange = () => {
    const found = EPISODES.find((e) => e.episode_key === selEp.value);
    if (found) {
      CURRENT_EP = found;
      SELECTED_TITLE_IDX = found.selected_title_index || 0;
      OVERRIDE_DUP_LOCK = false;
      LAST_FILL_MSG = "";
      LIVE_INSPECT_RESULT = null;
      renderEpisode();
    }
  };

  refreshEpisodeDropdown(preferredEp ? preferredEp.episode_key : "");
}

async function runLiveStudioFormInspect() {
  if (!CURRENT_EP) return;
  const res = await sendToStudioTab({
    type: "SVP_INSPECT_STUDIO_FORM",
    expected: {
      language: CURRENT_EP.language || CURRENT_EP.target_market || "vi",
      is_long_16x9: CURRENT_EP.is_long_16x9,
      title_options: CURRENT_EP.title_options || [],
      description: CURRENT_EP.description || "",
      youtube_tags: CURRENT_EP.youtube_tags || [],
    },
  });
  LIVE_INSPECT_RESULT = res;
  renderEpisode();
}

async function triggerStudioScheduleMode() {
  if (!CURRENT_EP) return;
  await refreshStudioTabIdentity();
  const chCheck = evaluateChannelMatch(CURRENT_EP);
  if (chCheck.blocked) {
    LAST_FILL_ERR = true;
    LAST_FILL_MSG = chCheck.message;
    renderEpisode();
    return;
  }
  const pub = CURRENT_EP.publication || {};
  const schedRaw = (pub.scheduled_publish_at || "").trim();
  const timeMatch = schedRaw.match(/(\d{2}:\d{2})/);
  const time24h = timeMatch ? timeMatch[1] : "";
  const expectedUc = (CURRENT_EP.channel_binding && CURRENT_EP.channel_binding.bound_yt_channel_id) || "";

  const res = await sendToStudioTab({
    type: "SVP_SELECT_SCHEDULE",
    payload: {
      expected_uc_id: expectedUc,
      scheduled_publish_at: schedRaw,
      time_24h: time24h,
    },
  });
  if (!res || !res.ok) {
    LAST_FILL_ERR = true;
    LAST_FILL_MSG = (res && res.error) || "Hãy mở cửa sổ Tải video lên / Chế độ hiển thị trên YouTube Studio trước.";
  } else {
    LAST_FILL_ERR = false;
    if (schedRaw) {
      await navigator.clipboard.writeText(schedRaw);
    }
    LAST_FILL_MSG =
      `📅 Đã mở mục Lên lịch (Thời gian chờ)` +
      (res.filled_time ? ` & tự điền giờ ${time24h}` : "") +
      (schedRaw ? ` — Hãy chọn đúng ngày [${schedRaw}] rồi bấm Lên lịch!` : "!");
  }
  renderEpisode();
}

async function triggerStudioAutofill() {
  if (!CURRENT_EP) return;
  await refreshStudioTabIdentity();
  const chCheck = evaluateChannelMatch(CURRENT_EP);
  if (chCheck.blocked) {
    LAST_FILL_ERR = true;
    LAST_FILL_MSG = chCheck.message;
    renderEpisode();
    return;
  }

  const chosenTitle =
    CURRENT_EP.title_options[SELECTED_TITLE_IDX] || CURRENT_EP.selected_title || "";
  const expectedUc = (CURRENT_EP.channel_binding && CURRENT_EP.channel_binding.bound_yt_channel_id) || "";

  const res = await sendToStudioTab({
    type: "SVP_AUTOFILL_STUDIO",
    payload: {
      title: chosenTitle,
      description: CURRENT_EP.description || "",
      youtube_tags: CURRENT_EP.youtube_tags || [],
      made_for_kids: Boolean(CURRENT_EP.made_for_kids),
      contains_synthetic_media: Boolean(CURRENT_EP.contains_synthetic_media),
      expected_uc_id: expectedUc,
      expected_for_inspect: {
        language: CURRENT_EP.language || CURRENT_EP.target_market || "vi",
        is_long_16x9: CURRENT_EP.is_long_16x9,
        title_options: CURRENT_EP.title_options || [],
        description: CURRENT_EP.description || "",
        youtube_tags: CURRENT_EP.youtube_tags || [],
      },
    },
  });

  if (!res || !res.ok) {
    LAST_FILL_ERR = true;
    LAST_FILL_MSG =
      (res && res.error) ||
      ((res && res.report && res.report.notes) || []).join(" ") ||
      "Không tìm thấy ô nhập liệu (hãy mở cửa sổ Tải video lên hoặc trang Chi tiết video).";
    renderEpisode();
    return;
  }

  const r = res.report;
  const parts = [];
  if (r.title) parts.push("Tiêu đề ✓");
  if (r.description) parts.push("Mô tả ✓");
  if (r.kids_flag) parts.push("Not Kids ✓");
  if (r.tags) parts.push(`${r.tags_count} Tags ✓`);
  if (r.altered_content) parts.push("Nhãn AI ✓");
  LAST_FILL_ERR = false;
  LAST_FILL_MSG = "Đã điền tự động (0 copy tay): " + parts.join(" · ");
  if (res.post_inspect) {
    LIVE_INSPECT_RESULT = res.post_inspect;
  }
  if (res.detected && res.detected.youtube_url && CURRENT_EP.publication) {
    CURRENT_EP.publication.youtube_url = CURRENT_EP.publication.youtube_url || res.detected.youtube_url;
  }
  renderEpisode();
}

async function loadExtComments() {
  if (!BRIDGE_ONLINE || !CURRENT_EP) return;
  const r = await fetch(`${HUB_BASE}/api/comments?channel=${encodeURIComponent(CURRENT_EP.channel_id)}`).then((x) => x.json());
  if (r.ok) {
    EXT_COMMENTS = r.comments || [];
    EXT_INSIGHTS = r.insights || null;
  }
}

async function scrapeAndIngestStudioComments() {
  if (!CURRENT_EP) return;
  const scraped = await sendToStudioTab({ type: "SVP_SCRAPE_STUDIO_COMMENTS" });
  if (!scraped || !scraped.ok) {
    showToast("Hãy mở mục Bình luận (Comments) trên YouTube Studio!");
    return;
  }
  if (!scraped.comments || !scraped.comments.length) {
    showToast("Chưa thấy bình luận nào trên trang Studio hiện tại.");
    return;
  }
  if (!BRIDGE_ONLINE) {
    showToast("Hãy bật Publish Hub serve để dịch & phân tích!");
    return;
  }
  await fetch(`${HUB_BASE}/api/comments/ingest-studio`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      channel_id: CURRENT_EP.channel_id,
      studio_uc_id: (scraped.studio_identity && scraped.studio_identity.studio_uc_id) || "",
      comments: scraped.comments,
    }),
  });
  await loadExtComments();
  showToast(`Đã quét & dịch ${scraped.comments.length} bình luận!`);
  renderEpisode();
}

async function fillStudioCommentReply(replyText, expectedLang) {
  const res = await sendToStudioTab({
    type: "SVP_FILL_COMMENT_REPLY",
    payload: { reply_text: replyText, expected_language: expectedLang },
  });
  if (!res || !res.ok) {
    alert((res && res.error) || "Không tìm thấy ô trả lời đang mở!");
    return;
  }
  showToast("Đã điền câu trả lời chuẩn vào ô Studio!");
}

async function syncPublishedBackToHub() {
  if (!CURRENT_EP) return;
  const statusVal = document.getElementById("extStatusSelect").value;
  let urlVal = document.getElementById("extYoutubeUrl").value.trim();
  let studioUc = STUDIO_TAB_IDENTITY.studio_uc_id || "";

  const det = await sendToStudioTab({ type: "SVP_DETECT_VIDEO" });
  if (det && det.ok) {
    if (!urlVal && det.detected && det.detected.youtube_url) {
      urlVal = det.detected.youtube_url;
      document.getElementById("extYoutubeUrl").value = urlVal;
    }
    if (det.studio_identity && det.studio_identity.studio_uc_id) {
      studioUc = det.studio_identity.studio_uc_id;
    }
  }

  if (!BRIDGE_ONLINE) {
    showToast("Đã bắt link! Hãy bật Publish Hub serve để ghi vào SQLite.");
    return;
  }

  const resp = await fetch(`${HUB_BASE}/api/update-record`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      episode_key: CURRENT_EP.episode_key,
      updates: {
        publish_status: statusVal,
        youtube_url: urlVal,
        uploaded_yt_channel_id: studioUc,
        selected_title_index: SELECTED_TITLE_IDX,
      },
    }),
  }).then((r) => r.json());

  if (!resp.ok) {
    alert(resp.error || "Không thể lưu do trùng Video ID hoặc lệch kênh!");
    return;
  }
  showToast("Đã lưu & khóa chống đăng trùng thành công!");
  await connectBridge();
}

function renderEpisode() {
  const box = document.getElementById("mainContent");
  if (!CURRENT_EP) {
    box.innerHTML = `<div class="empty-msg">Chưa chọn tập nào.</div>`;
    return;
  }

  const ep = CURRENT_EP;
  const sg = ep.safety_guard || { already_uploaded: false, duplicate_mp4_of: [], channel_mismatch_reasons: [] };
  const pv = ep.param_verification || { passed: true, errors: [], warnings: [], thumbnail_text_layers: {}, thumbnail_inspection: {} };
  const pvErrs = pv.errors || [];
  const viGuide = ep.bilingual_vi_guide || {};
  const titleGlosses = viGuide.title_glosses_vi || [];
  const thumbLayers = pv.thumbnail_text_layers || {};
  const thumbGloss = viGuide.thumbnail_gloss_vi || {};
  const thumbInsp = pv.thumbnail_inspection || {};

  const chCheck = evaluateChannelMatch(ep);
  const isDupLocked = Boolean(sg.already_uploaded || (sg.duplicate_mp4_of && sg.duplicate_mp4_of.length));
  const autofillDisabled = Boolean(chCheck.blocked || pvErrs.length > 0 || (isDupLocked && !OVERRIDE_DUP_LOCK));

  let chBannerClass = "guard-safe";
  if (chCheck.state === "mismatch" || chCheck.state === "not_on_studio") chBannerClass = "guard-danger";
  else if (chCheck.state === "unbound_can_lock" || chCheck.state === "unverified") chBannerClass = "guard-warn";

  let dupBannerHtml = "";
  if (pvErrs.length) {
    dupBannerHtml = `
      <div class="guard-banner guard-danger" style="margin-top:6px;">
        <b>⛔ CHẶN LỖI NGÔN NGỮ / THUMBNAIL TRONG GÓI GỐC:</b>
        <ul style="margin:3px 0 0 16px;padding:0;">${pvErrs.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
      </div>
    `;
  } else if (sg.duplicate_mp4_of && sg.duplicate_mp4_of.length) {
    dupBannerHtml = `
      <div class="guard-banner guard-danger" style="margin-top:6px;">
        <b>⛔ TRÙNG FILE MP4:</b> Trùng mã vân tay nhị phân với <code>${esc(sg.duplicate_mp4_of.join(", "))}</code>!
      </div>
    `;
  } else if (sg.already_uploaded) {
    dupBannerHtml = `
      <div class="guard-banner guard-warn" style="margin-top:6px;">
        <b>🔒 TẬP NÀY ĐÃ ĐĂNG (${esc(ep.publication.publish_status)}):</b>
        ${ep.publication.youtube_url ? `<code>${esc(ep.publication.youtube_url)}</code>` : ""}
        <label style="display:flex;align-items:center;gap:5px;margin-top:4px;cursor:pointer;">
          <input type="checkbox" id="chkOverrideDup" ${OVERRIDE_DUP_LOCK ? "checked" : ""} />
          <span>Mở khóa để điền lại tập đã đăng này</span>
        </label>
      </div>
    `;
  }

  let liveInspectHtml = "";
  if (LIVE_INSPECT_RESULT) {
    if (!LIVE_INSPECT_RESULT.ok) {
      liveInspectHtml = `<div class="guard-banner guard-danger" style="margin-top:6px;">${esc(LIVE_INSPECT_RESULT.error)}</div>`;
    } else {
      const li = LIVE_INSPECT_RESULT;
      const cls = li.errors.length ? "guard-danger" : (li.warnings.length ? "guard-warn" : "guard-safe");
      liveInspectHtml = `
        <div class="guard-banner ${cls}" style="margin-top:6px;">
          <b>${li.errors.length ? "⛔ PHÁT HIỆN LỖI TRÊN FORM STUDIO ĐANG MỞ:" : "✅ ĐÃ SOÁT FORM STUDIO HIỆN TẠI:"}</b>
          ${li.errors.map((x) => `<div style="margin-top:2px;">• ${esc(x)}</div>`).join("")}
          ${li.warnings.map((x) => `<div style="margin-top:2px;">• ${esc(x)}</div>`).join("")}
          ${li.checks.map((x) => `<div style="margin-top:2px;">• ${esc(x)}</div>`).join("")}
        </div>
      `;
    }
  }

  const quizzes = (ep.studio_elements && ep.studio_elements.video_quizzes) || [];
  const cards = (ep.studio_elements && ep.studio_elements.info_cards) || [];
  const endScreen = (ep.studio_elements && ep.studio_elements.end_screen) || {};
  const schedRec = ep.schedule_recommendation || {};
  const cp = ep.companion_posts || {};

  let tabBody = "";
  if (CURRENT_TAB === "meta") {
    tabBody = `
      ${(ep.language && ep.language !== "vi") ? `
        <div class="vi-readonly">
          <b>🇻🇳 ĐỐI CHIẾU TIẾNG VIỆT (Chỉ đọc — khóa chuột chống copy nhầm):</b>
          ${viGuide.episode_summary_vi ? `<div style="margin-top:3px;">• <b>Nội dung:</b> ${esc(viGuide.episode_summary_vi.slice(0, 185))}...</div>` : ""}
          ${(thumbLayers.kicker || thumbLayers.highlight_metric || thumbLayers.headline) ? `
            <div style="margin-top:3px;">
              • <b>Chữ trên Thumbnail (${thumbInsp.width ? thumbInsp.width + 'x' + thumbInsp.height : '16:9'}):</b>
              [${esc(thumbLayers.kicker || '')}] <b>${esc(thumbLayers.highlight_metric || '')}</b> ${esc(thumbLayers.headline || '')}
              ${(thumbGloss.highlight_metric || thumbGloss.headline) ? ` → <i>(${esc(thumbGloss.highlight_metric || '')} · ${esc(thumbGloss.headline || '')})</i>` : ""}
            </div>
          ` : ""}
        </div>
      ` : ""}

      <div class="card">
        <div class="card-title">
          <span>Chọn Tiêu Đề [${esc((ep.language || 'vi').toUpperCase())}] (Bấm nút, đừng bôi đen!)</span>
          <button data-copy="${esc(ep.title_options[SELECTED_TITLE_IDX] || '')}" data-label="Đã copy Tiêu đề sạch">Copy Sạch</button>
        </div>
        ${ep.title_options.map((t, idx) => `
          <div class="radio-row ${idx === SELECTED_TITLE_IDX ? 'active' : ''}" data-title-idx="${idx}" style="flex-direction:column;">
            <div style="display:flex;align-items:flex-start;gap:6px;">
              <input type="radio" name="extTitle" ${idx === SELECTED_TITLE_IDX ? 'checked' : ''} />
              <span><b>#${idx + 1}</b> (${t.length}c): ${esc(t)}</span>
            </div>
            ${titleGlosses[idx] ? `<div class="vi-sub">🇻🇳 Nghĩa: ${esc(titleGlosses[idx])}</div>` : ""}
          </div>
        `).join("")}
      </div>

      <div class="card">
        <div class="card-title">
          <span>Copy Đường Dẫn Tệp Đúng Của Tập Này</span>
          <span class="muted">${thumbInsp.width ? `${thumbInsp.width}x${thumbInsp.height}` : ""}</span>
        </div>
        <div class="copy-grid">
          <button data-copy="${esc(ep.mp4_path)}" data-label="Đã copy MP4 Path" ${!ep.mp4_path ? 'disabled' : ''}>📹 MP4 Path</button>
          <button data-copy="${esc(ep.selected_thumb_path)}" data-label="Đã copy Thumb Path" ${!ep.selected_thumb_path ? 'disabled' : ''}>🖼 Thumb Path</button>
          <button data-copy="${esc(ep.srt_path)}" data-label="Đã copy SRT Path" ${!ep.srt_path ? 'disabled' : ''}>💬 SRT Path</button>
        </div>
      </div>

      <div class="card">
        <div class="card-title">
          <span>Mô Tả (${(ep.description || '').length}/5000) & Tags (${(ep.youtube_tags || []).length})</span>
          <div style="display:flex;gap:4px;">
            <button data-copy="${esc(ep.description)}" data-label="Đã copy Mô tả sạch">Copy Mô Tả</button>
            <button data-copy="${esc(ep.youtube_tags_csv)}" data-label="Đã copy Tags sạch">Copy Tags</button>
          </div>
        </div>
        <textarea readonly rows="3">${esc(ep.description)}</textarea>
        ${ep.pinned_comment ? `
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;margin-bottom:3px;">
            <span class="muted">Bình luận ghim (nút Copy sạch):</span>
            <button data-copy="${esc(ep.pinned_comment)}" data-label="Đã copy Pinned Comment">Copy Ghim</button>
          </div>
          <textarea readonly rows="2">${esc(ep.pinned_comment)}</textarea>
        ` : ""}
      </div>
    `;
  } else if (CURRENT_TAB === "elements") {
    tabBody = `
      <div class="card">
        <div class="card-title"><span>Lịch Giờ Vàng & End Screen</span></div>
        <div class="muted">Thị trường: <b>${esc(schedRec.market_label || ep.target_market)}</b></div>
        <div style="margin:3px 0;">Giờ VN (UTC+7): <b style="color:var(--amber)">${esc(schedRec.vn_time_window || '')}</b></div>
        ${ep.is_long_16x9
          ? `<div class="muted">End Screen: <b style="color:var(--text)">${esc(endScreen.computed_window || '15s cuối')}</b></div>`
          : `<div class="muted">Shorts Related Video: <b style="color:var(--emerald)">Trỏ về tập 16:9 cùng slug (${esc(ep.episode_slug)})</b></div>`
        }
      </div>

      <div class="card">
        <div class="card-title"><span>Câu Đố Vui (Video Quizzes: ${quizzes.length})</span></div>
        ${quizzes.length ? quizzes.map((q, qi) => `
          <div style="margin-bottom:8px;">
            <div style="display:flex;justify-content:space-between;gap:5px;margin-bottom:4px;">
              <span><b>#${qi + 1} [${esc(q.time)}]</b> ${esc(q.question)}</span>
              <button data-copy="${esc(q.question)}" data-label="Đã copy Câu hỏi">Copy</button>
            </div>
            ${(q.options || []).map((opt, oi) => `
              <div class="quiz-opt ${oi === q.correct_index ? 'correct' : ''}">
                <span>${oi === q.correct_index ? '✓ (ĐÁP ÁN ĐÚNG) ' : ''}${esc(opt)} (${opt.length}/80)</span>
                <button data-copy="${esc(opt)}" data-label="Đã copy Đáp án">Copy</button>
              </div>
            `).join("")}
            ${q.explanation ? `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:5px;margin-top:3px;">
                <span class="muted">Giải thích (${q.explanation.length}/500)</span>
                <button data-copy="${esc(q.explanation)}" data-label="Đã copy Giải thích">Copy Giải Thích</button>
              </div>
            ` : ""}
          </div>
        `).join("") : `<div class="muted">Không có video_quizzes trong tập này.</div>`}
      </div>

      <div class="card">
        <div class="card-title"><span>Thẻ Thông Tin Chữ (i) (${cards.length})</span></div>
        ${cards.length ? cards.map((c) => `
          <div class="quiz-opt">
            <span><code>${esc(c.time)}</code> · ${esc(c.teaser_text || c.custom_message || '')}</span>
            <button data-copy="${esc(c.teaser_text || '')}" data-label="Đã copy Teaser">Copy</button>
          </div>
        `).join("") : `<div class="muted">Không có info_cards riêng.</div>`}
      </div>
    `;
  } else if (CURRENT_TAB === "comments") {
    const ins = EXT_INSIGHTS || { needs_reply_count: 0, intent_breakdown: {} };
    tabBody = `
      <div class="card">
        <div class="card-title">
          <span>💬 Bình Luận Kênh [${esc(ep.channel_id)}]</span>
          <button id="btnScrapeStudioComments" style="background:#059669;border-color:#10b981;color:#fff;">📥 Quét Trang Studio Này</button>
        </div>
        <div class="muted">
          Cần trả lời: <b style="color:var(--amber)">${ins.needs_reply_count || 0}</b> ·
          Đòi chủ đề mới: <b>${(ins.intent_breakdown && ins.intent_breakdown.topic_request) || 0}</b> ·
          Góp ý kỹ thuật: <b>${(ins.intent_breakdown && ins.intent_breakdown.feedback_critique) || 0}</b>
        </div>
      </div>
      ${EXT_COMMENTS.length ? EXT_COMMENTS.slice(0, 12).map((c) => {
        const sug = (c.reply_suggestions && c.reply_suggestions[0]) || null;
        return `
          <div class="card">
            <div style="display:flex;justify-content:space-between;margin-bottom:3px;">
              <b>${esc(c.author || 'Khán giả')} · 👍 ${c.likes}</b>
              <span class="muted"><code>${esc(c.intent_category)}</code></span>
            </div>
            <div style="font-size:12px;">${esc(c.text_original)}</div>
            ${(c.channel_language !== "vi" && c.text_vi_translated) ? `
              <div class="vi-readonly">🇻🇳 <b>Nghĩa Việt:</b> ${esc(c.text_vi_translated)}</div>
            ` : ""}
            ${sug ? `
              <div style="margin-top:6px;">
                <div class="vi-sub" style="padding-left:0;margin-bottom:4px;">💡 Mẫu trả lời (${esc(sug.label)}): <i>${esc(sug.vi_meaning)}</i></div>
                <div style="display:flex;gap:5px;">
                  <button data-fill-reply="${esc(sug.reply_text)}" data-lang="${esc(c.channel_language || 'vi')}" style="flex:1;background:#1d4ed8;border-color:#3b82f6;color:#fff;">
                    💬 Điền Vào Ô Trả Lời Studio
                  </button>
                  <button data-copy="${esc(sug.reply_text)}" data-label="Đã copy câu trả lời">Copy</button>
                </div>
              </div>
            ` : ""}
          </div>
        `;
      }).join("") : `<div class="empty-msg">Mở mục <b>Bình luận (Comments)</b> trên YouTube Studio rồi bấm <b>📥 Quét Trang Studio Này</b> (hoặc mở tab 💬 trên Hub Web).</div>`}
    `;
  } else {
    const poll = cp.youtube_community_poll || {};
    tabBody = `
      <div class="card">
        <div class="card-title"><span>Đánh Dấu Đã Đăng & Khóa Chống Đăng Trùng</span></div>
        <div style="display:grid;grid-template-columns:130px 1fr;gap:5px;margin-bottom:6px;">
          <select id="extStatusSelect">
            <option value="scheduled" ${ep.publication.publish_status === 'scheduled' ? 'selected' : ''}>scheduled</option>
            <option value="published" ${ep.publication.publish_status === 'published' ? 'selected' : ''}>published</option>
            <option value="uploaded_private" ${ep.publication.publish_status === 'uploaded_private' ? 'selected' : ''}>uploaded_private</option>
            <option value="uploaded_unlisted" ${ep.publication.publish_status === 'uploaded_unlisted' ? 'selected' : ''}>uploaded_unlisted</option>
          </select>
          <input type="text" id="extYoutubeUrl" placeholder="Tự bắt link từ tab Studio..." value="${esc(ep.publication.youtube_url || '')}" />
        </div>
        <button class="btn-sync" id="btnSyncStudioBack" ${chCheck.state === 'mismatch' ? 'disabled' : ''}>
          ✅ Bắt Link Từ Tab Studio & Khóa Đã Đăng Về DB
        </button>
      </div>

      <div class="card">
        <div class="card-title"><span>Bài Đăng Đi Kèm (Companion Kit — Nút Copy Sạch)</span></div>
        <div style="display:flex;flex-wrap:wrap;gap:5px;">
          ${cp.youtube_community_text ? `<button data-copy="${esc(cp.youtube_community_text)}" data-label="Đã copy Community Post">Community Text</button>` : ""}
          ${poll.question ? `<button data-copy="${esc(poll.question)}" data-label="Đã copy Câu hỏi Poll">Poll Question</button>` : ""}
          ${(poll.options || []).map((po, pi) => `<button data-copy="${esc(po)}" data-label="Đã copy Poll #${pi + 1}">Poll #${pi + 1}</button>`).join("")}
          ${cp.facebook_short ? `<button data-copy="${esc(cp.facebook_short)}" data-label="Đã copy Facebook">Facebook</button>` : ""}
          ${cp.threads ? `<button data-copy="${esc(cp.threads)}" data-label="Đã copy Threads">Threads</button>` : ""}
          ${cp.x_post ? `<button data-copy="${esc(cp.x_post)}" data-label="Đã copy X">X / Twitter</button>` : ""}
        </div>
      </div>
    `;
  }

  box.innerHTML = `
    <div class="card">
      <div class="guard-banner ${chBannerClass}">
        <div>${esc(chCheck.message)}</div>
        ${chCheck.state === "unbound_can_lock" && BRIDGE_ONLINE ? `
          <button id="btnLockChannelUc" style="margin-top:5px;width:100%;background:#b45309;border-color:#f59e0b;color:#fff;">
            🔒 Khóa Cứng Kênh [${esc(ep.channel_id)}] Với Kênh Studio Này
          </button>
        ` : ""}
        ${chCheck.state === "mismatch" && chCheck.owner_channel_id ? `
          <button id="btnSwitchToTabChannel" data-owner-ch="${esc(chCheck.owner_channel_id)}" style="margin-top:5px;width:100%;">
            🔄 Chuyển sang danh sách video của kênh [${esc(chCheck.owner_channel_id)}]
          </button>
        ` : ""}
      </div>

      ${dupBannerHtml}

      ${(ep.publication && ep.publication.scheduled_publish_at) ? `
        <div style="margin-top:6px;padding:6px 8px;border-radius:6px;background:#1e293b;border:1px solid #f59e0b;font-size:12px;display:flex;justify-content:space-between;align-items:center;">
          <span>🕒 Mốc chờ phát đề xuất: <b style="color:#fbbf24">${esc(ep.publication.scheduled_publish_at)}</b> (giờ VN)</span>
          <button data-copy="${esc(ep.publication.scheduled_publish_at)}" data-label="Đã copy ngày giờ chờ phát">Copy</button>
        </div>
      ` : ""}

      <button class="btn-autofill" id="btnRunAutofill" style="margin-top:8px;" ${autofillDisabled ? "disabled" : ""}>
        ${chCheck.state === "mismatch"
          ? "⛔ ĐÃ KHÓA: ĐANG MỞ SAI KÊNH YOUTUBE STUDIO!"
          : (pvErrs.length
              ? "⛔ ĐÃ KHÓA: LỖI NGÔN NGỮ / THUMBNAIL TRONG GÓI"
              : (isDupLocked && !OVERRIDE_DUP_LOCK
                  ? "🔒 ĐÃ KHÓA: VIDEO NÀY ĐÃ ĐĂNG / TRÙNG MP4"
                  : "⚡ B1: Tự Điền Tiêu Đề + Mô Tả + Tags + Soát Lỗi"))}
      </button>

      <button id="btnSelectSchedule" style="margin-top:6px;width:100%;padding:7px 10px;border-radius:6px;font-weight:700;background:#0f766e;border:1px solid #14b8a6;color:#fff;cursor:pointer;" ${autofillDisabled ? "disabled" : ""}>
        📅 B2: Mở Mục 'Lên Lịch (Thời Gian Chờ)' ${(ep.publication && ep.publication.scheduled_publish_at) ? `(${esc(ep.publication.scheduled_publish_at)})` : ""}
      </button>

      <button class="btn-inspect" id="btnInspectForm" ${!STUDIO_TAB_IDENTITY.on_studio ? "disabled" : ""}>
        🔍 Giám Sát Toàn Bộ Ô Trên YouTube Studio Trước Khi Lưu
      </button>

      ${LAST_FILL_MSG ? `<div class="status-box ${LAST_FILL_ERR ? 'err' : ''}">${esc(LAST_FILL_MSG)}</div>` : ""}
      ${liveInspectHtml}
    </div>

    <div class="tabs">
      <button class="tab-btn ${CURRENT_TAB === 'meta' ? 'active' : ''}" data-tab="meta">1. Metadata</button>
      <button class="tab-btn ${CURRENT_TAB === 'elements' ? 'active' : ''}" data-tab="elements">2. Quiz & Thẻ</button>
      <button class="tab-btn ${CURRENT_TAB === 'comments' ? 'active' : ''}" data-tab="comments">3. 💬 Comment</button>
      <button class="tab-btn ${CURRENT_TAB === 'manage' ? 'active' : ''}" data-tab="manage">4. Khóa Đăng</button>
    </div>

    ${tabBody}
  `;

  document.getElementById("btnRunAutofill").onclick = triggerStudioAutofill;
  const schedBtn = document.getElementById("btnSelectSchedule");
  if (schedBtn) schedBtn.onclick = triggerStudioScheduleMode;
  document.getElementById("btnInspectForm").onclick = runLiveStudioFormInspect;

  const lockBtn = document.getElementById("btnLockChannelUc");
  if (lockBtn) lockBtn.onclick = lockCurrentStudioChannelToEpisodeChannel;

  const switchBtn = document.getElementById("btnSwitchToTabChannel");
  if (switchBtn) {
    switchBtn.onclick = () => {
      const ownerId = switchBtn.getAttribute("data-owner-ch");
      const selCh = document.getElementById("selChannel");
      if (selCh && ownerId) {
        selCh.value = ownerId;
        selCh.onchange();
      }
    };
  }

  const chkOv = document.getElementById("chkOverrideDup");
  if (chkOv) {
    chkOv.onchange = () => {
      OVERRIDE_DUP_LOCK = chkOv.checked;
      renderEpisode();
    };
  }

  box.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.onclick = async () => {
      CURRENT_TAB = btn.getAttribute("data-tab");
      if (CURRENT_TAB === "comments") {
        await loadExtComments();
      }
      renderEpisode();
    };
  });

  const scrapeBtn = document.getElementById("btnScrapeStudioComments");
  if (scrapeBtn) scrapeBtn.onclick = scrapeAndIngestStudioComments;

  box.querySelectorAll("[data-fill-reply]").forEach((btn) => {
    btn.onclick = () => {
      fillStudioCommentReply(
        btn.getAttribute("data-fill-reply") || "",
        btn.getAttribute("data-lang") || "vi"
      );
    };
  });

  box.querySelectorAll("[data-title-idx]").forEach((row) => {
    row.onclick = () => {
      SELECTED_TITLE_IDX = Number(row.getAttribute("data-title-idx") || 0);
      renderEpisode();
    };
  });

  box.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      copyText(btn.getAttribute("data-copy") || "", btn.getAttribute("data-label") || "Đã copy");
    };
  });

  const syncBtn = document.getElementById("btnSyncStudioBack");
  if (syncBtn) syncBtn.onclick = syncPublishedBackToHub;
}

document.getElementById("btnOpenDashboard").onclick = () => {
  chrome.tabs.create({ url: HUB_BASE });
};

document.getElementById("btnOpenSidePanel").onclick = () => {
  chrome.runtime.sendMessage({ type: "SVP_OPEN_SIDE_PANEL" }, (res) => {
    if (res && res.ok) window.close();
  });
};

document.getElementById("fileInputJson").onchange = async (ev) => {
  const file = ev.target.files && ev.target.files[0];
  if (!file) return;
  try {
    const txt = await file.text();
    const raw = JSON.parse(txt);
    CURRENT_EP = normalizeOfflineJson(raw, file.name);
    SELECTED_TITLE_IDX = 0;
    OVERRIDE_DUP_LOCK = false;
    LIVE_INSPECT_RESULT = null;
    await chrome.storage.local.set({ svp_offline_ep: CURRENT_EP });
    renderEpisode();
    showToast("Đã nạp gói JSON thành công!");
  } catch (err) {
    alert("File JSON không hợp lệ: " + err);
  }
};

connectBridge();
