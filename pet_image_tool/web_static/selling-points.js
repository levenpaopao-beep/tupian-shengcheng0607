/* PETCIRCLE 智能生图 · 多语卖点排版工作区 (DeepSeek 三语翻译 + 豆包 AI / 精准排版) */
(() => {
  const page = document.getElementById("sellingPointsPage");
  if (!page) return;

  const spState = {
    loaded: false,
    translating: false,
    generating: false,
    config: null,
    sourceImageData: "",
    sourceFilename: "",
    sourceWidth: 0,
    sourceHeight: 0,
    selectedLangs: new Set(["ru"]),
    activeEditLang: "ru",
    aspectRatio: "3:4",
    styleId: "ozon_right_clean",
    renderMode: "ark",
    arkModel: "doubao-seedream-5-5-261028",
    lastTranslatedRawText: "",
    manualTranslationDirty: false,
    translations: {
      ru: { title: "", subtitle: "", bullets: [] },
      en: { title: "", subtitle: "", bullets: [] },
      es: { title: "", subtitle: "", bullets: [] },
    },
    currentTask: null,
    history: [],
  };

  const q = (sel) => page.querySelector(sel);
  const el = {
    configWarn: q("#spConfigWarn"),
    dropzone: q("#spDropzone"),
    fileInput: q("#spFileInput"),
    dropzoneEmpty: q("#spDropzoneEmpty"),
    uploadPreview: q("#spUploadPreview"),
    uploadThumb: q("#spUploadThumb"),
    uploadName: q("#spUploadName"),
    uploadDims: q("#spUploadDims"),
    changeImageBtn: q("#spChangeImageBtn"),
    rawChinese: q("#spRawChinese"),
    badgeInputsRow: q("#spBadgeInputsRow"),
    badgeSize: q("#spBadgeSize"),
    badgeHighlight: q("#spBadgeHighlight"),
    fillSampleBtn: q("#spFillSampleBtn"),
    translateBtn: q("#spTranslateBtn"),
    selectAllLangsBtn: q("#spSelectAllLangsBtn"),
    langChecks: q("#spLangChecks"),
    toggleTrBtn: q("#spToggleTrBtn"),
    trEditor: q("#spTrEditor"),
    trTabs: q("#spTrTabs"),
    trTitle: q("#spTrTitle"),
    trSubtitle: q("#spTrSubtitle"),
    trBullets: q("#spTrBullets"),
    ratioGroup: q("#spRatioGroup"),
    styleGrid: q("#spStyleGrid"),
    modeHint: q("#spModeHint"),
    modelRow: q("#spModelRow"),
    arkModelSelect: q("#spArkModelSelect"),
    generateBtn: q("#spGenerateBtn"),
    statusBanner: q("#spStatusBanner"),
    stageTitle: q("#spStageTitle"),
    zipDownloadLink: q("#spZipDownloadLink"),
    emptyStage: q("#spEmptyStage"),
    sourceStage: q("#spSourceStage"),
    sourceStageImg: q("#spSourceStageImg"),
    resultsGrid: q("#spResultsGrid"),
    historyPanel: q("#spHistoryPanel"),
    historyList: q("#spHistoryList"),
    refreshHistoryBtn: q("#spRefreshHistoryBtn"),
    lightbox: document.getElementById("spLightboxDialog"),
    lightboxTitle: document.getElementById("spLightboxTitle"),
    lightboxImg: document.getElementById("spLightboxImg"),
    lightboxDownload: document.getElementById("spLightboxDownload"),
    lightboxClose: document.getElementById("spLightboxClose"),
  };

  function setStatus(message, kind = "info") {
    if (!el.statusBanner) return;
    if (!message) {
      el.statusBanner.hidden = true;
      el.statusBanner.textContent = "";
      return;
    }
    el.statusBanner.hidden = false;
    el.statusBanner.className = `sp-status-banner is-${kind}`;
    el.statusBanner.textContent = message;
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function syncActiveLangFromInputs() {
    const lang = spState.activeEditLang;
    spState.translations[lang] = {
      title: (el.trTitle?.value || "").trim(),
      subtitle: (el.trSubtitle?.value || "").trim(),
      bullets: (el.trBullets?.value || "")
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean)
        .slice(0, 5),
    };
  }

  function renderActiveLangInputs() {
    const lang = spState.activeEditLang;
    const data = spState.translations[lang] || { title: "", subtitle: "", bullets: [] };
    if (el.trTitle) el.trTitle.value = data.title || "";
    if (el.trSubtitle) el.trSubtitle.value = data.subtitle || "";
    if (el.trBullets) el.trBullets.value = (data.bullets || []).join("\n");
    el.trTabs?.querySelectorAll("[data-sp-tr-tab]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.spTrTab === lang);
    });
  }

  function renderLangChips() {
    if (!el.langChecks) return;
    const langs = spState.config?.languages || [
      { code: "ru", label: "俄语 (RU)", badge: "Ozon 主力" },
      { code: "en", label: "英语 (EN)", badge: "欧美通用" },
      { code: "es", label: "西语 (ES)", badge: "西语市场" },
    ];
    const shortLabels = { ru: "俄", en: "英", es: "西" };
    el.langChecks.innerHTML = langs
      .map((item) => {
        const checked = spState.selectedLangs.has(item.code);
        return `<label class="sp-lang-chip ${checked ? "is-selected" : ""}">
          <input type="checkbox" value="${esc(item.code)}" ${checked ? "checked" : ""} />
          <span>${esc(shortLabels[item.code] || item.code.toUpperCase())}</span>
        </label>`;
      })
      .join("");
    el.langChecks.querySelectorAll("input[type='checkbox']").forEach((input) => {
      input.addEventListener("change", () => {
        if (input.checked) {
          spState.selectedLangs.add(input.value);
          spState.activeEditLang = input.value;
        } else if (spState.selectedLangs.size > 1) {
          spState.selectedLangs.delete(input.value);
        } else {
          input.checked = true;
        }
        renderLangChips();
        renderActiveLangInputs();
      });
    });
  }

  function renderStylePresets() {
    if (!el.styleGrid || !spState.config?.style_presets) return;
    el.styleGrid.innerHTML = spState.config.style_presets
      .map((preset) => {
        const active = spState.styleId === preset.id;
        const dotColor = (preset.swatches && preset.swatches[1]) || "#111827";
        return `<button type="button" class="sp-style-pill ${active ? "is-active" : ""}" data-sp-style="${esc(preset.id)}" title="${esc(preset.description || preset.subtitle)}">
          <span class="sp-swatch-dot" style="background:${esc(dotColor)}"></span>
          <span>${esc(preset.name)}</span>
        </button>`;
      })
      .join("");
    el.styleGrid.querySelectorAll("[data-sp-style]").forEach((btn) => {
      btn.addEventListener("click", () => {
        spState.styleId = btn.dataset.spStyle;
        renderStylePresets();
        syncBadgeInputsVisibility();
      });
    });
    syncBadgeInputsVisibility();
  }

  function currentPreset() {
    return (spState.config?.style_presets || []).find((p) => p.id === spState.styleId) || null;
  }

  function syncBadgeInputsVisibility() {
    const preset = currentPreset();
    if (!el.badgeInputsRow) return;
    const show = Boolean(preset?.supports_badges);
    el.badgeInputsRow.hidden = !show;
  }

  function fillTemplateSample() {
    const preset = currentPreset();
    if (!preset) return;
    if (el.rawChinese && preset.sample_cn) {
      el.rawChinese.value = preset.sample_cn;
    }
    const trMap = preset.sample_translations || {};
    for (const code of ["ru", "en", "es"]) {
      if (trMap[code]) {
        spState.translations[code] = {
          title: trMap[code].title || "",
          subtitle: trMap[code].subtitle || "",
          bullets: [...(trMap[code].bullets || [])],
        };
      }
    }
    if (el.badgeSize) el.badgeSize.value = preset.default_badge_size || "";
    if (el.badgeHighlight) el.badgeHighlight.value = preset.default_badge_highlight || "";
    spState.lastTranslatedRawText = (el.rawChinese?.value || "").trim();
    spState.manualTranslationDirty = false;
    renderActiveLangInputs();
    if (el.trEditor) el.trEditor.hidden = false;
    setStatus(`已填入「${preset.name}」示例文案与三语译文，可直接使用或微调后生成（零费用）。`, "info");
  }

  function renderRatios() {
    if (!el.ratioGroup) return;
    el.ratioGroup.querySelectorAll("[data-sp-ratio]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.spRatio === spState.aspectRatio);
    });
  }

  function renderModes() {
    spState.renderMode = "ark";
    if (el.modelRow) {
      el.modelRow.hidden = false;
    }
    if (el.modeHint) {
      el.modeHint.textContent = "豆包高审美（Seedream 5.5 经济高清档，原价 ¥0.18 / 9折约 ¥0.16/张）";
    }
  }

  function renderBadges() {
    const cfg = spState.config;
    if (!cfg || !el.configWarn) return;
    const issues = [];
    if (!cfg.deepseek_configured) issues.push("DeepSeek 未配置");
    if (!cfg.ark_configured) issues.push("豆包未配置密钥");
    if (issues.length) {
      el.configWarn.hidden = false;
      el.configWarn.textContent = issues.join(" · ");
    } else {
      el.configWarn.hidden = true;
      el.configWarn.textContent = "";
    }
  }

  function ratioThumbClass(ratio) {
    if (ratio === "1:1") return "ratio-1x1";
    if (ratio === "4:3") return "ratio-4x3";
    return "";
  }

  function openLightbox(title, imgUrl, downloadUrl) {
    if (!el.lightbox) return;
    el.lightboxTitle.textContent = title || "高清预览";
    el.lightboxImg.src = imgUrl;
    el.lightboxDownload.href = downloadUrl || imgUrl;
    if (typeof el.lightbox.showModal === "function") {
      el.lightbox.showModal();
    } else {
      el.lightbox.setAttribute("open", "");
    }
  }

  function renderCurrentTask() {
    const task = spState.currentTask;
    if (!task || !(task.outputs || []).length) {
      const hasSource = Boolean(spState.sourceImageData);
      if (el.emptyStage) el.emptyStage.hidden = hasSource;
      if (el.sourceStage) el.sourceStage.hidden = !hasSource;
      if (el.sourceStageImg && hasSource) el.sourceStageImg.src = spState.sourceImageData;
      if (el.resultsGrid) {
        el.resultsGrid.hidden = true;
        el.resultsGrid.innerHTML = "";
      }
      if (el.zipDownloadLink) el.zipDownloadLink.hidden = true;
      if (el.stageTitle) el.stageTitle.textContent = hasSource ? "已上传原图预览" : "生成结果预览";
      return;
    }

    if (el.emptyStage) el.emptyStage.hidden = true;
    if (el.sourceStage) el.sourceStage.hidden = true;
    if (el.resultsGrid) el.resultsGrid.hidden = false;
    if (el.stageTitle) {
      const modeText = task.render_mode === "ark" ? "豆包整图" : (task.render_mode === "hybrid" ? "AI实景扩图+大字" : "免费精准大字");
      el.stageTitle.textContent = `${task.style_name || ""} · ${task.aspect_ratio || "3:4"} · ${modeText}`;
    }
    if (el.zipDownloadLink) {
      el.zipDownloadLink.hidden = false;
      el.zipDownloadLink.href = task.zip_url;
    }

    const rClass = ratioThumbClass(task.aspect_ratio);
    el.resultsGrid.innerHTML = task.outputs
      .map((item) => {
        return `<article class="sp-result-card">
          <div class="sp-result-thumb ${rClass}" data-sp-preview-url="${esc(item.url)}" data-sp-download-url="${esc(item.download_url)}" data-sp-preview-title="${esc(item.lang_label)} · ${esc(task.style_name)} (${esc(task.aspect_ratio)})">
            <img src="${esc(item.url)}" alt="${esc(item.lang_label)}" loading="lazy" />
            <span class="sp-result-badge">${esc(item.lang_label)}</span>
          </div>
          <div class="sp-result-foot">
            <div class="sp-result-meta">
              <strong>${esc(item.copy?.title || item.lang_label)}</strong>
              <span>${esc(item.width)}×${esc(item.height)}</span>
            </div>
            <a class="ghost" href="${esc(item.download_url)}" style="padding:5px 10px;font-size:12px;text-decoration:none;">下载</a>
          </div>
        </article>`;
      })
      .join("");

    el.resultsGrid.querySelectorAll(".sp-result-thumb").forEach((box) => {
      box.addEventListener("click", () => {
        openLightbox(box.dataset.spPreviewTitle, box.dataset.spPreviewUrl, box.dataset.spDownloadUrl);
      });
    });
  }

  function renderHistory() {
    if (!el.historyList) return;
    const list = spState.history || [];
    if (el.historyPanel) el.historyPanel.hidden = list.length === 0;
    if (!list.length) {
      el.historyList.innerHTML = "";
      return;
    }
    el.historyList.innerHTML = list
      .map((rec) => {
        const firstOut = (rec.outputs || [])[0];
        const thumb = firstOut?.url || rec.source_url || "";
        const title = rec.chinese_source?.title || rec.source_filename || rec.task_id;
        const langsText = (rec.outputs || []).map((o) => String(o.lang || "").toUpperCase()).join(" / ");
        const isActive = spState.currentTask?.task_id === rec.task_id;
        return `<article class="sp-history-card ${isActive ? "is-active" : ""}" data-sp-task-id="${esc(rec.task_id)}">
          <img src="${esc(thumb)}" alt="" loading="lazy" />
          <div class="sp-history-body">
            <div>
              <strong>${esc(title)}</strong>
              <span>${esc(rec.style_name)} · ${esc(rec.aspect_ratio)} · ${esc(langsText)}</span>
            </div>
            <div class="sp-history-ops">
              <button type="button" class="ghost" data-sp-reuse="${esc(rec.task_id)}">载入文案</button>
              <button type="button" class="ghost danger-link" data-sp-delete="${esc(rec.task_id)}">删除</button>
            </div>
          </div>
        </article>`;
      })
      .join("");

    el.historyList.querySelectorAll(".sp-history-card").forEach((card) => {
      card.addEventListener("click", (evt) => {
        if (evt.target.closest("button")) return;
        const rec = spState.history.find((r) => r.task_id === card.dataset.spTaskId);
        if (rec) {
          spState.currentTask = rec;
          renderCurrentTask();
          renderHistory();
        }
      });
    });

    el.historyList.querySelectorAll("[data-sp-reuse]").forEach((btn) => {
      btn.addEventListener("click", (evt) => {
        evt.stopPropagation();
        const rec = spState.history.find((r) => r.task_id === btn.dataset.spReuse);
        if (!rec) return;
        const src = rec.chinese_source || {};
        const lines = [src.title, src.subtitle, ...(src.bullets || [])].filter(Boolean);
        const joined = lines.join("\n").trim();
        if (el.rawChinese) el.rawChinese.value = joined;
        spState.lastTranslatedRawText = joined;
        spState.manualTranslationDirty = false;
        for (const code of ["ru", "en", "es"]) {
          if (rec.translations?.[code]) {
            spState.translations[code] = {
              title: rec.translations[code].title || "",
              subtitle: rec.translations[code].subtitle || "",
              bullets: [...(rec.translations[code].bullets || [])],
            };
          }
        }
        renderActiveLangInputs();
        setStatus("已载入历史文案，可直接换风格或比例重新生成。", "info");
      });
    });

    el.historyList.querySelectorAll("[data-sp-delete]").forEach((btn) => {
      btn.addEventListener("click", async (evt) => {
        evt.stopPropagation();
        const taskId = btn.dataset.spDelete;
        if (!window.confirm("确定删除这条卖点排版记录及成图吗？")) return;
        try {
          const resp = await fetch("/api/selling-points/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ taskId }),
          });
          const data = await resp.json();
          if (!resp.ok || !data.ok) throw new Error(data.error || "删除失败");
          spState.history = spState.history.filter((r) => r.task_id !== taskId);
          if (spState.currentTask?.task_id === taskId) {
            spState.currentTask = spState.history[0] || null;
          }
          renderCurrentTask();
          renderHistory();
        } catch (err) {
          setStatus(err.message || "删除失败", "error");
        }
      });
    });
  }

  function handleFileSelected(file) {
    if (!file || !file.type.startsWith("image/")) {
      setStatus("请选择 JPG、PNG 或 WEBP 格式的原素材图片。", "error");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = String(reader.result || "");
      const img = new Image();
      img.onload = () => {
        // Compress oversized raw camera images smoothly to <= 2048px JPEG for fast upload while preserving quality
        const maxEdge = 2048;
        let finalDataUrl = dataUrl;
        if (img.naturalWidth > maxEdge || img.naturalHeight > maxEdge || file.size > 4 * 1024 * 1024) {
          const scale = Math.min(1, maxEdge / Math.max(img.naturalWidth, img.naturalHeight));
          const canvas = document.createElement("canvas");
          canvas.width = Math.round(img.naturalWidth * scale);
          canvas.height = Math.round(img.naturalHeight * scale);
          const ctx = canvas.getContext("2d");
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          finalDataUrl = canvas.toDataURL("image/jpeg", 0.93);
        }
        spState.sourceImageData = finalDataUrl;
        spState.sourceFilename = file.name || "source.jpg";
        spState.sourceWidth = img.naturalWidth;
        spState.sourceHeight = img.naturalHeight;
        if (el.dropzoneEmpty) el.dropzoneEmpty.hidden = true;
        if (el.uploadPreview) el.uploadPreview.hidden = false;
        if (el.changeImageBtn) el.changeImageBtn.hidden = false;
        if (el.uploadThumb) el.uploadThumb.src = finalDataUrl;
        if (el.uploadName) el.uploadName.textContent = spState.sourceFilename;
        if (el.uploadDims) el.uploadDims.textContent = `${img.naturalWidth} × ${img.naturalHeight} px`;
        if (!spState.currentTask) renderCurrentTask();
        setStatus("", "info");
      };
      img.onerror = () => setStatus("图片读取失败，请更换图片重试。", "error");
      img.src = dataUrl;
    };
    reader.readAsDataURL(file);
  }

  async function loadConfig() {
    try {
      const resp = await fetch("/api/selling-points/config");
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data.ok) return;
      spState.config = data;
      spState.loaded = true;
      spState.history = data.history || [];
      if (!spState.currentTask && spState.history.length) {
        spState.currentTask = spState.history[0];
      }
      if (data.default_ark_model && el.arkModelSelect) {
        const exists = [...el.arkModelSelect.options].some((o) => o.value === data.default_ark_model);
        if (exists) el.arkModelSelect.value = data.default_ark_model;
      }
      renderBadges();
      renderLangChips();
      renderStylePresets();
      renderRatios();
      renderModes();
      renderActiveLangInputs();
      renderCurrentTask();
      renderHistory();
    } catch {
      // Ignore before login
    }
  }

  async function runTranslate() {
    if (spState.translating) return;
    const rawText = (el.rawChinese?.value || "").trim();
    if (!rawText) {
      setStatus("请先输入中文卖点文案（每行一条，第一行为主标题）。", "error");
      el.rawChinese?.focus();
      return;
    }
    spState.translating = true;
    el.translateBtn.disabled = true;
    const oldText = el.translateBtn.textContent;
    el.translateBtn.textContent = "DeepSeek 翻译中...";
    setStatus("正在调用 DeepSeek 翻译为地道英/西/俄电商卖点...", "info");
    try {
      const resp = await fetch("/api/selling-points/translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          rawText,
          languages: ["ru", "en", "es"],
          llmProvider: "deepseek",
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.error || "翻译失败");
      for (const code of ["ru", "en", "es"]) {
        if (data.translations?.[code]) {
          spState.translations[code] = data.translations[code];
        }
      }
      spState.lastTranslatedRawText = rawText;
      spState.manualTranslationDirty = false;
      renderActiveLangInputs();
      if (el.trEditor) el.trEditor.hidden = false;
      setStatus("翻译完成，可微调译文或直接生成。", "success");
    } catch (err) {
      setStatus(err.message || "翻译失败，请稍后重试", "error");
    } finally {
      spState.translating = false;
      el.translateBtn.disabled = false;
      el.translateBtn.textContent = oldText;
    }
  }

  async function runGenerate() {
    if (spState.generating) return;
    syncActiveLangFromInputs();
    if (!spState.sourceImageData) {
      setStatus("请先上传原素材图片。", "error");
      return;
    }
    const langs = [...spState.selectedLangs];
    const rawTextNow = (el.rawChinese?.value || "").trim();
    const chineseChangedSinceTranslate = Boolean(
      rawTextNow && spState.lastTranslatedRawText && rawTextNow !== spState.lastTranslatedRawText && !spState.manualTranslationDirty
    );
    const missing = langs.filter((code) => {
      const tr = spState.translations[code] || {};
      return !tr.title && !tr.subtitle && !(tr.bullets || []).length;
    });

    spState.generating = true;
    el.generateBtn.disabled = true;
    const oldBtnText = el.generateBtn.textContent;

    try {
      // Auto-translate via DeepSeek if target language is empty OR Chinese source changed after last translation
      if (missing.length > 0 || chineseChangedSinceTranslate) {
        const rawText = rawTextNow;
        if (!rawText) {
          throw new Error("请先输入中文卖点并翻译，或直接填写目标语言文案。");
        }
        el.generateBtn.textContent = "DeepSeek 翻译中...";
        setStatus(
          chineseChangedSinceTranslate
            ? "检测到中文卖点已修改，正在用 DeepSeek 自动更新译文..."
            : "检测到目标语言文案为空，正在先用 DeepSeek 自动翻译...",
          "info"
        );
        const trResp = await fetch("/api/selling-points/translate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rawText, languages: ["ru", "en", "es"], llmProvider: "deepseek" }),
        });
        const trData = await trResp.json();
        if (!trResp.ok || !trData.ok) throw new Error(trData.error || "自动翻译失败");
        for (const code of ["ru", "en", "es"]) {
          if (trData.translations?.[code]) spState.translations[code] = trData.translations[code];
        }
        spState.lastTranslatedRawText = rawText;
        spState.manualTranslationDirty = false;
        renderActiveLangInputs();
      }

      const modeLabel = "豆包高审美出图中";
      el.generateBtn.textContent = `${modeLabel}（共 ${langs.length} 张）...`;
      setStatus(
        `正在调用豆包出图（${langs.map((l) => l.toUpperCase()).join(" / ")}，${spState.aspectRatio}），单张约 20~35 秒，请稍候...`,
        "info"
      );

      const preset = currentPreset();
      const badgesEnabled = Boolean(preset?.supports_badges) && !el.badgeInputsRow?.hidden;
      const resp = await fetch("/api/selling-points/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sourceImageData: spState.sourceImageData,
          sourceFilename: spState.sourceFilename,
          rawText: (el.rawChinese?.value || "").trim(),
          translations: spState.translations,
          badgeSize: badgesEnabled ? (el.badgeSize?.value || "").trim() : "",
          badgeHighlight: badgesEnabled ? (el.badgeHighlight?.value || "").trim() : "",
          languages: langs,
          aspectRatio: spState.aspectRatio,
          styleId: spState.styleId,
          renderMode: "ark",
          arkModel: el.arkModelSelect?.value || "doubao-seedream-5-5-261028",
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.error || "生成失败");

      spState.currentTask = data.task;
      spState.history = [data.task, ...spState.history.filter((r) => r.task_id !== data.task.task_id)].slice(0, 30);
      renderCurrentTask();
      renderHistory();

      const partialErrs = (data.task.errors || []).map((e) => `${String(e.lang || "").toUpperCase()}: ${e.error}`).join("；");
      if (partialErrs) {
        setStatus(`部分语种已生成，但有失败项：${partialErrs}`, "error");
      } else {
        setStatus(`生成完成！共输出 ${data.task.outputs.length} 张高清卖点图，可点击放大或打包下载。`, "success");
      }
    } catch (err) {
      setStatus(err.message || "生成失败，已保留你的输入，请检查后重试。", "error");
    } finally {
      spState.generating = false;
      el.generateBtn.disabled = false;
      el.generateBtn.textContent = oldBtnText;
    }
  }

  // Wire events
  el.dropzone?.addEventListener("click", (evt) => {
    if (evt.target.closest("#spChangeImageBtn")) return;
    el.fileInput?.click();
  });
  el.changeImageBtn?.addEventListener("click", () => el.fileInput?.click());
  el.fileInput?.addEventListener("change", () => {
    const file = el.fileInput.files?.[0];
    if (file) handleFileSelected(file);
    el.fileInput.value = "";
  });
  el.dropzone?.addEventListener("dragover", (evt) => {
    evt.preventDefault();
    el.dropzone.classList.add("is-dragover");
  });
  el.dropzone?.addEventListener("dragleave", () => el.dropzone.classList.remove("is-dragover"));
  el.dropzone?.addEventListener("drop", (evt) => {
    evt.preventDefault();
    el.dropzone.classList.remove("is-dragover");
    const file = evt.dataTransfer?.files?.[0];
    if (file) handleFileSelected(file);
  });

  el.fillSampleBtn?.addEventListener("click", fillTemplateSample);
  el.translateBtn?.addEventListener("click", runTranslate);
  el.toggleTrBtn?.addEventListener("click", () => {
    if (el.trEditor) el.trEditor.hidden = !el.trEditor.hidden;
  });
  el.selectAllLangsBtn?.addEventListener("click", () => {
    spState.selectedLangs = new Set(["ru", "en", "es"]);
    renderLangChips();
  });
  el.trTabs?.querySelectorAll("[data-sp-tr-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      syncActiveLangFromInputs();
      spState.activeEditLang = btn.dataset.spTrTab;
      renderActiveLangInputs();
    });
  });
  [el.trTitle, el.trSubtitle, el.trBullets].forEach((input) => {
    input?.addEventListener("input", () => {
      spState.manualTranslationDirty = true;
      syncActiveLangFromInputs();
    });
  });

  el.ratioGroup?.querySelectorAll("[data-sp-ratio]").forEach((btn) => {
    btn.addEventListener("click", () => {
      spState.aspectRatio = btn.dataset.spRatio;
      renderRatios();
    });
  });

  el.generateBtn?.addEventListener("click", runGenerate);
  el.refreshHistoryBtn?.addEventListener("click", loadConfig);
  el.lightboxClose?.addEventListener("click", () => el.lightbox?.close?.());
  el.lightbox?.addEventListener("click", (evt) => {
    if (evt.target === el.lightbox) el.lightbox.close?.();
  });

  // Load config lazily when user opens the tab
  document.addEventListener("click", (evt) => {
    const tabBtn = evt.target.closest("[data-tab='sellingPointsPage'], [data-open-tab='sellingPointsPage']");
    if (tabBtn) {
      loadConfig();
    }
  });
})();
