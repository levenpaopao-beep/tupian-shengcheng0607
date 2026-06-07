const state = {
  productRoot: "",
  products: [],
  models: [],
  scenes: [],
  selectedModel: "",
  selectedScenes: new Set(),
  review: null,
};

const els = {
  configSummary: document.getElementById("configSummary"),
  productRoot: document.getElementById("productRoot"),
  scanButton: document.getElementById("scanButton"),
  rescanButton: document.getElementById("rescanButton"),
  productCount: document.getElementById("productCount"),
  products: document.getElementById("products"),
  models: document.getElementById("models"),
  scenes: document.getElementById("scenes"),
  selectAllScenes: document.getElementById("selectAllScenes"),
  runButton: document.getElementById("runButton"),
  stopButton: document.getElementById("stopButton"),
  auditButton: document.getElementById("auditButton"),
  auditViewAnchors: document.getElementById("auditViewAnchors"),
  includeAutoFailed: document.getElementById("includeAutoFailed"),
  regenerateButton: document.getElementById("regenerateButton"),
  progressFill: document.getElementById("progressFill"),
  statusText: document.getElementById("statusText"),
  reviewSummary: document.getElementById("reviewSummary"),
  reviewManifest: document.getElementById("reviewManifest"),
  reviewQueue: document.getElementById("reviewQueue"),
  reviewItems: document.getElementById("reviewItems"),
  summary: document.getElementById("summary"),
  lightbox: document.getElementById("lightbox"),
  lightboxImage: document.getElementById("lightboxImage"),
  lightboxTitle: document.getElementById("lightboxTitle"),
  closeLightbox: document.getElementById("closeLightbox"),
};

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.error || `请求失败: ${response.status}`);
  }
  return payload;
}

async function boot() {
  const payload = await requestJson("/api/state");
  state.models = payload.libraries.models;
  state.scenes = payload.libraries.scenes;
  if (state.models.length > 0) state.selectedModel = state.models[0].name;
  state.scenes.slice(0, 2).forEach((scene) => state.selectedScenes.add(scene.name));
  els.configSummary.textContent = `模特库：${payload.config.model_library_path}　场景库：${payload.config.scene_library_path}`;
  renderModels();
  renderScenes();
  updateReview(payload.review);
  updateRunState(payload.run);
}

async function scanProducts() {
  const root = els.productRoot.value.trim();
  if (!root) return;
  state.productRoot = root;
  els.products.className = "product-list";
  els.products.textContent = "正在扫描...";
  const payload = await requestJson(`/api/scan?root=${encodeURIComponent(root)}`);
  state.products = payload.products;
  renderProducts();
}

function renderProducts() {
  els.productCount.textContent = `${state.products.length} 个产品`;
  if (state.products.length === 0) {
    els.products.className = "product-list empty";
    els.products.textContent = "没有找到产品文件夹";
    return;
  }
  els.products.className = "product-list";
  els.products.innerHTML = state.products.map(renderProductCard).join("");
  els.products.querySelectorAll("[data-preview]").forEach((button) => {
    button.addEventListener("click", () => openLightbox(button.dataset.preview, button.dataset.title));
  });
}

function renderProductCard(product) {
  const status = product.complete
    ? `<span class="badge">素材完整</span>`
    : `<span class="badge warning">缺 ${product.missing.join(", ")}</span>`;
  const sourceLabel = sourceModeLabel(product.source_mode);
  const error = product.recognition_error ? `<div class="recognition-error">${escapeHtml(product.recognition_error)}</div>` : "";
  const views = Object.entries(product.views)
    .map(([key, item]) => renderViewTile(key, item))
    .join("");
  return `
    <article class="product-card ${product.complete ? "" : "warning"}">
      <div class="product-title">
        <div>
          <strong>${escapeHtml(product.name)}</strong>
          <div class="source-mode">${escapeHtml(sourceLabel)}</div>
        </div>
        ${status}
      </div>
      ${error}
      <div class="view-grid">${views}</div>
    </article>
  `;
}

function renderViewTile(key, item) {
  const image = item.present
    ? `<button class="view-thumb" data-preview="${item.thumbnail}" data-title="${escapeHtml(item.label)}"><img src="${item.thumbnail}" alt="" /></button>`
    : `<div class="view-thumb missing-thumb">待补图</div>`;
  return `
    <div class="view-tile">
      ${image}
      <div class="view-label"><span>${escapeHtml(item.label)}</span><span>${escapeHtml(key)}</span></div>
    </div>
  `;
}

function renderModels() {
  els.models.innerHTML = state.models
    .map((model) => {
      const selected = model.name === state.selectedModel ? "selected" : "";
      return `
        <button class="model-card ${selected}" data-model="${escapeHtml(model.name)}">
          <div class="model-avatar"><img class="asset-thumb" src="${model.thumbnail}" alt="" /></div>
          <div class="model-name">${escapeHtml(model.name)}</div>
        </button>
      `;
    })
    .join("");
  els.models.querySelectorAll("[data-model]").forEach((button) => {
    button.addEventListener("click", () => {
      state.selectedModel = button.dataset.model;
      renderModels();
    });
    button.addEventListener("dblclick", () => {
      openLightbox(button.querySelector("img").src, button.dataset.model);
    });
  });
}

function renderScenes() {
  els.scenes.innerHTML = state.scenes
    .map((scene) => {
      const selected = state.selectedScenes.has(scene.name);
      return `
        <button class="scene-card ${selected ? "selected" : ""}" data-scene="${escapeHtml(scene.name)}">
          <div class="scene-image"><img class="scene-thumb" src="${scene.thumbnail}" alt="" /></div>
          <div class="scene-name">${escapeHtml(scene.name)}</div>
          <span class="checkmark">${selected ? "✓" : "□"}</span>
        </button>
      `;
    })
    .join("");
  els.scenes.querySelectorAll("[data-scene]").forEach((button) => {
    button.addEventListener("click", () => {
      const name = button.dataset.scene;
      if (state.selectedScenes.has(name)) state.selectedScenes.delete(name);
      else state.selectedScenes.add(name);
      renderScenes();
    });
    button.addEventListener("dblclick", () => {
      openLightbox(button.querySelector("img").src, button.dataset.scene);
    });
  });
}

async function startRun() {
  if (!state.productRoot) {
    await scanProducts();
  }
  const scenes = [...state.selectedScenes];
  if (!state.selectedModel || scenes.length === 0 || !state.productRoot) {
    els.statusText.textContent = "请先选择产品根目录、模特和场景";
    return;
  }
  const payload = await requestJson("/api/run", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ productRoot: state.productRoot, model: state.selectedModel, scenes }),
  });
  updateRunState(payload.run);
}

async function stopRun() {
  const payload = await requestJson("/api/stop", { method: "POST" });
  updateRunState(payload);
}

async function auditOutputs() {
  els.auditButton.disabled = true;
  els.reviewSummary.textContent = "正在扫描输出目录...";
  try {
    const payload = await requestJson("/api/audit", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        minWidth: 512,
        minHeight: 512,
        auditViewAnchors: Boolean(els.auditViewAnchors?.checked),
      }),
    });
    updateReview(payload.review);
  } finally {
    els.auditButton.disabled = false;
  }
}

async function setReviewStatus(jobId, status) {
  const note = status === "approved" ? "人工确认通过" : status === "revision" ? "人工标记返修" : "人工要求重出";
  const payload = await requestJson("/api/review-status", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ jobId, status, note }),
  });
  updateReview(payload.review);
}

async function regenerateReviewItems() {
  els.regenerateButton.disabled = true;
  els.reviewSummary.textContent = "正在执行重出队列...";
  try {
    const payload = await requestJson("/api/regenerate", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        minWidth: 512,
        minHeight: 512,
        includeAutoFailed: Boolean(els.includeAutoFailed?.checked),
      }),
    });
    updateReview(payload.review);
    els.summary.textContent = `重出完成：${payload.summary.succeeded}/${payload.summary.total} 成功，失败 ${payload.summary.failed}`;
    els.summary.classList.add("visible");
  } finally {
    els.regenerateButton.disabled = false;
  }
}

async function pollRunState() {
  const payload = await requestJson("/api/run-state");
  updateRunState(payload);
}

function updateRunState(run) {
  els.runButton.disabled = run.running;
  els.stopButton.disabled = !run.running;
  els.statusText.textContent = run.status || "待开始";
  const total = run.progress_total || 0;
  const current = run.progress_current || 0;
  els.progressFill.style.width = total > 0 ? `${Math.min(100, Math.round((current / total) * 100))}%` : "0%";
  const text = run.summary || run.error || "";
  els.summary.textContent = text;
  els.summary.classList.toggle("visible", Boolean(text));
}

function updateReview(review) {
  state.review = review || null;
  const summary = state.review?.summary || {};
  const total = summary.total || 0;
  if (!total) {
    els.reviewSummary.textContent = "未生成审核清单";
  } else {
    els.reviewSummary.textContent = `待审核 ${summary.pending_review || 0}/${total}，已通过 ${summary.approved || 0}，返修 ${
      summary.revision_requested || 0
    }，需重出 ${summary.needs_regeneration || 0}`;
  }
  els.reviewManifest.textContent = state.review?.manifest_path || "";
  renderReviewQueue();
}

function renderReviewQueue() {
  const items = state.review?.items || [];
  if (!items.length) {
    els.reviewQueue.classList.remove("visible");
    els.reviewItems.innerHTML = "";
    return;
  }
  els.reviewQueue.classList.add("visible");
  els.reviewItems.innerHTML = items.slice(0, 18).map(renderReviewItem).join("");
  els.reviewItems.querySelectorAll("[data-review-action]").forEach((button) => {
    button.addEventListener("click", () => setReviewStatus(button.dataset.jobId, button.dataset.reviewAction));
  });
  els.reviewItems.querySelectorAll("[data-preview-output]").forEach((button) => {
    button.addEventListener("click", () => openLightbox(button.dataset.previewOutput, button.dataset.title));
  });
}

function renderReviewItem(item) {
  const title = `${item.product_name || "-"} / ${item.model_breed || "-"} / ${item.scene_id || "-"} / ${item.view || "-"}`;
  const issues = (item.issues || []).join(", ") || "-";
  const detectedSubject = item.detected_subject || "";
  const detectedView = item.detected_view || "";
  const visualScore = Number(item.view_confidence || 0);
  const visualLine =
    detectedSubject || detectedView
      ? `<span>视觉：${escapeHtml(detectedSubject || "-")}/${escapeHtml(detectedView || "-")} · ${escapeHtml(
          visualScore.toFixed(2)
        )}</span>`
      : "";
  const canPreview = item.output_path && item.width > 0 && item.height > 0;
  const outputUrl = canPreview ? `/media?path=${encodeURIComponent(item.output_path)}` : "";
  const thumbnail = canPreview
    ? `<button class="review-thumb" data-preview-output="${outputUrl}" data-title="${escapeHtml(title)}"><img src="${outputUrl}" alt="" loading="lazy" /></button>`
    : `<div class="review-thumb missing">无图</div>`;
  const preview = canPreview
    ? `<button class="review-preview" data-preview-output="${outputUrl}" data-title="${escapeHtml(title)}">查看</button>`
    : `<span class="review-preview disabled">无图</span>`;
  return `
    <article class="review-item ${escapeHtml(item.review_status || "")}">
      ${thumbnail}
      <div class="review-body">
        <div class="review-main">
          <strong title="${escapeHtml(title)}">${escapeHtml(title)}</strong>
          <span>${escapeHtml(item.review_status || "-")} · ${escapeHtml(String(item.width || 0))}x${escapeHtml(String(item.height || 0))}</span>
          ${visualLine}
          <span title="问题：${escapeHtml(issues)}">问题：${escapeHtml(issues)}</span>
        </div>
        <div class="review-buttons">
          ${preview}
          <button data-job-id="${escapeHtml(item.job_id)}" data-review-action="approved">通过</button>
          <button data-job-id="${escapeHtml(item.job_id)}" data-review-action="revision">返修</button>
          <button data-job-id="${escapeHtml(item.job_id)}" data-review-action="regenerate">重出</button>
        </div>
      </div>
    </article>
  `;
}

function openLightbox(src, title) {
  els.lightboxImage.src = src;
  els.lightboxTitle.textContent = title || "";
  els.lightbox.classList.remove("hidden");
}

function closeLightbox() {
  els.lightbox.classList.add("hidden");
  els.lightboxImage.src = "";
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function sourceModeLabel(mode) {
  const labels = {
    standard: "标准命名",
    inferred_raw: "按正面/背面/侧面文件名识别",
    visual_ai: "本地视觉模型识别",
    visual_failed: "视觉识别失败，已拦截",
    unknown: "未识别",
  };
  return labels[mode] || mode || "未识别";
}

els.scanButton.addEventListener("click", scanProducts);
els.rescanButton.addEventListener("click", scanProducts);
els.selectAllScenes.addEventListener("click", () => {
  if (state.selectedScenes.size === state.scenes.length) state.selectedScenes.clear();
  else state.scenes.forEach((scene) => state.selectedScenes.add(scene.name));
  renderScenes();
});
els.runButton.addEventListener("click", startRun);
els.stopButton.addEventListener("click", stopRun);
els.auditButton.addEventListener("click", auditOutputs);
els.regenerateButton.addEventListener("click", regenerateReviewItems);
els.closeLightbox.addEventListener("click", closeLightbox);
els.lightbox.addEventListener("click", (event) => {
  if (event.target === els.lightbox) closeLightbox();
});

boot().catch((error) => {
  els.configSummary.textContent = error.message;
});
setInterval(() => {
  pollRunState().catch(() => {});
}, 1200);
