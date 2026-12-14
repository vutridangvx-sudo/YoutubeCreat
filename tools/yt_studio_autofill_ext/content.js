/**
 * SVP YouTube Studio Autofill, Channel Interlock & Live Form Inspector (`content.js`)
 *
 * 1. Detects active YouTube Studio Channel (`UC...` + Name) to block wrong-channel mistakes.
 * 2. Fills Title, Description, Kids flag, Altered Content & Tags cleanly.
 * 3. `SVP_INSPECT_STUDIO_FORM`: Reads back what is ACTUALLY currently inside YouTube Studio's
 *    Title, Description, Thumbnail slot, Kids radio, and Tag chips to catch manual copy-paste
 *    mistakes, Vietnamese leaks in foreign channels (`ja`/`pl`), or wrong-episode text!
 */

(() => {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // Strictly Vietnamese-exclusive diacritics (excludes single `ó` used in Polish)
  const VI_EXCLUSIVE_RE =
    /[ăâđơưĂÂĐƠƯảẩẫậắằẳẵặẻểễệỉịỏổỗộớờởỡợủửữựỷỵỹẢẨẪẬẮẰẲẴẶẺỂỄỆỈỊỎỔỖỘỚỜỞỠỢỦỬỮỰỶỴỸ]/;
  const VI_LABEL_RE = /\b(dịch\s*việt|tiêu\s*đề|phương\s*án|mô\s*tả|ký\s*tự|bình\s*luận\s*ghim)\b/i;
  const JA_KANA_RE = /[\u3040-\u309f\u30a0-\u30ff]/;
  const CJK_RE = /[\u3040-\u30ff\u4e00-\u9fff]/;
  const HANGUL_RE = /[\uac00-\ud7af]/;
  const PL_DIACRITIC_RE = /[ąćęłńśźżĄĆĘŁŃŚŹŻ]/;
  const LEADING_BULLET_RE = /^(?:[-*•]\s+|(?:\d+[.)]|#\d+|phương\s*án\s*\w+|tiêu\s*đề\s*\d*|chính)\s*[:-]\s*)/i;

  function queryVisible(selectors, root = document) {
    for (const sel of selectors) {
      const nodes = root.querySelectorAll(sel);
      for (const el of nodes) {
        const rect = el.getBoundingClientRect();
        if (rect.width > 0 && rect.height > 0) {
          return el;
        }
      }
    }
    return null;
  }

  function getActiveEditorRoot() {
    const dialog = document.querySelector("ytcp-uploads-dialog");
    if (dialog && dialog.getBoundingClientRect().height > 0) {
      return dialog;
    }
    const editor = document.querySelector("ytcp-video-metadata-editor");
    if (editor) {
      return editor;
    }
    return document;
  }

  function detectStudioChannelIdentity() {
    let ucId = "";
    const pathMatch = (window.location.pathname || "").match(/\/channel\/(UC[A-Za-z0-9_-]{20,})/);
    if (pathMatch) {
      ucId = pathMatch[1];
    }
    if (!ucId) {
      const chLinks = document.querySelectorAll('a[href*="/channel/UC"]');
      for (const a of chLinks) {
        const m = (a.getAttribute("href") || "").match(/\/channel\/(UC[A-Za-z0-9_-]{20,})/);
        if (m) {
          ucId = m[1];
          break;
        }
      }
    }
    let channelTitle = "";
    const nameEl = queryVisible([
      "ytcp-navigation-drawer #entity-name",
      "#entity-name",
      "ytcp-entity-page-header #entity-name",
    ]);
    if (nameEl && (nameEl.textContent || "").trim()) {
      channelTitle = (nameEl.textContent || "").trim();
    }
    return {
      studio_uc_id: ucId,
      studio_channel_title: channelTitle,
      studio_page_url: window.location.href,
    };
  }

  function checkLanguageString(fieldLabel, text, expectedLang, requireScript = false) {
    const errs = [];
    const val = (text || "").trim();
    if (!val) return errs;
    const lang = (expectedLang || "vi").toLowerCase();

    if (lang !== "vi") {
      if (VI_EXCLUSIVE_RE.test(val) || VI_LABEL_RE.test(val)) {
        errs.push(`⛔ LỌT TIẾNG VIỆT vào ô ${fieldLabel} của kênh [${lang.toUpperCase()}]!`);
      }
    }
    if (lang === "ja") {
      if (HANGUL_RE.test(val)) errs.push(`⛔ Lọt chữ Hàn vào ô ${fieldLabel}!`);
      if (PL_DIACRITIC_RE.test(val)) errs.push(`⛔ Lọt chữ Ba Lan vào ô ${fieldLabel}!`);
      if (requireScript && !JA_KANA_RE.test(val)) {
        errs.push(`⛔ Ô ${fieldLabel} không có chữ Nhật (Hiragana/Katakana)!`);
      }
    } else if (lang === "pl") {
      if (CJK_RE.test(val) || HANGUL_RE.test(val)) {
        errs.push(`⛔ Lọt chữ Á Đông (Nhật/Hán/Hàn) vào ô ${fieldLabel} của kênh Ba Lan!`);
      }
    } else if (lang === "vi") {
      if (CJK_RE.test(val) || PL_DIACRITIC_RE.test(val)) {
        errs.push(`⛔ Lọt chữ ngoại ngữ (Nhật/Ba Lan) vào ô ${fieldLabel} của kênh Việt!`);
      }
    }
    return errs;
  }

  /**
   * Read back all live inputs inside YouTube Studio and verify against expected episode & language rules!
   */
  function inspectLiveStudioForm(expected) {
    const root = getActiveEditorRoot();
    const errors = [];
    const warnings = [];
    const checks = [];

    const lang = (expected.language || "vi").toLowerCase();
    const expectedTitles = Array.isArray(expected.title_options) ? expected.title_options : [];
    const expectedDesc = (expected.description || "").trim();

    // 1. Inspect Title Box
    const titleBox = queryVisible(
      [
        "ytcp-social-suggestions-textbox#title-textarea #textbox[contenteditable='true']",
        "#title-textarea #textbox[contenteditable='true']",
        "ytcp-video-title #textbox[contenteditable='true']",
      ],
      root
    );
    if (!titleBox) {
      return {
        ok: false,
        error: "Không thấy form chi tiết video trên YouTube Studio (hãy mở hộp thoại Upload hoặc bấm Chỉnh sửa 1 video).",
      };
    }

    const liveTitle = (titleBox.innerText || titleBox.textContent || "").trim();
    if (!liveTitle) {
      errors.push("⛔ Ô Tiêu đề trên Studio đang để trống!");
    } else {
      if (/[<>]/.test(liveTitle)) {
        errors.push("⛔ Ô Tiêu đề chứa dấu `<` hoặc `>` bị YouTube cấm!");
      }
      if (LEADING_BULLET_RE.test(liveTitle) || /`|\*\*/.test(liveTitle)) {
        errors.push(`⛔ Ô Tiêu đề dính rác copy-paste (dấu gạch đầu dòng / markdown): "${liveTitle.slice(0, 35)}..."`);
      }
      if ((liveTitle.match(/【[^】]+】/g) || []).length >= 2) {
        errors.push("⛔ Ô Tiêu đề có 2 cụm 【...】 — bạn đã copy dính liền 2 tiêu đề làm một!");
      }
      if (liveTitle.length > 100) {
        errors.push(`⛔ Ô Tiêu đề dài ${liveTitle.length}/100 ký tự (vượt trần YouTube)!`);
      }
      errors.push(...checkLanguageString("Tiêu đề", liveTitle, lang, true));

      if (expectedTitles.length > 0) {
        const exactMatch = expectedTitles.some((t) => t.trim() === liveTitle);
        if (exactMatch) {
          checks.push(`✅ Tiêu đề khớp 100% phương án chuẩn (${liveTitle.length} ký tự)`);
        } else {
          warnings.push(
            "⚠️ Tiêu đề trên Studio KHÔNG trùng khít phương án nào của tập đang chọn — kiểm tra xem có dán nhầm tập khác không!"
          );
        }
      }
    }

    // 2. Inspect Description Box
    const descBox = queryVisible(
      [
        "ytcp-social-suggestions-textbox#description-textarea #textbox[contenteditable='true']",
        "#description-textarea #textbox[contenteditable='true']",
        "ytcp-video-description #textbox[contenteditable='true']",
      ],
      root
    );
    const liveDesc = descBox ? (descBox.innerText || descBox.textContent || "").trim() : "";
    if (!liveDesc) {
      errors.push("⛔ Ô Mô tả (Description) trên Studio đang để trống!");
    } else {
      if (/[<>]/.test(liveDesc)) {
        errors.push("⛔ Ô Mô tả chứa dấu `<` hoặc `>` bị YouTube cấm!");
      }
      if (/`|\*\*/.test(liveDesc)) {
        errors.push("⛔ Ô Mô tả còn dính ký tự Markdown (`` ` `` hoặc `**`)!");
      }
      errors.push(...checkLanguageString("Mô tả", liveDesc, lang, true));

      if (expected.is_long_16x9 && !/(?:^|\n)\s*0?0:00\s+/m.test(liveDesc)) {
        warnings.push("⚠️ Mô tả video dài 16:9 chưa có mốc chương `00:00`!");
      }
      if (expectedDesc && liveDesc.slice(0, 32) !== expectedDesc.slice(0, 32)) {
        warnings.push("⚠️ Đoạn mở đầu Mô tả trên Studio khác với gói của tập đang chọn (coi chừng dán nhầm tập/dán nhầm ô Tags)!");
      } else {
        checks.push(`✅ Mô tả khớp đúng tập & đúng ngôn ngữ [${lang.toUpperCase()}] (${liveDesc.length} ký tự)`);
      }
    }

    // 3. Inspect Custom Thumbnail State on Studio
    const thumbSection = root.querySelector(
      "ytcp-video-thumbnail-editor, ytcp-thumbnails-compact-editor, ytcp-video-custom-thumbnail-editor"
    );
    if (thumbSection) {
      const uploadPlaceholder = thumbSection.querySelector(
        "button# StillPickerUploadButton, #upload-button, ytcp-thumbnail-uploader button"
      );
      const customImg = thumbSection.querySelector("img#img-with-fallback, ytcp-thumbnail img");
      const hasSrc = customImg && (customImg.getAttribute("src") || "").length > 10;
      if (hasSrc) {
        checks.push("✅ Đã có ảnh Thumbnail hiển thị trên form Studio");
      } else if (uploadPlaceholder && expected.is_long_16x9) {
        warnings.push("⚠️ Chưa thấy ảnh bìa Custom Thumbnail tải lên trên Studio — đừng quên gắn `thumbnail_16x9.jpg`!");
      }
    }

    // 4. Inspect Made For Kids Radio
    const notMfkRadio = root.querySelector('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]');
    const mfkYesRadio = root.querySelector('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_MFK"]');
    if (mfkYesRadio && mfkYesRadio.getAttribute("aria-checked") === "true") {
      errors.push("⛔ ĐANG TÍCH NHẦM 'Dành cho trẻ em (Made for kids)' — sẽ bị khóa bình luận & mất doanh thu quảng cáo!");
    } else if (notMfkRadio && notMfkRadio.getAttribute("aria-checked") === "true") {
      checks.push("✅ Đã chọn đúng: Không dành cho trẻ em (Not made for kids)");
    } else {
      warnings.push("⚠️ Chưa tích mục Đối tượng người xem (Không dành cho trẻ em)!");
    }

    // 5. Inspect Tags Chips (if expanded)
    const tagChips = root.querySelectorAll("#tags-container ytcp-chip");
    if (tagChips && tagChips.length > 0) {
      const chipTexts = Array.from(tagChips).map((c) => (c.textContent || "").trim());
      for (const ct of chipTexts) {
        errors.push(...checkLanguageString("Thẻ Tags", ct, lang, false));
      }
      checks.push(`✅ Đã gắn ${chipTexts.length} thẻ Tags SEO sạch`);
    } else if ((expected.youtube_tags || []).length > 0) {
      warnings.push("⚠️ Chưa thấy thẻ Tags trong mục Hiện thêm (bấm nút ⚡ Tự Điền để điền tự động).");
    }

    // 6. Supervisor Check: Visibility / Scheduled Mode (Prevent accidental immediate 'Public' publish)
    const publicRadio = root.querySelector('tp-yt-paper-radio-button[name="PUBLIC"]');
    const premiereChk = root.querySelector('ytcp-checkbox-lit#enable-premiere-checkbox[checked], #enable-premiere-checkbox[aria-checked="true"]');
    const schedulerEl = root.querySelector("ytcp-visibility-scheduler");
    const scheduleRadio = root.querySelector(
      '#second-container-expand-button, tp-yt-paper-radio-button[name="SCHEDULE"], #schedule-radio-button'
    );
    const schedulerVisible = schedulerEl && schedulerEl.getBoundingClientRect().height > 0;
    const scheduleChecked =
      schedulerVisible || (scheduleRadio && scheduleRadio.getAttribute("aria-checked") === "true");

    if (publicRadio && publicRadio.getAttribute("aria-checked") === "true" && !scheduleChecked) {
      warnings.push(
        "⚠️ GIÁM SÁT CHẾ ĐỘ CHỜ: Bạn đang tích 'Công khai ngay (Public)' thay vì 'Lên lịch (Schedule / Thời gian chờ)'! Hãy bấm nút 📅 Chuyển Sang Lên Lịch."
      );
    } else if (scheduleChecked) {
      checks.push("✅ Giám sát Chế độ hiển thị: Đã mở đúng chế độ Lên lịch chờ phát (Scheduled)");
    }
    if (premiereChk) {
      warnings.push("⚠️ Đang tích bật 'Đặt làm video Công chiếu (Premiere)' — nên bỏ tích trừ khi bạn định trực Live Chat!");
    }

    return {
      ok: true,
      passed: errors.length === 0,
      errors,
      warnings,
      checks,
      studio_identity: detectStudioChannelIdentity(),
    };
  }

  function fillContentEditableBox(box, text) {
    if (!box) return false;
    box.scrollIntoView({ behavior: "instant", block: "center" });
    box.focus();

    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(box);
    sel.removeAllRanges();
    sel.addRange(range);

    let inserted = false;
    try {
      inserted = document.execCommand("insertText", false, text);
    } catch (_) {
      inserted = false;
    }

    if (!inserted || (box.innerText || "").trim() !== text.trim()) {
      box.textContent = text;
    }

    box.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, data: text, inputType: "insertText" }));
    box.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    box.dispatchEvent(new Event("blur", { bubbles: true, composed: true }));
    return true;
  }

  async function expandShowMoreIfNeeded(root) {
    const tagsProbe = queryVisible(
      ["ytcp-form-input-container#tags-container input#text-input", "#tags-container input"],
      root
    );
    if (tagsProbe) return true;

    const toggleBtn = queryVisible(
      ["ytcp-video-metadata-editor #toggle-button", "ytcp-button#toggle-button", "#toggle-button"],
      root
    );
    if (toggleBtn) {
      toggleBtn.click();
      await sleep(320);
      return true;
    }
    return false;
  }

  async function fillTagsChipBar(root, tagsList, clearExisting = true) {
    if (!Array.isArray(tagsList) || !tagsList.length) {
      return { ok: false, reason: "Không có thẻ youtube_tags" };
    }

    if (clearExisting) {
      const clearBtn = queryVisible(["#tags-container #clear-button", "ytcp-chip-bar #clear-button"], root);
      if (clearBtn) {
        clearBtn.click();
        await sleep(100);
      }
    }

    const input = queryVisible(
      [
        "ytcp-form-input-container#tags-container input#text-input",
        "#tags-container ytcp-chip-bar input#text-input",
        "#tags-container input[aria-label]",
      ],
      root
    );
    if (!input) {
      return { ok: false, reason: "Không tìm thấy ô nhập Thẻ (Tags) — hãy mở mục Hiện thêm" };
    }

    input.scrollIntoView({ behavior: "instant", block: "center" });
    input.focus();

    const csv = tagsList.join(", ") + ",";
    const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
    if (nativeSetter) {
      nativeSetter.call(input, csv);
    } else {
      input.value = csv;
    }
    input.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, data: csv }));
    input.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, composed: true })
    );
    input.dispatchEvent(
      new KeyboardEvent("keyup", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, composed: true })
    );
    input.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    input.blur();
    return { ok: true, count: tagsList.length };
  }

  function detectStudioVideoInfo(root = document) {
    const linkAnchors = root.querySelectorAll(
      'a[href*="youtu.be/"], a[href*="youtube.com/shorts/"], a[href*="youtube.com/watch?v="]'
    );
    for (const a of linkAnchors) {
      const href = (a.getAttribute("href") || "").trim();
      if (!href) continue;
      let m = href.match(/youtu\.be\/([A-Za-z0-9_-]{11})/);
      if (m) return { video_id: m[1], youtube_url: `https://youtu.be/${m[1]}` };
      m = href.match(/youtube\.com\/shorts\/([A-Za-z0-9_-]{11})/);
      if (m) return { video_id: m[1], youtube_url: `https://www.youtube.com/shorts/${m[1]}` };
      m = href.match(/[?&]v=([A-Za-z0-9_-]{11})/);
      if (m) return { video_id: m[1], youtube_url: `https://youtu.be/${m[1]}` };
    }
    const pathMatch = (window.location.pathname || "").match(/\/video\/([A-Za-z0-9_-]{11})\//);
    if (pathMatch) {
      return { video_id: pathMatch[1], youtube_url: `https://youtu.be/${pathMatch[1]}` };
    }
    return { video_id: "", youtube_url: "" };
  }

  async function runStudioAutofill(payload) {
    const studioIdentity = detectStudioChannelIdentity();
    if (
      payload.expected_uc_id &&
      studioIdentity.studio_uc_id &&
      payload.expected_uc_id !== studioIdentity.studio_uc_id
    ) {
      return {
        ok: false,
        error:
          `⛔ CHẶN ĐĂNG SAI KÊNH: Tab Studio hiện tại là [${studioIdentity.studio_channel_title || studioIdentity.studio_uc_id}], ` +
          `không khớp mã khóa kênh [${payload.expected_uc_id}] của video này!`,
      };
    }

    const root = getActiveEditorRoot();
    const report = {
      title: false,
      description: false,
      kids_flag: false,
      altered_content: false,
      tags: false,
      tags_count: 0,
      notes: [],
    };

    const titleBox = queryVisible(
      [
        "ytcp-social-suggestions-textbox#title-textarea #textbox[contenteditable='true']",
        "#title-textarea #textbox[contenteditable='true']",
        "ytcp-video-title #textbox[contenteditable='true']",
      ],
      root
    );
    if (titleBox && payload.title) {
      report.title = fillContentEditableBox(titleBox, payload.title);
      await sleep(120);
    } else {
      report.notes.push("Chưa thấy ô Tiêu đề (hãy mở cửa sổ Upload hoặc trang Chi tiết video).");
    }

    const descBox = queryVisible(
      [
        "ytcp-social-suggestions-textbox#description-textarea #textbox[contenteditable='true']",
        "#description-textarea #textbox[contenteditable='true']",
        "ytcp-video-description #textbox[contenteditable='true']",
      ],
      root
    );
    if (descBox && payload.description) {
      report.description = fillContentEditableBox(descBox, payload.description);
      await sleep(120);
    } else {
      report.notes.push("Chưa thấy ô Mô tả.");
    }

    const mfkSelector = payload.made_for_kids
      ? 'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_MFK"]'
      : 'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]';
    const mfkRadio = queryVisible([mfkSelector], root);
    if (mfkRadio) {
      if (mfkRadio.getAttribute("aria-checked") !== "true") {
        mfkRadio.click();
      }
      report.kids_flag = true;
      await sleep(100);
    }

    await expandShowMoreIfNeeded(root);

    const synthSelector = payload.contains_synthetic_media
      ? 'tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_YES"]'
      : 'tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_NO"]';
    const synthRadio = queryVisible([synthSelector], root);
    if (synthRadio) {
      if (synthRadio.getAttribute("aria-checked") !== "true") {
        synthRadio.click();
      }
      report.altered_content = true;
      await sleep(80);
    }

    if (Array.isArray(payload.youtube_tags) && payload.youtube_tags.length > 0) {
      const tagRes = await fillTagsChipBar(root, payload.youtube_tags, true);
      report.tags = tagRes.ok;
      report.tags_count = tagRes.count || 0;
      if (!tagRes.ok && tagRes.reason) {
        report.notes.push(tagRes.reason);
      }
    }

    await sleep(120);
    const detected = detectStudioVideoInfo(root);
    const postInspect = inspectLiveStudioForm(payload.expected_for_inspect || payload);
    return {
      ok: Boolean(report.title || report.description || report.tags),
      report,
      detected,
      studio_identity: studioIdentity,
      post_inspect: postInspect,
    };
  }

  function scrapeStudioVisibleComments() {
    const cards = document.querySelectorAll("ytcp-comment-thread, ytcp-comment");
    const items = [];
    const seen = new Set();
    for (const card of cards) {
      const textEl = card.querySelector("#content-text, yt-formatted-string#content-text");
      const text = textEl ? (textEl.innerText || textEl.textContent || "").trim() : "";
      if (!text || seen.has(text)) continue;
      seen.add(text);

      const authorEl = card.querySelector("#author-text, a#name, ytcp-comment-header #name");
      const author = authorEl ? (authorEl.textContent || "").trim() : "";

      const likeEl = card.querySelector("#vote-count-middle, #like-count");
      const likes = likeEl ? parseInt((likeEl.textContent || "0").replace(/\D+/g, ""), 10) || 0 : 0;

      let videoUrl = "";
      const vLink = card.querySelector('a[href*="/video/"], a[href*="watch?v="], a[href*="youtu.be/"]');
      if (vLink) {
        const href = vLink.getAttribute("href") || "";
        const mVid = href.match(/\/video\/([A-Za-z0-9_-]{11})/) || href.match(/[?&]v=([A-Za-z0-9_-]{11})/);
        if (mVid) videoUrl = `https://youtu.be/${mVid[1]}`;
      }

      items.push({ author, text, likes, video_url: videoUrl });
      if (items.length >= 40) break;
    }
    return {
      ok: true,
      count: items.length,
      comments: items,
      studio_identity: detectStudioChannelIdentity(),
    };
  }

  function fillActiveStudioCommentReply(payload) {
    const replyText = (payload.reply_text || "").trim();
    const expectedLang = (payload.expected_language || "vi").toLowerCase();
    if (!replyText) {
      return { ok: false, error: "Nội dung câu trả lời đang để trống." };
    }
    if (/[<>]/.test(replyText)) {
      return { ok: false, error: "⛔ Chặn điền: Câu trả lời chứa dấu `<` hoặc `>`!" };
    }
    const langErrs = checkLanguageString("Phản hồi bình luận", replyText, expectedLang, true);
    if (langErrs.length > 0) {
      return { ok: false, error: langErrs.join(" ") };
    }

    const replyInput = queryVisible([
      "ytcp-comment-reply #textarea",
      "ytcp-commentbox textarea#textarea",
      "tp-yt-iron-autogrow-textarea textarea#textarea",
      "ytcp-comment-reply [contenteditable='true']",
      "#contenteditable-root[contenteditable='true']",
    ]);
    if (!replyInput) {
      return {
        ok: false,
        error: "Hãy bấm nút 'Phản hồi / Reply' dưới bình luận bạn muốn trả lời trên YouTube Studio để mở ô nhập trước!",
      };
    }

    if (replyInput.tagName && replyInput.tagName.toLowerCase() === "textarea") {
      replyInput.focus();
      const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value")?.set;
      if (nativeSetter) nativeSetter.call(replyInput, replyText);
      else replyInput.value = replyText;
      replyInput.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, data: replyText }));
      replyInput.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    } else {
      fillContentEditableBox(replyInput, replyText);
    }
    return { ok: true };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || typeof msg !== "object") return false;

    if (msg.type === "SVP_PING") {
      sendResponse({ ok: true, url: window.location.href });
      return false;
    }

    if (msg.type === "SVP_DETECT_CHANNEL") {
      sendResponse({ ok: true, studio_identity: detectStudioChannelIdentity() });
      return false;
    }

    if (msg.type === "SVP_DETECT_VIDEO") {
      const root = getActiveEditorRoot();
      sendResponse({
        ok: true,
        detected: detectStudioVideoInfo(root),
        studio_identity: detectStudioChannelIdentity(),
      });
      return false;
    }

    if (msg.type === "SVP_INSPECT_STUDIO_FORM") {
      sendResponse(inspectLiveStudioForm(msg.expected || {}));
      return false;
    }

    if (msg.type === "SVP_SCRAPE_STUDIO_COMMENTS") {
      sendResponse(scrapeStudioVisibleComments());
      return false;
    }

    if (msg.type === "SVP_FILL_COMMENT_REPLY") {
      sendResponse(fillActiveStudioCommentReply(msg.payload || {}));
      return false;
    }

    if (msg.type === "SVP_SELECT_SCHEDULE") {
      (async () => {
        const root = getActiveEditorRoot();
        const studioIdentity = detectStudioChannelIdentity();
        const payload = msg.payload || {};
        if (
          payload.expected_uc_id &&
          studioIdentity.studio_uc_id &&
          payload.expected_uc_id !== studioIdentity.studio_uc_id
        ) {
          return {
            ok: false,
            error: `⛔ SAI KÊNH STUDIO: Tab đang mở [${studioIdentity.studio_channel_title || studioIdentity.studio_uc_id}], không khớp mã khóa [${payload.expected_uc_id}]!`,
          };
        }
        // Jump to Step 4 (Visibility / Chế độ hiển thị) inside upload dialog if present
        const visStepBtn = queryVisible(["#step-badge-3", 'ytcp-stepper [step-index="3"]'], root);
        if (visStepBtn) {
          visStepBtn.click();
          await sleep(320);
        }
        // Expand Schedule container ('Lên lịch / Schedule / スケジュール設定 / Zaplanuj')
        const schedTrigger = queryVisible(
          [
            "ytcp-video-visibility-select #second-container-expand-button",
            "#second-container-expand-button",
            'tp-yt-paper-radio-button[name="SCHEDULE"]',
            "#schedule-radio-button",
          ],
          root
        );
        let openedSchedule = false;
        if (schedTrigger) {
          schedTrigger.click();
          await sleep(260);
          openedSchedule = true;
        }
        // Auto-fill time input (HH:MM) inside ytcp-visibility-scheduler if visible
        let filledTime = false;
        if (payload.time_24h) {
          const timeInput = queryVisible(
            [
              "ytcp-visibility-scheduler ytcp-datetime-picker #time-of-day-container input",
              "ytcp-visibility-scheduler input[aria-label*='Time'], ytcp-visibility-scheduler input[aria-label*='Giờ'], ytcp-visibility-scheduler input[aria-label*='時間'], ytcp-visibility-scheduler input[aria-label*='Godzina']",
              "ytcp-visibility-scheduler tp-yt-paper-input input",
            ],
            root
          );
          if (timeInput) {
            timeInput.focus();
            const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
            if (nativeSetter) nativeSetter.call(timeInput, payload.time_24h);
            else timeInput.value = payload.time_24h;
            timeInput.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, data: payload.time_24h }));
            timeInput.dispatchEvent(
              new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, composed: true })
            );
            timeInput.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
            timeInput.blur();
            filledTime = true;
          }
        }
        return {
          ok: Boolean(visStepBtn || openedSchedule),
          jumped_visibility: Boolean(visStepBtn),
          opened_schedule: openedSchedule,
          filled_time: filledTime,
        };
      })()
        .then((res) => sendResponse(res))
        .catch((err) => sendResponse({ ok: false, error: String(err) }));
      return true;
    }

    if (msg.type === "SVP_AUTOFILL_STUDIO") {
      runStudioAutofill(msg.payload || {})
        .then((res) => sendResponse(res))
        .catch((err) => sendResponse({ ok: false, error: String(err) }));
      return true;
    }

    return false;
  });
})();
