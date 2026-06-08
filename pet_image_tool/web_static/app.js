const state = {
  productRoot: "",
  products: [],
  models: [],
  scenes: [],
  workflowReadiness: null,
  selectedModel: "",
  selectedScenes: new Set(),
  review: null,
};

const els = {
  tabs: document.querySelectorAll("[data-tab]"),
  pages: document.querySelectorAll(".page"),
  configSummary: document.getElementById("configSummary"),
  workflowSummary: document.getElementById("workflowSummary"),
  productRoot: document.getElementById("productRoot"),
  scanButton: document.getElementById("scanButton"),
  rescanButton: document.getElementById("rescanButton"),
  batchPreflightButton: document.getElementById("batchPreflightButton"),
  exportBatchImagegenButton: document.getElementById("exportBatchImagegenButton"),
  imagegenBatchStatusButton: document.getElementById("imagegenBatchStatusButton"),
  importImagegenBatchButton: document.getElementById("importImagegenBatchButton"),
  imagegenOutputRoot: document.getElementById("imagegenOutputRoot"),
  batchSummary: document.getElementById("batchSummary"),
  productCount: document.getElementById("productCount"),
  products: document.getElementById("products"),
  models: document.getElementById("models"),
  scenes: document.getElementById("scenes"),
  modelPresets: document.getElementById("modelPresets"),
  scenePresets: document.getElementById("scenePresets"),
  modelForm: document.getElementById("modelForm"),
  sceneForm: document.getElementById("sceneForm"),
  selectAllScenes: document.getElementById("selectAllScenes"),
  runButton: document.getElementById("runButton"),
  runbar: document.querySelector(".runbar"),
  stopButton: document.getElementById("stopButton"),
  auditButton: document.getElementById("auditButton"),
  auditViewAnchors: document.getElementById("auditViewAnchors"),
  includeAutoFailed: document.getElementById("includeAutoFailed"),
  exportCsvButton: document.getElementById("exportCsvButton"),
  regenerateButton: document.getElementById("regenerateButton"),
  deleteAllReviewButton: document.getElementById("deleteAllReviewButton"),
  progressFill: document.getElementById("progressFill"),
  statusText: document.getElementById("statusText"),
  reviewSummary: document.getElementById("reviewSummary"),
  reviewManifest: document.getElementById("reviewManifest"),
  reviewQueue: document.getElementById("reviewQueue"),
  reviewItems: document.getElementById("reviewItems"),
  deliveryForm: document.getElementById("deliveryForm"),
  deliveryProduct: document.getElementById("deliveryProduct"),
  deliveryModelBreed: document.getElementById("deliveryModelBreed"),
  deliveryOutputRoot: document.getElementById("deliveryOutputRoot"),
  validateDeliveryButton: document.getElementById("validateDeliveryButton"),
  deliveryStatus: document.getElementById("deliveryStatus"),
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
  els.configSummary.textContent = `模特库：${payload.config.model_library_path}　场景库：${payload.config.scene_library_path}`;
  updateWorkflowReadiness(payload.workflow_readiness);
  state.selectedModel = payload.libraries.models[0]?.name || "";
  const preferredScenes = ["秋日街头", "室内衣帽间"];
  preferredScenes.forEach((name) => {
    if (payload.libraries.scenes.some((scene) => scene.name === name)) state.selectedScenes.add(name);
  });
  if (state.selectedScenes.size === 0) {
    payload.libraries.scenes.slice(0, 2).forEach((scene) => state.selectedScenes.add(scene.name));
  }
  updateLibraries(payload.libraries);
  updateReview(payload.review);
  updateRunState(payload.run);
}

function updateWorkflowReadiness(readiness) {
  state.workflowReadiness = readiness || { ready: false, issues: [] };
  const issues = state.workflowReadiness.issues || [];
  if (state.workflowReadiness.ready) {
    els.workflowSummary.textContent = "正式工作流已就绪";
    els.workflowSummary.className = "workflow-summary ready";
    return;
  }
  els.workflowSummary.textContent = issues.length
    ? `$imagegen 正式流程可用；ComfyUI 备用链路未就绪：${issues.map((issue) => issue.message).join("；")}`
    : "$imagegen 正式流程可用；ComfyUI 备用链路未就绪";
  els.workflowSummary.className = "workflow-summary warning";
}

function updateLibraries(libraries) {
  state.models = libraries.models;
  state.scenes = libraries.scenes;
  if (!state.models.some((model) => model.name === state.selectedModel)) {
    state.selectedModel = state.models[0]?.name || "";
  }
  state.selectedScenes = new Set([...state.selectedScenes].filter((name) => state.scenes.some((scene) => scene.name === name)));
  renderModels();
  renderScenes();
  renderPresetManagers();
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
  els.products.querySelectorAll("[data-save-mapping]").forEach((button) => {
    button.addEventListener("click", () => saveProductMapping(button.dataset.saveMapping).catch(showError));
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
  const mapping = renderManualMapping(product);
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
      ${mapping}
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

function renderManualMapping(product) {
  const images = product.images || [];
  if (!images.length) return "";
  const rows = Object.entries(product.views)
    .map(([key, item]) => {
      const selectedPath = product.mapping?.[key] || item.path || "";
      const options = [
        `<option value="">选择图片</option>`,
        ...images.map((image) => {
          const selected = image.path === selectedPath ? "selected" : "";
          return `<option value="${escapeHtml(image.path)}" ${selected}>${escapeHtml(image.name)}</option>`;
        }),
      ].join("");
      return `
        <label>
          <span>${escapeHtml(item.label)}</span>
          <select data-map-view="${escapeHtml(product.name)}:${escapeHtml(key)}">${options}</select>
        </label>
      `;
    })
    .join("");
  return `
    <div class="manual-mapping">
      <div class="mapping-header">
        <strong>手动指定正反面</strong>
        <button data-save-mapping="${escapeHtml(product.name)}">保存映射</button>
      </div>
      <div class="mapping-grid">${rows}</div>
    </div>
  `;
}

async function saveProductMapping(productName) {
  const product = state.products.find((item) => item.name === productName);
  if (!product) return;
  const mapping = {};
  Object.keys(product.views).forEach((key) => {
    mapping[key] = document.querySelector(`[data-map-view="${cssEscape(`${productName}:${key}`)}"]`)?.value || "";
  });
  const payload = await requestJson("/api/product-mapping", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ productRoot: state.productRoot, productName, mapping }),
  });
  state.products = payload.products;
  renderProducts();
  els.summary.textContent = `${productName} 的正反面映射已保存`;
  els.summary.classList.add("visible");
}

function renderModels() {
  els.models.innerHTML = state.models
    .map((model) => {
      const selected = model.name === state.selectedModel ? "selected" : "";
      return `
        <button class="model-card ${selected}" data-model="${escapeHtml(model.name)}">
          <div class="model-avatar"><img class="asset-thumb" src="${model.thumbnail}" alt="" /></div>
          <div class="model-name">${escapeHtml(model.label || model.name)}</div>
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
          <div class="scene-name">${escapeHtml(scene.label || scene.name)}</div>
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

function renderPresetManagers() {
  els.modelPresets.innerHTML = state.models.map(renderModelPresetCard).join("");
  els.scenePresets.innerHTML = state.scenes.map(renderScenePresetCard).join("");
  els.modelPresets.querySelectorAll("[data-delete-model]").forEach((button) => {
    button.addEventListener("click", () => deleteModelPreset(button.dataset.deleteModel));
  });
  els.scenePresets.querySelectorAll("[data-delete-scene]").forEach((button) => {
    button.addEventListener("click", () => deleteScenePreset(button.dataset.deleteScene));
  });
  document.querySelectorAll("[data-save-prompt]").forEach((button) => {
    button.addEventListener("click", () => savePrompt(button.dataset.promptKind, button.dataset.assetId));
  });
  document.querySelectorAll("[data-manager-preview]").forEach((button) => {
    button.addEventListener("click", () => openLightbox(button.dataset.managerPreview, button.dataset.title));
  });
}

function renderModelPresetCard(model) {
  const promptStatus = model.prompt ? "Prompt 已生成" : "缺少 Prompt";
  return `
    <article class="manager-card">
      <button class="manager-thumb" data-manager-preview="${escapeHtml(model.thumbnail)}" data-title="${escapeHtml(model.label || model.name)}">
        <img src="${escapeHtml(model.thumbnail)}" alt="" />
      </button>
      <div class="manager-main">
        <strong>${escapeHtml(model.label || model.name)}</strong>
        <span>${escapeHtml(model.breed || model.name)} · ${model.preset ? "预设" : "旧素材"}</span>
        <span>${promptStatus}</span>
        <textarea data-prompt-positive="model:${escapeHtml(model.id || model.name)}" placeholder="模特正向 Prompt">${escapeHtml(model.prompt || "")}</textarea>
        <textarea data-prompt-negative="model:${escapeHtml(model.id || model.name)}" placeholder="模特负向 Prompt">${escapeHtml(model.negative_prompt || "")}</textarea>
        <textarea data-prompt-note="model:${escapeHtml(model.id || model.name)}" placeholder="模特备注">${escapeHtml(model.note || "")}</textarea>
        <div class="manager-actions">
          <button data-save-prompt="true" data-prompt-kind="model" data-asset-id="${escapeHtml(model.id || model.name)}">保存 Prompt</button>
          <button class="danger-link" data-delete-model="${escapeHtml(model.id || model.name)}">删除</button>
        </div>
      </div>
    </article>
  `;
}

function renderScenePresetCard(scene) {
  const promptStatus = scene.prompt ? "Prompt 已生成" : "缺少 Prompt";
  return `
    <article class="manager-card">
      <button class="manager-thumb" data-manager-preview="${escapeHtml(scene.thumbnail)}" data-title="${escapeHtml(scene.label || scene.name)}">
        <img src="${escapeHtml(scene.thumbnail)}" alt="" />
      </button>
      <div class="manager-main">
        <strong>${escapeHtml(scene.label || scene.name)}</strong>
        <span>${escapeHtml(scene.category || "未分类")} · ${scene.preset ? "预设" : "旧素材"}</span>
        <span>${promptStatus}</span>
        <textarea data-prompt-positive="scene:${escapeHtml(scene.id || scene.name)}" placeholder="场景正向 Prompt">${escapeHtml(scene.prompt || "")}</textarea>
        <textarea data-prompt-negative="scene:${escapeHtml(scene.id || scene.name)}" placeholder="场景负向 Prompt">${escapeHtml(scene.negative_prompt || "")}</textarea>
        <textarea data-prompt-note="scene:${escapeHtml(scene.id || scene.name)}" placeholder="场景备注">${escapeHtml(scene.note || "")}</textarea>
        <div class="manager-actions">
          <button data-save-prompt="true" data-prompt-kind="scene" data-asset-id="${escapeHtml(scene.id || scene.name)}">保存 Prompt</button>
          <button class="danger-link" data-delete-scene="${escapeHtml(scene.id || scene.name)}">删除</button>
        </div>
      </div>
    </article>
  `;
}

async function createModelPreset(event) {
  event.preventDefault();
  const formData = new FormData(els.modelForm);
  const payload = await requestJson("/api/model-create", { method: "POST", body: formData });
  updateLibraries(payload.libraries);
  els.modelForm.reset();
  els.summary.textContent = "模特预设已新增，prompt 已同步生成";
  els.summary.classList.add("visible");
}

async function createScenePreset(event) {
  event.preventDefault();
  const formData = new FormData(els.sceneForm);
  const payload = await requestJson("/api/scene-create", { method: "POST", body: formData });
  updateLibraries(payload.libraries);
  els.sceneForm.reset();
  els.summary.textContent = "场景预设已新增，prompt 已同步生成";
  els.summary.classList.add("visible");
}

async function deleteModelPreset(modelId) {
  if (!window.confirm("删除后会移入 _deleted_assets，不会永久删除。确定删除这个模特预设吗？")) return;
  const payload = await requestJson("/api/model-delete", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ modelId }),
  });
  updateLibraries(payload.libraries);
}

async function deleteScenePreset(sceneId) {
  if (!window.confirm("删除后会移入 _deleted_assets，不会永久删除。确定删除这个场景预设吗？")) return;
  const payload = await requestJson("/api/scene-delete", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ sceneId }),
  });
  updateLibraries(payload.libraries);
}

async function savePrompt(kind, assetId) {
  const key = `${kind}:${assetId}`;
  const positive = document.querySelector(`[data-prompt-positive="${cssEscape(key)}"]`)?.value || "";
  const negative = document.querySelector(`[data-prompt-negative="${cssEscape(key)}"]`)?.value || "";
  const note = document.querySelector(`[data-prompt-note="${cssEscape(key)}"]`)?.value || "";
  const payload = await requestJson("/api/prompt-update", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ kind, id: assetId, positivePrompt: positive, negativePrompt: negative, note }),
  });
  updateLibraries(payload.libraries);
  els.summary.textContent = "Prompt 已保存";
  els.summary.classList.add("visible");
}

async function batchPreflight() {
  if (!state.productRoot) await scanProducts();
  const payload = await requestJson("/api/batch-preflight", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ productRoot: state.productRoot, model: state.selectedModel, scenes: [...state.selectedScenes] }),
  });
  els.batchSummary.textContent = `批量预检：${payload.summary.passed}/${payload.summary.total} 通过，未通过 ${payload.summary.failed}`;
  els.summary.textContent = payload.summary.text;
  els.summary.classList.add("visible");
}

async function exportBatchImagegenJobs() {
  if (!state.productRoot) await scanProducts();
  const payload = await requestJson("/api/export-imagegen-batch", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      productRoot: state.productRoot,
      model: state.selectedModel,
      scenes: [...state.selectedScenes],
      outputRoot: els.imagegenOutputRoot.value.trim(),
    }),
  });
  els.batchSummary.textContent = `批量 $imagegen 任务包已导出：${payload.package_path}`;
  els.summary.textContent = payload.package_path;
  els.summary.classList.add("visible");
}

async function refreshImagegenBatchStatus() {
  const payload = await requestJson("/api/imagegen-batch-status", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({}),
  });
  renderImagegenBatchStatus(payload.status);
}

async function importImagegenBatchOutputs() {
  const payload = await requestJson("/api/imagegen-batch-import", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({}),
  });
  renderImagegenBatchStatus(payload.status);
  updateReview(payload.review);
  els.summary.textContent = `已导入 ${payload.summary.imported} 张，缺失输出 ${payload.summary.skipped_missing} 张，已存在 ${payload.summary.skipped_existing} 张`;
  els.summary.classList.add("visible");
}

function renderImagegenBatchStatus(status) {
  const missing = (status.missing_items || [])
    .slice(0, 5)
    .map((item) => `${item.product_name} / ${item.model_breed} / ${item.scene_id} / ${item.view}`)
    .join("；");
  const missingText = missing ? `。缺失项：${missing}${status.missing_items.length > 5 ? " 等" : ""}` : "";
  els.batchSummary.textContent = `$imagegen任务包：${status.imported}/${status.total} 已导入，${status.output_exists} 张已落盘，${status.pending_import} 张待导入，${status.missing_outputs} 张未生成。${status.diagnostic_message || ""}${missingText}`;
}

async function exportDeliveryPackage(event) {
  event.preventDefault();
  const payload = await requestJson("/api/delivery-export", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      productName: els.deliveryProduct.value.trim(),
      modelBreed: els.deliveryModelBreed.value.trim(),
      outputRoot: els.deliveryOutputRoot.value.trim(),
    }),
  });
  renderDeliveryStatus(payload.report, payload.package_root);
}

async function validateDeliveryPackage() {
  const payload = await requestJson("/api/delivery-validate", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ packageRoot: els.deliveryOutputRoot.value.trim() }),
  });
  renderDeliveryStatus(payload.report, els.deliveryOutputRoot.value.trim());
}

function renderDeliveryStatus(report, packageRoot) {
  const issues = report.issues?.length ? report.issues.join("；") : "无";
  const warnings = report.warnings?.length ? report.warnings.join("；") : "无";
  els.deliveryStatus.innerHTML = `
    <strong>${report.passed ? "验证通过" : "验证未通过"}</strong>
    <span>交付目录：${escapeHtml(packageRoot || "")}</span>
    <span>交付项：${escapeHtml(String(report.item_count || 0))}，文件：${escapeHtml(String(report.file_count || 0))}</span>
    <span>问题：${escapeHtml(issues)}</span>
    <span>提醒：${escapeHtml(warnings)}</span>
  `;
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
  if (state.workflowReadiness && !state.workflowReadiness.ready) {
    const issues = state.workflowReadiness.issues || [];
    const message = issues.length ? issues.map((issue) => issue.message).join("；") : "正式工作流未就绪";
    els.statusText.textContent = "ComfyUI 备用链路未就绪";
    els.summary.textContent = `${message}。正式出图请使用上方“导出 $imagegen 任务包 -> 检查任务包状态 -> 导入已生成图片”流程。`;
    els.summary.classList.add("visible");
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

async function toggleQualityIssue(jobId, qualityIssue) {
  const label = qualityIssueLabel(qualityIssue);
  const payload = await requestJson("/api/review-quality", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ jobId, qualityIssue, note: `人工质检：${label}` }),
  });
  updateReview(payload.review);
}

async function deleteReviewItem(jobId) {
  const payload = await requestJson("/api/review-delete", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ jobId }),
  });
  updateReview(payload.review);
}

async function deleteAllReviewItems() {
  if (!window.confirm("只从审核清单删除全部项目，不会删除文件夹里的图片。确定删除吗？")) return;
  els.deleteAllReviewButton.disabled = true;
  try {
    const payload = await requestJson("/api/review-delete-all", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({}),
    });
    updateReview(payload.review);
  } finally {
    els.deleteAllReviewButton.disabled = false;
  }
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
        auditViewAnchors: Boolean(els.auditViewAnchors?.checked),
      }),
    });
    updateReview(payload.review);
    els.summary.textContent = `重出完成：${payload.summary.succeeded}/${payload.summary.total} 成功，失败 ${payload.summary.failed}`;
    els.summary.classList.add("visible");
  } finally {
    els.regenerateButton.disabled = false;
  }
}

async function exportReviewCsv() {
  els.exportCsvButton.disabled = true;
  try {
    const payload = await requestJson("/api/export-review-csv", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({}),
    });
    updateReview(payload.review);
    if (payload.csv_url) {
      window.open(payload.csv_url, "_blank");
    }
  } finally {
    els.exportCsvButton.disabled = false;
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
  els.reviewItems.querySelectorAll("[data-review-delete]").forEach((button) => {
    button.addEventListener("click", () => deleteReviewItem(button.dataset.jobId));
  });
  els.reviewItems.querySelectorAll("[data-quality-issue]").forEach((button) => {
    button.addEventListener("click", () => toggleQualityIssue(button.dataset.jobId, button.dataset.qualityIssue));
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
  const engine = item.generation_engine || "pipeline";
  const qualityIssues = item.quality_issues || [];
  const qualityLine = qualityIssues.length
    ? `<span>质检：${qualityIssues.map((issue) => escapeHtml(qualityIssueLabel(issue))).join(" / ")}</span>`
    : "";
  const semanticLine = renderSemanticChecks(item.product_semantic_checks || {});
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
          <span>${escapeHtml(item.review_status || "-")} · ${escapeHtml(engine)} · ${escapeHtml(String(item.width || 0))}x${escapeHtml(String(item.height || 0))}</span>
          ${visualLine}
          ${semanticLine}
          ${qualityLine}
          <span title="问题：${escapeHtml(issues)}">问题：${escapeHtml(issues)}</span>
        </div>
        <div class="review-buttons">
          ${preview}
          <button data-job-id="${escapeHtml(item.job_id)}" data-review-action="approved">通过</button>
          <button data-job-id="${escapeHtml(item.job_id)}" data-review-action="revision">返修</button>
          <button data-job-id="${escapeHtml(item.job_id)}" data-review-action="regenerate">重出</button>
          ${renderQualityButton(item, qualityIssues, "product_detail", "细节")}
          ${renderQualityButton(item, qualityIssues, "garment_fit", "版型")}
          ${renderQualityButton(item, qualityIssues, "view_anchor", "视角")}
          ${renderQualityButton(item, qualityIssues, "model_identity", "模特")}
          ${renderQualityButton(item, qualityIssues, "scene_match", "场景")}
          <button class="danger-link" data-job-id="${escapeHtml(item.job_id)}" data-review-delete="true">删除</button>
        </div>
      </div>
    </article>
  `;
}

function renderSemanticChecks(checks) {
  const pending = Object.entries(checks)
    .filter(([, status]) => status)
    .map(([key]) => semanticCheckLabel(key));
  if (!pending.length) return "";
  return `<span class="semantic-line" title="${escapeHtml(JSON.stringify(checks))}">语义待检：${pending.map(escapeHtml).join(" / ")}</span>`;
}

function renderQualityButton(item, qualityIssues, issue, label) {
  const active = qualityIssues.includes(issue) ? "quality-active" : "";
  return `<button class="${active}" data-job-id="${escapeHtml(item.job_id)}" data-quality-issue="${issue}">${label}</button>`;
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
    manual_mapping: "手动映射",
    visual_failed: "视觉识别失败，已拦截",
    needs_manual_mapping: "需标准命名或手动整理",
    unknown: "未识别",
  };
  return labels[mode] || mode || "未识别";
}

function qualityIssueLabel(issue) {
  const labels = {
    product_detail: "细节",
    garment_fit: "版型",
    view_anchor: "视角",
    model_identity: "模特",
    scene_match: "场景",
  };
  return labels[issue] || issue || "-";
}

function semanticCheckLabel(key) {
  const labels = {
    color: "颜色",
    print_pattern: "图案",
    silhouette: "版型",
    material_texture: "材质",
    structural_details: "结构",
  };
  return labels[key] || key || "-";
}

function cssEscape(value) {
  if (window.CSS && window.CSS.escape) return window.CSS.escape(value);
  return String(value).replaceAll('"', '\\"');
}

els.scanButton.addEventListener("click", scanProducts);
els.rescanButton.addEventListener("click", scanProducts);
els.batchPreflightButton.addEventListener("click", () => batchPreflight().catch(showError));
els.exportBatchImagegenButton.addEventListener("click", () => exportBatchImagegenJobs().catch(showError));
els.imagegenBatchStatusButton.addEventListener("click", () => refreshImagegenBatchStatus().catch(showError));
els.importImagegenBatchButton.addEventListener("click", () => importImagegenBatchOutputs().catch(showError));
els.tabs.forEach((button) => {
  button.addEventListener("click", () => {
    els.tabs.forEach((tab) => tab.classList.toggle("active", tab === button));
    els.pages.forEach((page) => page.classList.toggle("active", page.id === button.dataset.tab));
    els.runbar.classList.toggle("hidden", button.dataset.tab !== "productionPage");
  });
});
els.selectAllScenes.addEventListener("click", () => {
  if (state.selectedScenes.size === state.scenes.length) state.selectedScenes.clear();
  else state.scenes.forEach((scene) => state.selectedScenes.add(scene.name));
  renderScenes();
});
els.modelForm.addEventListener("submit", (event) => {
  createModelPreset(event).catch((error) => {
    els.summary.textContent = error.message;
    els.summary.classList.add("visible");
  });
});
els.sceneForm.addEventListener("submit", (event) => {
  createScenePreset(event).catch((error) => {
    els.summary.textContent = error.message;
    els.summary.classList.add("visible");
  });
});
els.runButton.addEventListener("click", () => {
  startRun().catch((error) => {
    els.statusText.textContent = error.message;
    els.summary.textContent = error.message;
    els.summary.classList.add("visible");
  });
});
els.stopButton.addEventListener("click", stopRun);
els.auditButton.addEventListener("click", auditOutputs);
els.exportCsvButton.addEventListener("click", exportReviewCsv);
els.regenerateButton.addEventListener("click", regenerateReviewItems);
els.deleteAllReviewButton.addEventListener("click", deleteAllReviewItems);
els.deliveryForm.addEventListener("submit", (event) => {
  exportDeliveryPackage(event).catch(showError);
});
els.validateDeliveryButton.addEventListener("click", () => validateDeliveryPackage().catch(showError));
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

function showError(error) {
  els.summary.textContent = error.message;
  els.summary.classList.add("visible");
}
