const state = {
  productRoot: "",
  adminAllUploads: false,
  products: [],
  models: [],
  scenes: [],
  sceneLibraryOwner: "all",
  sceneLibraryQuery: "",
  sceneDetailId: "",
  sceneDetailSavedValues: "",
  sceneDetailSaving: false,
  sceneCreateSaving: false,
  sceneCreateInitialValues: "",
  sceneModalReturn: null,
  workflowReadiness: null,
  selectedModels: new Set(),
  selectedScenes: new Set(),
  selectedViews: new Set(["front", "side", "back"]),
  selectedProducts: new Set(),
  productFilter: "all",
  review: null,
  reviewFilter: "all",
  reviewOperatorFilter: "",
  reviewStartDate: "",
  reviewEndDate: "",
  reviewPage: 1,
  selectedReviewJobIds: new Set(),
  selectedRegenerateJobIds: new Set(),
  reviewTrashItems: [],
  reviewTrashCount: 0,
  reviewTrashRetentionHours: 36,
  selectedReviewTrashIds: new Set(),
  imagegenTasks: [],
  currentPackagePath: "",
  imagegenStatusPollTimer: null,
  imagegenStatusPollInFlight: false,
  imagegenPending: false,
  lastImagegenStatus: null,
  lastProductScanUsedVisual: false,
  arkReadiness: null,
  reviewIssueDialogItem: null,
  account: null,
  plans: [],
  billingLedger: [],
  billingLedgerUserId: null,
  billing: null,
  referenceUnitPriceCents: 0,
  adminAccounts: [],
  reviewAssetSummary: null,
  operatorDailySummary: [],
  costDashboard: null,
  costRiskOnly: false,
  modelPickerRendered: false,
  scenePickerRendered: false,
  modelPresetsRendered: false,
  scenePresetsRendered: false,
  uploadingProductFolders: false,
};

const DEFAULT_ARK_IMAGE_MODEL = "doubao-seedream-5-0-260128";
const REVIEW_PAGE_SIZE = 40;
const REQUIRED_PRODUCT_VIEW_KEYS = ["model_front", "model_side", "model_back"];
const OUTPUT_VIEW_LABELS = {
  front: "正面",
  side: "侧面",
  back: "背面",
};
const ARK_ASPECT_SIZES = {
  "1:1": "2048x2048",
  "3:4": "1728x2304",
  "4:3": "2304x1728",
  "9:16": "1536x2736",
  "16:9": "2736x1536",
};
const adminOnlyPages = new Set(["modelPage"]);

const els = {
  imageBaseUrlInput: document.getElementById("imageBaseUrlInput"),
  imageBaseUrlField: document.getElementById("imageBaseUrlField"),
  accountImageBaseUrlInput: document.getElementById("accountImageBaseUrlInput"),
  accountImageBaseUrlField: document.getElementById("accountImageBaseUrlField"),
  imageProviderSelect: document.getElementById("imageProviderSelect"),
  imageKeyProviderSelect: document.getElementById("imageKeyProviderSelect"),
  accountImageKeyProviderSelect: document.getElementById("accountImageKeyProviderSelect"),
  costProviderSelect: document.getElementById("costProviderSelect"),
  appShell: document.querySelector(".app-shell"),
  authGate: document.getElementById("authGate"),
  workspaceShell: document.getElementById("workspaceShell"),
  tabs: document.querySelectorAll("[data-tab]"),
  pages: document.querySelectorAll(".page"),
  configSummary: document.getElementById("configSummary"),
  returnWorkbenchLink: document.getElementById("returnWorkbenchLink"),
  workflowSummary: document.getElementById("workflowSummary"),
  openInfoDialog: document.getElementById("openInfoDialog"),
  infoManagementDialog: document.getElementById("infoManagementDialog"),
  closeInfoDialog: document.getElementById("closeInfoDialog"),
  infoDialogTabs: document.getElementById("infoDialogTabs"),
  infoSummaryToday: document.getElementById("infoSummaryToday"),
  infoSummaryMonth: document.getElementById("infoSummaryMonth"),
  infoSummaryYear: document.getElementById("infoSummaryYear"),
  infoDailyStartDate: document.getElementById("infoDailyStartDate"),
  infoDailyEndDate: document.getElementById("infoDailyEndDate"),
  infoDailyUserFilter: document.getElementById("infoDailyUserFilter"),
  refreshInfoDailyButton: document.getElementById("refreshInfoDailyButton"),
  infoDailyStatus: document.getElementById("infoDailyStatus"),
  infoDailyTable: document.getElementById("infoDailyTable"),
  infoCustomRange: document.getElementById("infoCustomRange"),
  costConfirmedAmount: document.getElementById("costConfirmedAmount"),
  costConfirmedImages: document.getElementById("costConfirmedImages"),
  costRiskAmount: document.getElementById("costRiskAmount"),
  costRiskImages: document.getElementById("costRiskImages"),
  costMaximumAmount: document.getElementById("costMaximumAmount"),
  costHistoricalAmount: document.getElementById("costHistoricalAmount"),
  costHistoricalImages: document.getElementById("costHistoricalImages"),
  costRangeLabel: document.getElementById("costRangeLabel"),
  costTrendChart: document.getElementById("costTrendChart"),
  costRiskTaskCount: document.getElementById("costRiskTaskCount"),
  costRiskTasks: document.getElementById("costRiskTasks"),
  costCallTable: document.getElementById("costCallTable"),
  costRiskOnly: document.getElementById("costRiskOnly"),
  infoTaskDate: document.getElementById("infoTaskDate"),
  infoTaskSearch: document.getElementById("infoTaskSearch"),
  refreshInfoTasksButton: document.getElementById("refreshInfoTasksButton"),
  infoTaskStatus: document.getElementById("infoTaskStatus"),
  infoTaskTable: document.getElementById("infoTaskTable"),
  accountPanel: document.getElementById("accountPanel"),
  loginPage: document.getElementById("loginPage"),
  loginForm: document.getElementById("loginForm"),
  authStatus: document.getElementById("authStatus"),
  loginGateStatus: document.getElementById("loginGateStatus"),
  plansStatus: document.getElementById("plansStatus"),
  plansTable: document.getElementById("plansTable"),
  refreshPlansButton: document.getElementById("refreshPlansButton"),
  billingLedgerDate: document.getElementById("billingLedgerDate"),
  billingLedgerStatus: document.getElementById("billingLedgerStatus"),
  billingLedgerTable: document.getElementById("billingLedgerTable"),
  refreshBillingLedgerButton: document.getElementById("refreshBillingLedgerButton"),
  infoAccountStatus: document.getElementById("infoAccountStatus"),
  infoAccountForm: document.getElementById("infoAccountForm"),
  adminBillingActionStatus: document.getElementById("adminBillingActionStatus"),
  adminAccountsStatus: document.getElementById("adminAccountsStatus"),
  adminAccountsTable: document.getElementById("adminAccountsTable"),
  refreshAdminAccountsButton: document.getElementById("refreshAdminAccountsButton"),
  referenceUnitPriceInput: document.getElementById("referenceUnitPriceInput"),
  saveReferenceUnitPriceButton: document.getElementById("saveReferenceUnitPriceButton"),
  infoTodayImagesMetric: document.getElementById("infoTodayImagesMetric"),
  infoTodaySpendMetric: document.getElementById("infoTodaySpendMetric"),
  openDirectorySettings: document.getElementById("openDirectorySettings"),
  directorySettingsDialog: document.getElementById("directorySettingsDialog"),
  directorySettingsStatus: document.getElementById("directorySettingsStatus"),
  closeDirectorySettings: document.getElementById("closeDirectorySettings"),
  cancelDirectorySettings: document.getElementById("cancelDirectorySettings"),
  openArkKeyConfig: document.getElementById("openArkKeyConfig"),
  arkKeyDialog: document.getElementById("arkKeyDialog"),
  closeArkKeyConfig: document.getElementById("closeArkKeyConfig"),
  arkKeyInput: document.getElementById("arkKeyInput"),
  saveArkKeyButton: document.getElementById("saveArkKeyButton"),
  arkKeyConfigStatus: document.getElementById("arkKeyConfigStatus"),
  accountArkKeyDialog: document.getElementById("accountArkKeyDialog"),
  accountArkKeyDialogTitle: document.getElementById("accountArkKeyDialogTitle"),
  accountArkKeyDialogMeta: document.getElementById("accountArkKeyDialogMeta"),
  accountArkKeyInput: document.getElementById("accountArkKeyInput"),
  accountArkSplitItemInput: document.getElementById("accountArkSplitItemInput"),
  accountArkNoteInput: document.getElementById("accountArkNoteInput"),
  accountArkKeyStatus: document.getElementById("accountArkKeyStatus"),
  saveAccountArkKeyButton: document.getElementById("saveAccountArkKeyButton"),
  closeAccountArkKeyDialog: document.getElementById("closeAccountArkKeyDialog"),
  reviewIssueDialog: document.getElementById("reviewIssueDialog"),
  reviewIssueDialogTitle: document.getElementById("reviewIssueDialogTitle"),
  closeReviewIssueDialog: document.getElementById("closeReviewIssueDialog"),
  reviewIssueDialogMeta: document.getElementById("reviewIssueDialogMeta"),
  reviewIssueDialogImage: document.getElementById("reviewIssueDialogImage"),
  reviewIssueDialogInfo: document.getElementById("reviewIssueDialogInfo"),
  reviewIssueDialogNote: document.getElementById("reviewIssueDialogNote"),
  reviewIssueDialogOptions: document.getElementById("reviewIssueDialogOptions"),
  reviewIssueDialogStatus: document.getElementById("reviewIssueDialogStatus"),
  reviewDialogApprove: document.getElementById("reviewDialogApprove"),
  reviewDialogRegenerate: document.getElementById("reviewDialogRegenerate"),
  directoryPickerDialog: document.getElementById("directoryPickerDialog"),
  directoryPickerTitle: document.getElementById("directoryPickerTitle"),
  directoryPickerHelp: document.getElementById("directoryPickerHelp"),
  directoryPickerPath: document.getElementById("directoryPickerPath"),
  directoryPickerGo: document.getElementById("directoryPickerGo"),
  directoryBreadcrumb: document.getElementById("directoryBreadcrumb"),
  directoryPickerUp: document.getElementById("directoryPickerUp"),
  directoryPickerShortcuts: document.getElementById("directoryPickerShortcuts"),
  directoryPickerList: document.getElementById("directoryPickerList"),
  directoryPickerStatus: document.getElementById("directoryPickerStatus"),
  directoryPickerSelect: document.getElementById("directoryPickerSelect"),
  directoryPickerClose: document.getElementById("directoryPickerClose"),
  productRoot: document.getElementById("productRoot"),
  productFolderUploadInput: document.getElementById("productFolderUploadInput"),
  uploadProductFolderButton: document.getElementById("uploadProductFolderButton"),
  deleteSelectedProductFoldersButton: document.getElementById("deleteSelectedProductFoldersButton"),
  productUploadStatus: document.getElementById("productUploadStatus"),
  productUploadDropzone: document.getElementById("productUploadDropzone"),
  productUploadProgress: document.getElementById("productUploadProgress"),
  chooseProductRoot: document.getElementById("chooseProductRoot"),
  scanButton: document.getElementById("scanButton"),
  aiScanButton: document.getElementById("aiScanButton"),
  rescanButton: document.getElementById("rescanButton"),
  exportBatchImagegenButton: document.getElementById("exportBatchImagegenButton"),
  arkModelInput: document.getElementById("arkModelInput"),
  arkModelField: document.getElementById("arkModelField"),
  promptVersionSelect: document.getElementById("promptVersionSelect"),
  arkAspectRatio: document.getElementById("arkAspectRatio"),
  imagegenBatchStatusButton: document.getElementById("imagegenBatchStatusButton"),
  importImagegenBatchButton: document.getElementById("importImagegenBatchButton"),
  imagegenOutputRoot: document.getElementById("imagegenOutputRoot"),
  chooseOutputRoot: document.getElementById("chooseOutputRoot"),
  imagegenProgressTitle: document.getElementById("imagegenProgressTitle"),
  imagegenProgressPercent: document.getElementById("imagegenProgressPercent"),
  imagegenProgressFill: document.getElementById("imagegenProgressFill"),
  imagegenProgressStats: document.getElementById("imagegenProgressStats"),
  imagegenProgressEta: document.getElementById("imagegenProgressEta"),
  productionNextStep: document.getElementById("productionNextStep"),
  batchSummary: document.getElementById("batchSummary"),
  productSelectionSummary: document.getElementById("productSelectionSummary"),
  productCount: document.getElementById("productCount"),
  productDoneCount: document.getElementById("productDoneCount"),
  productMissingCount: document.getElementById("productMissingCount"),
  productSearchInput: document.getElementById("productSearchInput"),
  selectedProductMetric: document.getElementById("selectedProductMetric"),
  selectedModelMetric: document.getElementById("selectedModelMetric"),
  selectedScenesMetric: document.getElementById("selectedScenesMetric"),
  selectedViewsMetric: document.getElementById("selectedViewsMetric"),
  selectedEngineMetric: document.getElementById("selectedEngineMetric"),
  estimatedImagesMetric: document.getElementById("estimatedImagesMetric"),
  products: document.getElementById("products"),
  selectAllProducts: document.getElementById("selectAllProducts"),
  taskHistory: document.getElementById("taskHistory"),
  taskSearchInput: document.getElementById("taskSearchInput"),
  models: document.getElementById("models"),
  scenes: document.getElementById("scenes"),
  openModelPicker: document.getElementById("openModelPicker"),
  openScenePicker: document.getElementById("openScenePicker"),
  closeModelPicker: document.getElementById("closeModelPicker"),
  closeScenePicker: document.getElementById("closeScenePicker"),
  modelPickerDialog: document.getElementById("modelPickerDialog"),
  scenePickerDialog: document.getElementById("scenePickerDialog"),
  selectedModelSummary: document.getElementById("selectedModelSummary"),
  selectedSceneSummary: document.getElementById("selectedSceneSummary"),
  outputViewInputs: document.querySelectorAll('input[name="outputViews"]'),
  modelPresets: document.getElementById("modelPresets"),
  scenePresets: document.getElementById("scenePresets"),
  sceneLibraryNotice: document.getElementById("sceneLibraryNotice"),
  openSceneCreate: document.getElementById("openSceneCreate"),
  sceneCreateDialog: document.getElementById("sceneCreateDialog"),
  closeSceneCreate: document.getElementById("closeSceneCreate"),
  cancelSceneCreate: document.getElementById("cancelSceneCreate"),
  sceneDetailDialog: document.getElementById("sceneDetailDialog"),
  sceneDetailForm: document.getElementById("sceneDetailForm"),
  sceneDetailLabel: document.getElementById("sceneDetailLabel"),
  sceneDetailImage: document.getElementById("sceneDetailImage"),
  sceneDetailOwner: document.getElementById("sceneDetailOwner"),
  sceneDetailPositive: document.getElementById("sceneDetailPositive"),
  sceneDetailNegative: document.getElementById("sceneDetailNegative"),
  sceneDetailNote: document.getElementById("sceneDetailNote"),
  sceneDetailStatus: document.getElementById("sceneDetailStatus"),
  saveSceneDetail: document.getElementById("saveSceneDetail"),
  closeSceneDetail: document.getElementById("closeSceneDetail"),
  cancelSceneDetail: document.getElementById("cancelSceneDetail"),
  sceneOwnerFilter: document.getElementById("sceneOwnerFilter"),
  sceneLibrarySearch: document.getElementById("sceneLibrarySearch"),
  searchSceneLibrary: document.getElementById("searchSceneLibrary"),
  sceneLibraryResultCount: document.getElementById("sceneLibraryResultCount"),
  clearSceneLibraryFilters: document.getElementById("clearSceneLibraryFilters"),
  sceneForm: document.getElementById("sceneForm"),
  sceneFormStatus: document.getElementById("sceneFormStatus"),
  sceneAccessScope: document.getElementById("sceneAccessScope"),
  sceneOwnerField: document.getElementById("sceneOwnerField"),
  sceneOwnerUserId: document.getElementById("sceneOwnerUserId"),
  sceneUploadAccessHint: document.getElementById("sceneUploadAccessHint"),
  selectAllScenes: document.getElementById("selectAllScenes"),
  auditButton: document.getElementById("auditButton"),
  auditViewAnchors: document.getElementById("auditViewAnchors"),
  includeAutoFailed: document.getElementById("includeAutoFailed"),
  reviewRegenerateEngine: document.getElementById("reviewRegenerateEngine"),
  selectCurrentReviewPageButton: document.getElementById("selectCurrentReviewPageButton"),
  selectAllRegenerateButton: document.getElementById("selectAllRegenerateButton"),
  clearRegenerateSelectionButton: document.getElementById("clearRegenerateSelectionButton"),
  batchApproveReviewButton: document.getElementById("batchApproveReviewButton"),
  regenerateButton: document.getElementById("regenerateButton"),
  deleteAllReviewButton: document.getElementById("deleteAllReviewButton"),
  deleteSelectedReviewButton: document.getElementById("deleteSelectedReviewButton"),
  reviewSummary: document.getElementById("reviewSummary"),
  reviewAllCount: document.getElementById("reviewAllCount"),
  reviewPendingCount: document.getElementById("reviewPendingCount"),
  reviewApprovedCount: document.getElementById("reviewApprovedCount"),
  reviewRetryCount: document.getElementById("reviewRetryCount"),
  reviewOperatorFilter: document.getElementById("reviewOperatorFilter"),
  reviewStartDate: document.getElementById("reviewStartDate"),
  reviewEndDate: document.getElementById("reviewEndDate"),
  applyReviewScopeFilters: document.getElementById("applyReviewScopeFilters"),
  clearReviewScopeFilters: document.getElementById("clearReviewScopeFilters"),
  exportReviewCsvButton: document.getElementById("exportReviewCsvButton"),
  downloadApprovedReviewButton: document.getElementById("downloadApprovedReviewButton"),
  reviewQueue: document.getElementById("reviewQueue"),
  reviewItems: document.getElementById("reviewItems"),
  reviewPagination: document.getElementById("reviewPagination"),
  summary: document.getElementById("summary"),
  lightbox: document.getElementById("lightbox"),
  lightboxImage: document.getElementById("lightboxImage"),
  lightboxTitle: document.getElementById("lightboxTitle"),
  closeLightbox: document.getElementById("closeLightbox"),
  taskDetailDialog: document.getElementById("taskDetailDialog"),
  taskDetailTitle: document.getElementById("taskDetailTitle"),
  taskDetailBody: document.getElementById("taskDetailBody"),
  closeTaskDetailDialog: document.getElementById("closeTaskDetailDialog"),
  generationConfirmDialog: document.getElementById("generationConfirmDialog"),
  generationConfirmBody: document.getElementById("generationConfirmBody"),
  cancelGenerationConfirm: document.getElementById("cancelGenerationConfirm"),
  submitGenerationConfirm: document.getElementById("submitGenerationConfirm"),
  reviewDeleteConfirmDialog: document.getElementById("reviewDeleteConfirmDialog"),
  reviewDeleteConfirmTitle: document.getElementById("reviewDeleteConfirmTitle"),
  reviewDeleteConfirmBody: document.getElementById("reviewDeleteConfirmBody"),
  reviewDeleteConfirmAck: document.getElementById("reviewDeleteConfirmAck"),
  reviewDeleteConfirmAckText: document.getElementById("reviewDeleteConfirmAckText"),
  cancelReviewDeleteConfirm: document.getElementById("cancelReviewDeleteConfirm"),
  switchToDownloadFromDelete: document.getElementById("switchToDownloadFromDelete"),
  submitReviewDeleteConfirm: document.getElementById("submitReviewDeleteConfirm"),
  openReviewTrashButton: document.getElementById("openReviewTrashButton"),
  reviewTrashDialog: document.getElementById("reviewTrashDialog"),
  closeReviewTrashDialog: document.getElementById("closeReviewTrashDialog"),
  selectAllReviewTrashButton: document.getElementById("selectAllReviewTrashButton"),
  clearReviewTrashSelectionButton: document.getElementById("clearReviewTrashSelectionButton"),
  restoreSelectedReviewTrashButton: document.getElementById("restoreSelectedReviewTrashButton"),
  reviewTrashStatus: document.getElementById("reviewTrashStatus"),
  reviewTrashList: document.getElementById("reviewTrashList"),
};

const directoryPickerState = {
  targetInput: null,
};

function apiErrorMessage(payload = {}, status = "") {
  const code = payload.error || payload.message || "";
  const messages = {
    INSUFFICIENT_BALANCE: "内部记录异常，请刷新后重试。",
    PRICE_NOT_CONFIGURED: "任务记录配置异常，请刷新后重试。",
    ADMIN_REQUIRED: "当前账号没有权限执行此操作。",
    TARGET_ACCOUNT_FORBIDDEN: "不能操作不属于当前管理员的账号。",
    login_required: "请先登录账号。",
    invalid_json: "提交内容格式不正确，请刷新后重试。",
  };
  return messages[code] || payload.message || code || `请求失败: ${status}`;
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  let payload = {};
  try {
    payload = await response.json();
  } catch (_) {
    payload = {};
  }
  if (!response.ok) {
    const error = new Error(apiErrorMessage(payload, response.status));
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return payload;
}

async function boot() {
  const payload = await loadInitialState();
  if (els.returnWorkbenchLink && payload.navigation?.workbench_url) {
    els.returnWorkbenchLink.href = payload.navigation.workbench_url;
    els.returnWorkbenchLink.hidden = false;
  }
  state.referenceUnitPriceCents = Number(payload.cost_reference?.unit_price_cents || 0);
  if (els.referenceUnitPriceInput) {
    els.referenceUnitPriceInput.value = state.referenceUnitPriceCents > 0
      ? (state.referenceUnitPriceCents / 100).toFixed(2)
      : "";
  }
  updateAccount(payload);
  updateBilling(payload);
  if (payload.preferences?.product_root) {
    if (els.productRoot) els.productRoot.value = payload.preferences.product_root;
    state.productRoot = payload.preferences.product_root;
  } else if (!payload.config?.product_root) {
    if (els.productRoot) els.productRoot.value = "";
    state.productRoot = "";
  }
  if (payload.preferences?.output_root && els.imagegenOutputRoot) {
    els.imagegenOutputRoot.value = payload.preferences.output_root;
    els.imagegenOutputRoot.placeholder = payload.preferences.output_root;
  }
  if (!payload.preferences?.output_root && payload.config?.output_root && els.imagegenOutputRoot) {
    els.imagegenOutputRoot.value = payload.config.output_root;
    els.imagegenOutputRoot.placeholder = payload.config.output_root;
  }
  applyImageProviderConfig(payload.image_provider_config);
  state.arkReadiness = payload.ark_readiness || null;
  renderArkKeyStatus(payload.ark_readiness, payload.config);
  if (state.imageProviderConfig) renderImageProviderStatus();
  updateWorkflowReadiness(payload.workflow_readiness);
  state.selectedModels.clear();
  state.selectedScenes.clear();
  updateLibraries(payload.libraries);
  updateReview(payload.review);
  updateReviewTrashCount(payload.review_trash_count ?? 0, payload.review_trash_retention_hours);
  updateReviewAssetSummary(payload.review_asset_summary);
  updateImagegenTasks(payload.imagegen_tasks || []);
  if (payload.imagegen_quota) {
    state.imagegenQuota = payload.imagegen_quota;
    renderImagegenQuotaBanner();
  }
  window.setTimeout(() => refreshInitialHistory().catch(() => {}), 800);
  renderProductionReadiness();
  if (isAdminAccount()) {
    loadAdminAccounts().catch(() => {});
  }
  if (state.account && (isAdminAccount() || els.productRoot?.value.trim())) {
    await scanProducts();
  }
}

async function refreshInitialHistory() {
  const [tasksPayload, reviewPayload] = await Promise.all([
    requestJson("/api/imagegen-tasks"),
    requestJson("/api/review"),
  ]);
  updateImagegenTasks(tasksPayload.tasks || []);
  updateReview(reviewPayload.review || null);
  if (reviewPayload.trash_count !== undefined) {
    updateReviewTrashCount(reviewPayload.trash_count, reviewPayload.retention_hours);
  }
}

async function loadInitialState() {
  try {
    return await requestJson("/api/state");
  } catch (error) {
    if (error.status !== 401) throw error;
    state.account = null;
    renderAccountBalance();
    renderAuthState();
    renderAdminAccess();
    return {
      config: {},
      preferences: {},
      libraries: { models: [], scenes: [] },
      review: null,
      imagegen_tasks: [],
      review_asset_summary: null,
      workflow_readiness: { ready: false, issues: [] },
      ark_readiness: null,
    };
  }
}

function updateBilling(payload = {}) {
  if (payload.billing) {
    state.billing = payload.billing;
  }
  refreshBillingReadinessDisplay();
}

function updateAccount(payload = {}) {
  state.account = payload.account || payload.user || payload.profile || state.account || null;
  renderAccountBalance();
  renderAuthState();
  renderAdminAccess();
  renderInfoDialog();
  refreshBillingReadinessDisplay();
}

function isAdminAccount() {
  const account = state.account || {};
  return Boolean(account.is_admin || account.admin || account.role === "admin" || account.role === "administrator");
}

function renderAccountBalance() {
  refreshBillingReadinessDisplay();
}

function setAuthStatus(message) {
  if (els.authStatus) els.authStatus.textContent = message;
  if (els.loginGateStatus) els.loginGateStatus.textContent = message;
}

function renderLoginGate() {
  const isSignedIn = Boolean(state.account?.email || state.account?.username || state.account?.name);
  document.documentElement.classList.remove("workbench-handoff-pending");
  if (els.appShell) {
    els.appShell.classList.remove("auth-checking");
    els.appShell.classList.toggle("logged-in", isSignedIn);
    els.appShell.classList.toggle("logged-out", !isSignedIn);
  }
  if (els.authGate) els.authGate.hidden = isSignedIn;
  if (els.workspaceShell) els.workspaceShell.hidden = !isSignedIn;
}

function applyBillingUpdate(billing) {
  if (!billing) return;
  const unitPrice = Number(billing.unit_price_cents || 0);
  if (unitPrice > 0) state.referenceUnitPriceCents = unitPrice;
  refreshBillingReadinessDisplay();
}

function renderAuthState() {
  const label = state.account?.email || state.account?.username || state.account?.name || "";
  renderLoginGate();
  if (els.loginPage) els.loginPage.classList.toggle("signed-in", Boolean(label));
  if (els.accountPanel) els.accountPanel.classList.toggle("signed-in", Boolean(label));
  if (els.loginForm) els.loginForm.hidden = true;
  const role = isAdminAccount() ? "管理员" : "普通用户";
  setAuthStatus(label ? `当前账号：${label} · ${role}` : "请从 PETCIRCLE 工作台进入 AI 出图，无需再次登录。");
}

function authErrorMessage(error) {
  const code = error?.payload?.error || error?.message || "";
  const messages = {
    invalid_credentials: "账号或密码不正确。",
    too_many_login_attempts: "登录失败次数过多，请稍后再试。",
    invalid_account_input: "请填写账号，并使用至少 6 位密码。",
    username_exists: "账号已存在，请换一个用户名。",
    login_required: "请先登录账号。",
  };
  return messages[code] || error?.message || "请求失败，请稍后再试。";
}

async function logoutAccount() {
  setAuthStatus("正在退出登录...");
  try {
    await requestJson("/api/auth/logout", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({}),
    });
    state.account = null;
    state.plans = [];
    state.billingLedger = [];
    state.billingLedgerUserId = null;
    state.adminAccounts = [];
  renderAccountBalance();
  renderAuthState();
  renderAdminAccess();
  renderAdminAccounts();
  renderInfoDialog();
  openTab("productionPage");
  } catch (error) {
    setAuthStatus(`退出失败：${error.message}`);
  } finally {
  }
}

function renderAdminAccess() {
  const isAdmin = isAdminAccount();
  document.querySelectorAll(".admin-only").forEach((element) => {
    element.hidden = !isAdmin;
    element.classList.toggle("visible-admin", isAdmin);
    if ("disabled" in element) element.disabled = !isAdmin;
  });
  if (els.openArkKeyConfig) {
    els.openArkKeyConfig.hidden = false;
    els.openArkKeyConfig.disabled = false;
  }
  if (!isAdmin && adminOnlyPages.has(document.querySelector(".page.active")?.id)) {
    openTab("productionPage");
  }
  document.querySelector("#scenePage .manager-layout")?.classList.toggle("manager-layout-single", !isAdmin);
  renderSceneAccessOptions();
}

function renderSceneAccessOptions() {
  if (!els.sceneOwnerUserId) return;
  const isAdmin = isAdminAccount();
  if (els.sceneUploadAccessHint) els.sceneUploadAccessHint.hidden = isAdmin;
  if (els.sceneAccessScope) {
    els.sceneAccessScope.required = isAdmin;
    if (!isAdmin) els.sceneAccessScope.value = "exclusive";
  }
  if (!isAdmin) {
    if (els.sceneOwnerField) els.sceneOwnerField.hidden = true;
    els.sceneOwnerUserId.required = false;
    return;
  }
  const managers = (state.adminAccounts || []).filter(
    (account) => account.role !== "admin" && account.status === "active"
  );
  const selected = els.sceneOwnerUserId.value;
  els.sceneOwnerUserId.innerHTML = `<option value="">请选择店长</option>${managers
    .map((account) => `<option value="${escapeHtml(account.id)}">${escapeHtml(sceneOwnerName(account.username))}</option>`)
    .join("")}`;
  if (managers.some((account) => String(account.id) === String(selected))) {
    els.sceneOwnerUserId.value = selected;
  }
  const exclusive = els.sceneAccessScope?.value === "exclusive";
  if (els.sceneOwnerField) els.sceneOwnerField.hidden = !exclusive;
  els.sceneOwnerUserId.required = exclusive;
}

async function submitAuthForm(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = form.querySelector('button[type="submit"]');
  const formData = new FormData(form);
  const body = {
    username: String(formData.get("username") || "").trim(),
    password: String(formData.get("password") || ""),
  };
  if (submitButton) submitButton.disabled = true;
  setAuthStatus("正在登录...");
  try {
    const payload = await requestJson("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    updateAccount(payload);
    await refreshStateAfterAuth();
    setAuthStatus("登录成功，账号状态已刷新。");
  } catch (error) {
    setAuthStatus(`登录失败：${authErrorMessage(error)}`);
  } finally {
    if (submitButton) submitButton.disabled = false;
  }
}

async function refreshStateAfterAuth() {
  const payload = await requestJson("/api/state");
  updateAccount(payload);
  updateBilling(payload);
  if (payload.preferences?.product_root && els.productRoot) {
    els.productRoot.value = payload.preferences.product_root;
    state.productRoot = payload.preferences.product_root;
  } else if (!payload.config?.product_root && els.productRoot) {
    els.productRoot.value = "";
    state.productRoot = "";
  }
  if (payload.preferences?.output_root && els.imagegenOutputRoot) {
    els.imagegenOutputRoot.value = payload.preferences.output_root;
    els.imagegenOutputRoot.placeholder = payload.preferences.output_root;
  }
  if (!payload.preferences?.output_root && payload.config?.output_root && els.imagegenOutputRoot) {
    els.imagegenOutputRoot.value = payload.config.output_root;
    els.imagegenOutputRoot.placeholder = payload.config.output_root;
  }
  applyImageProviderConfig(payload.image_provider_config);
  state.arkReadiness = payload.ark_readiness || null;
  renderArkKeyStatus(payload.ark_readiness, payload.config);
  if (state.imageProviderConfig) renderImageProviderStatus();
  updateWorkflowReadiness(payload.workflow_readiness);
  if (payload.libraries) updateLibraries(payload.libraries);
  if (payload.review) updateReview(payload.review);
  updateReviewAssetSummary(payload.review_asset_summary);
  updateImagegenTasks(payload.imagegen_tasks || state.imagegenTasks);
  if (isAdminAccount()) {
    loadAdminAccounts().catch(() => {});
  }
  if (state.account && (isAdminAccount() || els.productRoot?.value.trim())) {
    await scanProducts();
  }
}

async function refreshAccountSession() {
  setAuthStatus("正在刷新账号状态...");
  try {
    await refreshStateAfterAuth();
    const label = state.account?.username || state.account?.email || state.account?.name || "当前账号";
    setAuthStatus(`当前账号：${label} · ${isAdminAccount() ? "管理员" : "普通用户"}`);
  } catch (error) {
    setAuthStatus(`刷新失败：${authErrorMessage(error)}`);
  } finally {
  }
}

function planListText(value) {
  if (Array.isArray(value)) return value.length ? value.join("、") : "-";
  const text = String(value || "").trim();
  return text || "-";
}

function openInfoDialog() {
  if (!els.infoManagementDialog) return;
  els.infoManagementDialog.classList.remove("hidden");
  ensureInfoDailyDefaultRange();
  switchInfoTab("daily");
  renderInfoDialog();
  refreshInfoDialogData();
}

function closeInfoDialog() {
  els.infoManagementDialog?.classList.add("hidden");
}

function switchInfoTab(tabId, options = {}) {
  const nextTab = isAdminAccount() || ["daily", "tasks"].includes(tabId) ? tabId : "daily";
  if (nextTab === "tasks" && !options.keepAccountFilter) state.billingLedgerUserId = null;
  document.querySelectorAll("[data-info-tab]").forEach((button) => {
    const active = button.dataset.infoTab === nextTab;
    button.classList.toggle("active", active);
  });
  document.querySelectorAll("[data-info-panel]").forEach((panel) => {
    panel.classList.toggle("active", panel.dataset.infoPanel === nextTab);
  });
}

function refreshInfoDialogData() {
  refreshImagegenTasks().catch(() => renderInfoDialog());
  refreshOperatorDailySummary().catch((error) => {
    if (els.infoDailyStatus) els.infoDailyStatus.textContent = `统计读取失败：${error.message || error}`;
  });
  if (isAdminAccount()) {
    loadAdminAccounts().catch(() => {});
  }
}

function renderInfoDialog() {
  renderInfoSummary();
  renderOperatorDailySummary();
  renderInfoTaskTable();
  renderAdminAccounts();
}

function visibleTaskRecords() {
  const search = String(els.infoTaskSearch?.value || "").trim().toLowerCase();
  const dateText = String(els.infoTaskDate?.value || "").trim();
  const selectedUserId = String(state.billingLedgerUserId || "").trim();
  return (state.imagegenTasks || []).filter((record) => {
    if (selectedUserId && taskRecordUserId(record) !== selectedUserId) return false;
    const haystack = [
      taskRecordId(record),
      taskRecordModelText(record),
      taskRecordStyleText(record),
      taskRecordSceneText(record),
    ]
      .join(" ")
      .toLowerCase();
    const recordDate = taskRecordDate(record);
    if (dateText && !recordDate.startsWith(dateText)) return false;
    return !search || haystack.includes(search);
  });
}

function renderInfoSummary() {
  const records = state.imagegenTasks || [];
  const now = new Date();
  const today = now.toISOString().slice(0, 10);
  const month = today.slice(0, 7);
  const year = today.slice(0, 4);
  const generatedByPrefix = (prefix) =>
    records.reduce((total, record) => (taskRecordDate(record).startsWith(prefix) ? total + taskRecordSuccessOutputCount(record) : total), 0);
  if (els.infoSummaryToday) els.infoSummaryToday.innerHTML = infoSummaryHtml(generatedByPrefix(today), "today");
  if (els.infoSummaryMonth) els.infoSummaryMonth.innerHTML = infoSummaryHtml(generatedByPrefix(month), "month");
  if (els.infoSummaryYear) els.infoSummaryYear.innerHTML = infoSummaryHtml(generatedByPrefix(year), "year");
}

function infoSummaryHtml(generatedCount, periodKey) {
  const summary = state.reviewAssetSummary?.[periodKey] || {};
  const downloadCount = firstNonNegativeNumber(summary.download);
  const deletedCount = firstNonNegativeNumber(summary.deleted_total, summary.deleted_without_download);
  const waste = Math.max(Number(generatedCount || 0) - downloadCount, 0);
  const hasIncompleteTracking = (state.operatorDailySummary || []).some(
    (row) => row.tracking_complete === false && summaryPeriodMatches(row.date, periodKey)
  );
  const wasteLabel = hasIncompleteTracking ? `未确认 ${waste} 张` : `浪费 ${waste} 张`;
  return `
    <span>落图 ${escapeHtml(generatedCount)} 张</span>
    <span>下载 ${escapeHtml(downloadCount)} 张</span>
    <span>删除 ${escapeHtml(deletedCount)} 张</span>
    <span>${escapeHtml(wasteLabel)}</span>
  `;
}

function summaryPeriodMatches(dateText, periodKey) {
  const text = String(dateText || "");
  const today = localDateValue(new Date());
  if (periodKey === "today") return text === today;
  if (periodKey === "month") return text.startsWith(today.slice(0, 7));
  if (periodKey === "year") return text.startsWith(today.slice(0, 4));
  return false;
}

function updateReviewAssetSummary(summary) {
  state.reviewAssetSummary = summary || null;
  renderInfoSummary();
}

async function refreshReviewAssetSummary() {
  const payload = await requestJson("/api/review-asset-summary");
  updateReviewAssetSummary(payload.summary || null);
}

function ensureInfoDailyDefaultRange() {
  if (!els.infoDailyStartDate || !els.infoDailyEndDate) return;
  if (els.infoDailyStartDate.value && els.infoDailyEndDate.value) return;
  setInfoDailyRange("month");
}

function setInfoDailyRange(range) {
  const now = new Date();
  const end = new Date(now);
  const start = new Date(now);
  if (range === "today") {
    // keep today
  } else if (range === "yesterday") {
    start.setDate(start.getDate() - 1);
    end.setDate(end.getDate() - 1);
  } else if (range === "month") {
    start.setDate(1);
  } else if (range === "custom") {
    els.infoCustomRange?.classList.remove("hidden");
    return;
  }
  els.infoCustomRange?.classList.add("hidden");
  if (els.infoDailyStartDate) els.infoDailyStartDate.value = localDateValue(start);
  if (els.infoDailyEndDate) els.infoDailyEndDate.value = localDateValue(end);
  document.querySelectorAll("[data-info-range]").forEach((button) => button.classList.toggle("active", button.dataset.infoRange === range));
  if (els.costRangeLabel) els.costRangeLabel.textContent = range === "today" ? "今日" : range === "yesterday" ? "昨日" : "本月";
}

function localDateValue(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

async function refreshOperatorDailySummary() {
  ensureInfoDailyDefaultRange();
  const query = new URLSearchParams();
  if (els.infoDailyStartDate?.value) query.set("startDate", els.infoDailyStartDate.value);
  if (els.infoDailyEndDate?.value) query.set("endDate", els.infoDailyEndDate.value);
  query.set("provider", els.costProviderSelect?.value || "all");
  const payload = await requestJson(`/api/consumption/cost-dashboard?${query.toString()}`);
  state.costDashboard = payload;
  state.operatorDailySummary = payload.people || [];
  renderOperatorDailySummary();
}

function renderInfoDailyUserOptions() {
  if (!els.infoDailyUserFilter) return;
  const current = els.infoDailyUserFilter.value;
  const users = new Map();
  (state.operatorDailySummary || []).forEach((row) => {
    const id = String(row.user_id ?? "");
    if (!id) return;
    users.set(id, row.username || `#${id}`);
  });
  els.infoDailyUserFilter.innerHTML = `<option value="">全部操作员</option>${Array.from(users.entries())
    .sort((a, b) => String(a[1]).localeCompare(String(b[1]), "zh-Hans-CN"))
    .map(([id, name]) => `<option value="${escapeHtml(id)}">${escapeHtml(name)}</option>`)
    .join("")}`;
  if (current && users.has(current)) els.infoDailyUserFilter.value = current;
}

function visibleOperatorDailyRows() {
  const userId = String(els.infoDailyUserFilter?.value || "");
  return (state.operatorDailySummary || []).filter((row) => !userId || String(row.user_id ?? "") === userId);
}

function renderOperatorDailySummary() {
  const dashboard = state.costDashboard || {};
  const totals = dashboard.totals || {};
  const people = dashboard.people || [];
  if (els.costConfirmedAmount) els.costConfirmedAmount.textContent = costMoney(totals.confirmed_cents);
  if (els.costConfirmedImages) {
    const discText = totals.discounted_confirmed_cents != null && totals.discounted_confirmed_cents !== totals.confirmed_cents
      ? ` · 预计折后 ${costMoney(totals.discounted_confirmed_cents)}`
      : "";
    els.costConfirmedImages.textContent = `${Number(totals.confirmed_images || 0).toLocaleString()} 张生成成功${discText}`;
  }
  if (els.costRiskAmount) els.costRiskAmount.textContent = costMoney(totals.risk_cents);
  if (els.costRiskImages) els.costRiskImages.textContent = `${Number(totals.risk_images || 0).toLocaleString()} 张结果不确定`;
  if (els.costMaximumAmount) {
    const maxDisc = totals.discounted_maximum_cents != null && totals.discounted_maximum_cents !== totals.maximum_cents
      ? `（折后 ${costMoney(totals.discounted_maximum_cents)}）`
      : "";
    els.costMaximumAmount.textContent = `${costMoney(totals.maximum_cents)}${maxDisc}`;
  }
  if (els.costHistoricalAmount) els.costHistoricalAmount.textContent = costMoney(totals.historical_cents);
  if (els.costHistoricalImages) els.costHistoricalImages.textContent = `${Number(totals.historical_images || 0).toLocaleString()} 张旧记录`;
  if (els.infoDailyStatus) els.infoDailyStatus.textContent = people.length ? `共 ${people.length} 人` : "当前日期范围暂无费用记录。";
  renderCostTrend(dashboard.daily || []);
  renderCostRiskTasks(dashboard.risk_tasks || []);
  renderCostPeople(people);
  renderCostCalls(dashboard.calls || []);
}

function costMoney(cents) {
  if (cents === null) return "待确认";
  return `¥${(Number(cents || 0) / 100).toFixed(2)}`;
}

function renderCostTrend(rows) {
  if (!els.costTrendChart) return;
  if (!rows.length) {
    els.costTrendChart.innerHTML = `<div class="cost-empty">当前日期范围暂无费用趋势</div>`;
    return;
  }
  const maximum = Math.max(...rows.map((row) => Number(row.confirmed_cents || 0) + Number(row.risk_cents || 0) + Number(row.historical_cents || 0)), 1);
  els.costTrendChart.innerHTML = rows.map((row) => {
    const confirmed = Math.max((Number(row.confirmed_cents || 0) / maximum) * 100, row.confirmed_cents ? 3 : 0);
    const risk = Math.max((Number(row.risk_cents || 0) / maximum) * 100, row.risk_cents ? 3 : 0);
    const historical = Math.max((Number(row.historical_cents || 0) / maximum) * 100, row.historical_cents ? 3 : 0);
    const total = Number(row.confirmed_cents || 0) + Number(row.risk_cents || 0) + Number(row.historical_cents || 0);
    return `<div class="trend-day" title="${escapeHtml(`${row.date} 最大可能 ${costMoney(total)}`)}"><div class="trend-bars"><i class="confirmed" style="height:${confirmed}%"></i><i class="risk" style="height:${risk}%"></i><i class="historical" style="height:${historical}%"></i></div><span>${escapeHtml(String(row.date || "").slice(5))}</span></div>`;
  }).join("");
}

function renderCostRiskTasks(rows) {
  if (els.costRiskTaskCount) els.costRiskTaskCount.textContent = `${rows.length} 笔`;
  if (!els.costRiskTasks) return;
  els.costRiskTasks.innerHTML = rows.length ? rows.slice(0, 4).map((row) => `
    <button class="risk-task-row" type="button" data-cost-task="${escapeHtml(row.task_id || "")}">
      <span><strong>${escapeHtml(row.username || "未归属")}</strong><small>任务 ${escapeHtml(displayTaskId(row.task_id))} · ${escapeHtml(formatTaskTime(row.created_at))}</small></span>
      <span><strong>${costMoney(row.risk_cents)}</strong><small>待确认风险</small></span>
    </button>`).join("") : `<div class="cost-empty success">本期没有待确认风险任务</div>`;
}

function renderCostPeople(rows) {
  if (!els.infoDailyTable) return;
  els.infoDailyTable.innerHTML = rows.length ? `
    <div class="cost-table-row cost-table-head"><span>人员</span><span>最大可能 / 预警线</span><span>进度</span><span>已确认</span><span>风险</span><span>图片数</span><span>状态</span><span>操作</span></div>
    ${rows.map((row) => {
      const percent = Math.min(Number(row.warning_percent || 0), 100);
      const status = row.warning_triggered ? "已触发预警" : Number(row.warning_percent || 0) >= 80 ? "接近预警" : "正常";
      return `<div class="cost-table-row">
        <span class="person-cell"><b>${escapeHtml(String(row.username || "?").slice(0, 1))}</b><strong>${escapeHtml(row.username || "未归属")}</strong></span>
        <span>${costMoney(row.maximum_cents)} / ${costMoney(row.daily_warning_cents)}</span>
        <span class="warning-progress"><i><b style="width:${percent}%"></b></i><em>${Number(row.warning_percent || 0).toFixed(0)}%</em></span>
        <span>${costMoney(row.confirmed_cents)}${row.discounted_confirmed_cents != null && row.discounted_confirmed_cents !== row.confirmed_cents ? `<small>（折后 ${costMoney(row.discounted_confirmed_cents)}）</small>` : ""}</span><span class="risk-value">${costMoney(row.risk_cents)}</span>
        <span>${Number(row.confirmed_images || 0) + Number(row.historical_images || 0)} 张</span>
        <span><mark class="cost-status ${row.warning_triggered ? "alert" : Number(row.warning_percent || 0) >= 80 ? "near" : "normal"}">${status}</mark></span>
        <span>${isAdminAccount() ? `<button class="text-button" type="button" data-warning-user="${row.user_id}" data-warning-cents="${row.daily_warning_cents}">设置预警</button>` : "查看自己"}</span>
      </div>`;
    }).join("")}` : "";
}

function renderCostCalls(rows) {
  if (!els.costCallTable) return;
  const visible = state.costRiskOnly ? rows.filter((row) => Number(row.risk_images || 0) > 0) : rows;
  els.costCallTable.innerHTML = visible.length ? `
    <div class="cost-call-row cost-table-head"><span>发生时间</span><span>人员 / 产品</span><span>任务 / 请求</span><span>服务商 / 模型</span><span>张数 × 历史单价</span><span>确认费用</span><span>风险费用</span><span>状态</span></div>
    ${visible.slice(0, 50).map((row) => `<div class="cost-call-row ${row.status === "uncertain" ? "uncertain" : ""}">
      <span>${escapeHtml(formatTaskTime(row.created_at))}</span><span><strong>${escapeHtml(row.username || "-")}</strong><small>${escapeHtml(row.product_name || "-")}</small></span>
      <span><strong>${escapeHtml(displayTaskId(row.task_id))}</strong><small>${escapeHtml(row.request_id || "未记录")}</small></span>
      <span><strong>${escapeHtml(row.provider_label || row.endpoint_id || "未记录")}</strong><small>${escapeHtml(row.model || "-")}</small></span>
      <span>${Number(row.confirmed_images || row.risk_images || row.historical_images || 0)} 张 × ${costMoney(row.unit_price_cents)}${Number(row.input_images || 0) > 0 && /5-5|5\.5/i.test(String(row.model || "")) ? `<small>（${row.input_images}入+1出）</small>` : ""}</span>
      <span>${costMoney(row.confirmed_cents)}${row.discount_label && row.discounted_confirmed_cents != null ? `<small>（${escapeHtml(row.discount_label)} ${costMoney(row.discounted_confirmed_cents)}）</small>` : ""}</span><span class="risk-value">${costMoney(row.risk_cents)}</span>
      <span><mark class="cost-status ${row.status === "uncertain" ? "near" : row.status === "historical" ? "historical" : row.status === "confirmed" ? "normal" : "muted"}">${escapeHtml(row.status_label || "-")}</mark></span>
    </div>`).join("")}` : `<div class="cost-empty">没有符合条件的调用记录</div>`;
}

function renderInfoTaskTable() {
  const records = visibleTaskRecords();
  if (els.infoTaskStatus) {
    const accountLabel = state.billingLedgerUserId ? `（${adminAccountLabel(state.billingLedgerUserId)}）` : "";
    els.infoTaskStatus.textContent = records.length ? `${accountLabel}共 ${records.length} 条任务流水` : `${accountLabel}暂无任务流水。`;
  }
  if (!els.infoTaskTable) return;
  els.infoTaskTable.innerHTML = records.length
    ? `
      <div class="table-row table-head"><span>账号</span><span>时间</span><span>任务编号</span><span>产品款式</span><span>模特</span><span>场景</span><span>API 提交</span><span>成功落图</span><span>未落图</span><span>已取消</span><span>文件删除</span><span>重复生成</span></div>
      ${records
        .map(
          (record) => `
            <div class="table-row">
              <span>${escapeHtml(taskRecordAccountText(record))}</span>
              <span>${escapeHtml(formatTaskTime(taskRecordDate(record)))}</span>
              <span>${escapeHtml(taskRecordId(record))}</span>
              <span>${escapeHtml(taskRecordStyleText(record))}</span>
              <span>${escapeHtml(taskRecordModelText(record))}</span>
              <span>${escapeHtml(taskRecordSceneText(record))}</span>
              <span>${escapeHtml(`${taskRecordSubmittedCount(record)} 张`)}</span>
              <span>${escapeHtml(`${taskRecordSuccessOutputCount(record)} 张`)}</span>
              <span>${escapeHtml(`${taskRecordMissingOutputCount(record)} 张`)}</span>
              <span>${escapeHtml(`${taskRecordCancelledCount(record)} 张`)}</span>
              <span>${escapeHtml(`${taskRecordFileDeletedCount(record)} 张`)}</span>
              <span>${escapeHtml(`${taskRecordDuplicateGenerationCount(record)} 张`)}</span>
            </div>
          `
        )
        .join("")}
    `
    : "";
}

function taskRecordId(record = {}) {
  return String(record.display_task_id || record.plan_id || record.task_id || record.id || taskPackageRef(record) || "-");
}

function displayTaskId(taskOrId) {
  if (taskOrId && typeof taskOrId === "object") return taskRecordId(taskOrId);
  const internalId = String(taskOrId || "");
  const record = (state.imagegenTasks || []).find(
    (item) => String(item.task_id || item.id || "") === internalId || String(item.package_ref || "") === internalId
  );
  return record ? taskRecordId(record) : shortTaskId(internalId || "-");
}

function taskRecordDate(record = {}) {
  return String(record.created_at || record.started_at || record.completed_at || record.updated_at || record.created || "");
}

function taskRecordUserId(record = {}) {
  const value = record.account_user_id || record.billing_user_id || record.user_id || "";
  return value === "" || value === null || value === undefined ? "" : String(value);
}

function taskRecordAccountText(record = {}) {
  if (record.account_username) return String(record.account_username);
  if (record.username) return String(record.username);
  if (record.account_label) return String(record.account_label).replace(/\s*\(#\d+\)\s*$/, "");
  return "未归属";
}

function taskRecordImageCount(record = {}) {
  const status = record.status || {};
  const candidates = [
    record.image_count,
    record.estimated_image_count,
    record.record_count,
    status.imported,
    status.output_exists,
    status.total,
  ];
  const value = candidates.map(Number).find((item) => Number.isFinite(item) && item > 0);
  return value || 0;
}

function taskRecordSubmittedCount(record = {}) {
  const status = record.status || {};
  return firstPositiveNumber(record.submitted_count, status.total, record.estimated_image_count, record.image_count, taskRecordImageCount(record));
}

function taskRecordSuccessOutputCount(record = {}) {
  const status = record.status || {};
  return Math.min(taskRecordSubmittedCount(record), firstPositiveNumber(record.success_output_count, status.output_exists, status.imported));
}

function taskRecordMissingOutputCount(record = {}) {
  const status = record.status || {};
  return Math.max(0, firstNonNegativeNumber(record.missing_output_count, status.missing_outputs, taskRecordSubmittedCount(record) - taskRecordSuccessOutputCount(record)));
}

function taskRecordCancelledCount(record = {}) {
  const status = record.status || {};
  if (record.cancelled_count !== undefined) return firstNonNegativeNumber(record.cancelled_count);
  if (status.cancelled || status.cancel_requested || String(status.diagnostic_type || "").toLowerCase().includes("cancel")) {
    return taskRecordMissingOutputCount(record);
  }
  return 0;
}

function taskRecordFileDeletedCount(record = {}) {
  return firstNonNegativeNumber(record.file_deleted_count, taskRecordMissingOutputCount(record));
}

function taskRecordDuplicateGenerationCount(record = {}) {
  return firstNonNegativeNumber(record.duplicate_generation_count, record.duplicate_count);
}

function firstPositiveNumber(...values) {
  const value = values.map(Number).find((item) => Number.isFinite(item) && item > 0);
  return value || 0;
}

function firstNonNegativeNumber(...values) {
  const value = values.map(Number).find((item) => Number.isFinite(item) && item >= 0);
  return value || 0;
}

function taskRecordModelText(record = {}) {
  return planListText(record.model_names || record.models || record.model || record.model_name);
}

function taskRecordStyleText(record = {}) {
  return planListText(record.product_names || record.products || record.selected_products || record.product_name || record.style_name);
}

function taskRecordSceneText(record = {}) {
  return planListText(record.scene_names || record.scenes || record.scene || record.scene_name);
}

function taskRecordStatusText(record = {}) {
  const status = String(record.status?.diagnostic_type || record.status?.state || record.state || record.status_text || record.status || "").trim();
  if (!status || status === "[object Object]") return "-";
  return status;
}

async function loadAdminAccounts() {
  if (!isAdminAccount()) return;
  if (els.adminAccountsStatus) els.adminAccountsStatus.textContent = "正在读取账号...";
  try {
    const payload = await requestJson("/api/admin/accounts");
    state.adminAccounts = payload.accounts || payload.items || [];
    renderSceneAccessOptions();
    renderAdminAccounts();
  } catch (error) {
    state.adminAccounts = [];
    renderAdminAccounts(error);
  }
}

function renderAdminAccounts(error) {
  const accounts = state.adminAccounts || [];
  if (!accounts.length) {
    if (els.adminAccountsStatus) els.adminAccountsStatus.textContent = error ? "暂时无法读取账号计费信息。" : "暂无账号计费信息。";
    if (els.adminAccountsTable) els.adminAccountsTable.innerHTML = "";
    return;
  }
  if (els.adminAccountsStatus) els.adminAccountsStatus.textContent = `共 ${accounts.length} 个账号`;
  if (!els.adminAccountsTable) return;
  els.adminAccountsTable.innerHTML = `
    <div class="table-row table-head"><span>账号</span><span>今日</span><span>本月</span><span>本年</span><span>密钥</span><span>操作</span></div>
    ${accounts
      .map((account) => {
        const accountId = account.id ?? "";
        const successStats = accountSuccessStats(accountId);
        const keyBinding = account.ark_key_binding || {};
        const keyState = keyBinding.bound ? "已绑定" : "未绑定";
        return `
          <div class="table-row">
            <span>${escapeHtml(accountDisplayName(account))}</span>
            <span>${escapeHtml(`${successStats.today} 张`)}</span>
            <span>${escapeHtml(`${successStats.month} 张`)}</span>
            <span>${escapeHtml(`${successStats.year} 张`)}</span>
            <span class="${keyBinding.bound ? "ok-text" : "muted-text"}">${escapeHtml(keyState)}</span>
            <span class="account-row-actions">
              <button
                type="button"
                data-account-ledger="${escapeHtml(accountId)}"
                ${!accountId ? "disabled" : ""}
              >流水</button>
              <button
                type="button"
                data-account-key="${escapeHtml(accountId)}"
                ${!accountId ? "disabled" : ""}
              >密钥设置</button>
            </span>
          </div>
        `;
      })
      .join("")}
  `;
}

function accountSuccessStats(accountId) {
  const userId = String(accountId || "");
  const now = new Date();
  const today = now.toISOString().slice(0, 10);
  const month = today.slice(0, 7);
  const year = today.slice(0, 4);
  const countByPrefix = (prefix) =>
    (state.imagegenTasks || []).reduce((total, record) => {
      if (userId && taskRecordUserId(record) !== userId) return total;
      if (!taskRecordDate(record).startsWith(prefix)) return total;
      return total + taskRecordSuccessOutputCount(record);
    }, 0);
  return {
    today: countByPrefix(today),
    month: countByPrefix(month),
    year: countByPrefix(year),
  };
}

function openAccountArkKeyDialog(accountId) {
  const account = (state.adminAccounts || []).find((item) => String(item.id ?? item.user_id ?? "") === String(accountId));
  if (!account || !els.accountArkKeyDialog) return;
  if (els.accountImageKeyProviderSelect) els.accountImageKeyProviderSelect.value = "ark";
  const binding = account.ark_key_binding || {};
  els.accountArkKeyDialog.dataset.accountId = String(accountId);
  if (els.accountArkKeyDialogTitle) els.accountArkKeyDialogTitle.textContent = `${accountDisplayName(account)} · 密钥设置`;
  if (els.accountArkKeyDialogMeta) {
    els.accountArkKeyDialogMeta.textContent = binding.bound
      ? `当前已绑定：${binding.masked_api_key || "已隐藏"}`
      : "这个账号还没有绑定自己的 AI 生图密钥。";
  }
  if (els.accountArkKeyInput) els.accountArkKeyInput.value = "";
  if (els.accountArkSplitItemInput) els.accountArkSplitItemInput.value = binding.split_item_id || "";
  if (els.accountArkNoteInput) els.accountArkNoteInput.value = binding.note || "";
  if (els.accountArkKeyStatus) {
    els.accountArkKeyStatus.textContent = binding.bound ? "如需更换密钥，请粘贴新密钥后保存。" : "请粘贴这个账号的出图密钥。";
    els.accountArkKeyStatus.classList.remove("error", "success", "busy");
  }
  els.accountArkKeyDialog.classList.remove("hidden");
  renderAdminImageKeyBinding();
  els.accountArkKeyInput?.focus();
}

function closeAccountArkKeyDialog() {
  if (els.accountArkKeyInput) els.accountArkKeyInput.value = "";
  els.accountArkKeyDialog?.classList.add("hidden");
}

async function saveAccountArkKey() {
  const userId = Number(els.accountArkKeyDialog?.dataset.accountId || 0);
  const apiKey = els.accountArkKeyInput?.value.trim() || "";
  if (!userId) return;
  const provider = els.accountImageKeyProviderSelect?.value || "ark";
  const saved = (state.adminAccounts || []).find(item => String(item.id ?? item.user_id) === String(userId))?.image_provider_config?.providers?.[provider];
  if (!apiKey && !saved?.bound) {
    if (els.accountArkKeyStatus) {
      els.accountArkKeyStatus.textContent = "请先填写这个账号的出图密钥。";
      els.accountArkKeyStatus.classList.add("error");
    }
    return;
  }
  if (els.saveAccountArkKeyButton) els.saveAccountArkKeyButton.disabled = true;
  if (els.accountArkKeyStatus) {
    els.accountArkKeyStatus.textContent = "正在保存密钥...";
    els.accountArkKeyStatus.classList.remove("error", "success");
    els.accountArkKeyStatus.classList.add("busy");
  }
  try {
    const payload = await requestJson("/api/admin/account-image-provider-key", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        userId,
        provider,
        baseUrl: provider === "openai" ? els.accountImageBaseUrlInput.value.trim() : undefined,
        apiKey,
        splitItemId: els.accountArkSplitItemInput?.value.trim() || "",
        note: els.accountArkNoteInput?.value.trim() || "",
      }),
    });
    const account = (state.adminAccounts || []).find((item) => String(item.id ?? item.user_id ?? "") === String(userId));
    if (account) {
      account.image_provider_config = payload.image_provider_config;
      if ((els.accountImageKeyProviderSelect?.value || "ark") === "ark") account.ark_key_binding = payload.binding || account.ark_key_binding;
    }
    if (els.accountArkKeyInput) els.accountArkKeyInput.value = "";
    if (els.accountArkKeyStatus) {
      renderAdminImageKeyBinding();
      els.accountArkKeyStatus.textContent = imageKeySavedMessage(provider);
      els.accountArkKeyStatus.classList.add("success");
    }
    await loadAdminAccounts();
  } catch (error) {
    if (els.accountArkKeyStatus) {
      els.accountArkKeyStatus.textContent = error.message || "密钥保存失败。";
      els.accountArkKeyStatus.classList.add("error");
    }
  } finally {
    if (els.saveAccountArkKeyButton) els.saveAccountArkKeyButton.disabled = false;
    els.accountArkKeyStatus?.classList.remove("busy");
  }
}

async function submitInfoAccountForm(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = form.querySelector('button[type="submit"]');
  const formData = new FormData(form);
  const username = String(formData.get("username") || "").trim();
  const password = String(formData.get("password") || "");
  if (submitButton) submitButton.disabled = true;
  if (els.adminBillingActionStatus) els.adminBillingActionStatus.textContent = "正在创建子账号...";
  if (els.infoAccountStatus) els.infoAccountStatus.textContent = "正在创建子账号...";
  try {
    const payload = await requestJson("/api/admin/subaccount", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (els.adminBillingActionStatus) els.adminBillingActionStatus.textContent = `子账号已创建：${accountDisplayName(payload.user)}`;
    if (els.infoAccountStatus) els.infoAccountStatus.textContent = `子账号已创建：${accountDisplayName(payload.user)}`;
    form.reset();
    loadAdminAccounts().catch(() => {});
  } catch (error) {
    if (els.adminBillingActionStatus) els.adminBillingActionStatus.textContent = `创建子账号失败：${error.message}`;
    if (els.infoAccountStatus) els.infoAccountStatus.textContent = `创建子账号失败：${error.message}`;
  } finally {
    if (submitButton) submitButton.disabled = false;
  }
}

function renderArkKeyStatus(readiness, config = {}) {
  state.arkReadiness = readiness || null;
  const ready = Boolean(readiness?.ready);
  const statusText = readiness?.status === "verified" ? "AI 生图可用" : ready ? "密钥已保存" : "需配置出图密钥";
  els.configSummary.textContent = statusText;
  els.configSummary.title = ready
    ? `${readiness?.message || "出图密钥已保存"}。模特库：${config.model_library_path || ""}　场景库：${config.scene_library_path || ""}`
    : `请点击“配置密钥”，填写AI 生图密钥。模特库：${config.model_library_path || ""}　场景库：${config.scene_library_path || ""}`;
  if (state.imageProviderConfig) renderImageProviderStatus();
  if (els.arkKeyConfigStatus && !state.imageProviderConfig) {
    els.arkKeyConfigStatus.textContent = readiness?.message || "等待配置";
    els.arkKeyConfigStatus.classList.toggle("success", ready && readiness?.status !== "network_error" && readiness?.status !== "invalid_key");
    els.arkKeyConfigStatus.classList.toggle("error", Boolean(readiness) && !ready);
  }
}

function isOpenAIProvider(provider) {
  return provider === "openai" || provider === "openai_official";
}

function imageProviderLabel(provider) {
  return provider === "openai_official" ? "OpenAI 官方" : isOpenAIProvider(provider) ? "OpenAI" : "豆包";
}

function selectedModelSelection() {
  const raw = els.arkModelInput?.value || "account";
  if (raw === "openai:gpt-image-2") {
    return { provider: "openai", arkModel: "account", label: "OpenAI-gpt-image-2" };
  }
  if (raw === "doubao-seedream-5-5-261028") {
    return { provider: "ark", arkModel: "doubao-seedream-5-5-261028", label: "豆包-seedream5.5" };
  }
  return { provider: "ark", arkModel: "account", label: "豆包-seedream5.0" };
}

function selectedImageProvider() {
  return selectedModelSelection().provider;
}

function applyImageProviderConfig(config) {
  if (!config) return;
  state.imageProviderConfig = config;
  const provider = isOpenAIProvider(config.selected_provider) ? "openai" : "ark";
  if (els.imageProviderSelect) els.imageProviderSelect.value = provider;
  if (els.arkModelInput) {
    els.arkModelInput.value = provider === "openai" ? "openai:gpt-image-2" : (config.selected_model || "account");
  }
  renderImageProviderStatus();
}

function renderImageProviderStatus() {
  const sel = selectedModelSelection();
  if (els.imageProviderSelect) els.imageProviderSelect.value = sel.provider;
  const binding = state.imageProviderConfig?.providers?.[sel.provider] || {};
  state.arkReadiness = { ready: Boolean(binding.bound), status: binding.bound ? "saved" : "missing", message: binding.bound ? "密钥已保存" : "请配置所选服务商的密钥" };
  if (els.arkModelField) {
    els.arkModelField.hidden = false;
    els.arkModelField.style.display = "";
  }
  els.configSummary.textContent = `${sel.label} · ${binding.bound ? "密钥已保存" : "需配置密钥"}`;
  els.configSummary.title = binding.bound ? "可使用当前账号已保存的密钥" : "请先配置所选服务商的密钥";
}

function imageKeySavedMessage(provider, usageHint = false) {
  const label = imageProviderLabel(provider);
  const saved = isOpenAIProvider(provider) ? `${label} 密钥和接口地址已保存。` : `${label} 密钥已保存。`;
  return usageHint && selectedImageProvider() !== provider
    ? `${saved}使用 ${label} 出图，请在出图区选择 ${label}。`
    : saved;
}

function renderImageKeyBinding() {
  const binding = state.imageProviderConfig?.providers?.[els.imageKeyProviderSelect.value] || {};
  els.arkKeyInput.value = "";
  if (els.imageBaseUrlField) els.imageBaseUrlField.hidden = els.imageKeyProviderSelect.value !== "openai";
  if (els.imageBaseUrlInput) els.imageBaseUrlInput.value = binding.base_url || "https://api.openai.com/v1";
  els.arkKeyInput.placeholder = binding.bound ? "留空保留已保存的密钥" : "粘贴你的出图密钥";
  els.arkKeyConfigStatus.textContent = binding.bound ? imageKeySavedMessage(els.imageKeyProviderSelect.value, true) : "尚未配置";
  els.arkKeyConfigStatus.classList.remove("error");
  els.arkKeyConfigStatus.classList.toggle("success", Boolean(binding.bound));
}

function renderAdminImageKeyBinding() {
  const id = els.accountArkKeyDialog?.dataset.accountId;
  const account = (state.adminAccounts || []).find(item => String(item.id ?? item.user_id) === String(id));
  const provider = els.accountImageKeyProviderSelect.value;
  const binding = account?.image_provider_config?.providers?.[provider] || (provider === "ark" ? account?.ark_key_binding : {}) || {};
  els.accountArkKeyInput.value = "";
  if (els.accountImageBaseUrlField) els.accountImageBaseUrlField.hidden = provider !== "openai";
  if (els.accountImageBaseUrlInput) els.accountImageBaseUrlInput.value = binding.base_url || "https://api.openai.com/v1";
  els.accountArkKeyInput.placeholder = binding.bound ? "留空保留已保存的密钥" : "粘贴这个账号的出图密钥";
  els.accountArkKeyDialogMeta.textContent = binding.bound ? `已保存：${binding.masked_api_key || "已隐藏"}` : "尚未配置";
  els.accountArkKeyStatus.textContent = binding.bound ? imageKeySavedMessage(provider) : "尚未配置";
  els.accountArkKeyStatus.classList.remove("error");
  els.accountArkKeyStatus.classList.toggle("success", Boolean(binding.bound));
  els.accountArkSplitItemInput.closest("label").hidden = provider !== "ark";
  els.accountArkSplitItemInput.value = binding.split_item_id || "";
  els.accountArkNoteInput.value = binding.note || "";
}

async function changeImageProvider() {
  const previousModel = state.imageProviderConfig?.selected_model || "account";
  const previous = isOpenAIProvider(state.imageProviderConfig?.selected_provider) ? "openai" : "ark";
  const sel = selectedModelSelection();
  if (els.imageProviderSelect) els.imageProviderSelect.value = sel.provider;
  els.imageProviderSelect.disabled = true;
  if (els.arkModelInput) els.arkModelInput.disabled = true;
  try {
    const payload = await requestJson("/api/image-provider-selection", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({provider: sel.provider, arkModel: sel.arkModel})});
    applyImageProviderConfig(payload.image_provider_config);
  } catch (error) {
    els.imageProviderSelect.value = previous;
    if (els.arkModelInput) els.arkModelInput.value = previous === "openai" ? "openai:gpt-image-2" : previousModel;
    renderImageProviderStatus();
    showError(error);
  } finally { els.imageProviderSelect.disabled = false; if (els.arkModelInput) els.arkModelInput.disabled = false; }
}

function updateWorkflowReadiness(readiness) {
  state.workflowReadiness = readiness || { ready: false, issues: [] };
  els.workflowSummary.textContent = "主入口为 AI 生图。";
  els.workflowSummary.className = "workflow-summary ready";
}

function selectedArkSize() {
  const ratio = els.arkAspectRatio?.value || "1:1";
  return ARK_ASPECT_SIZES[ratio] || ARK_ASPECT_SIZES["1:1"];
}

function listPreviewUrl(raw) {
  if (!raw) return "";
  // Only our authorized media endpoint; external and inline images stay unchanged.
  if (!String(raw).startsWith("/media?")) return raw;
  return `${raw}${String(raw).includes("preview=1") ? "" : "&preview=1"}`;
}

function updateLibraries(libraries) {
  if (!libraries) return;
  const accountKey = JSON.stringify([state.account?.id, state.account?.username, isAdminAccount()]);
  const accountChanged = state.libraryRenderAccount !== accountKey;
  state.libraryRenderAccount = accountKey;
  if (accountChanged) {
    els.modelPresets?.replaceChildren();
    els.scenePresets?.replaceChildren();
  }
  const modelsChanged = accountChanged || JSON.stringify(state.models) !== JSON.stringify(libraries.models);
  const scenesChanged = accountChanged || JSON.stringify(state.scenes) !== JSON.stringify(libraries.scenes);
  state.models = libraries.models;
  state.scenes = libraries.scenes;
  state.selectedModels = new Set([...state.selectedModels].filter((key) => state.models.some((model) => modelSelectionKey(model) === key)));
  state.selectedScenes = new Set([...state.selectedScenes].filter((name) => state.scenes.some((scene) => scene.name === name)));
  if (modelsChanged) {
    state.modelPickerRendered = false;
    state.modelPresetsRendered = false;
    if (els.models) els.models.replaceChildren();
    if (!els.modelPickerDialog?.classList.contains("hidden")) ensureModelPickerRendered();
  }
  if (scenesChanged) {
    state.scenePickerRendered = false;
    state.scenePresetsRendered = false;
    if (els.scenes) els.scenes.replaceChildren();
    if (!els.scenePickerDialog?.classList.contains("hidden")) ensureScenePickerRendered();
  }
  ensurePresetManagersRendered();
  if (modelsChanged || scenesChanged) renderProductionMetrics();
}

async function scanProducts(options = {}) {
  if (isAdminAccount() && !options.forceRoot) {
    return scanAllProductUploads(options);
  }
  const root = els.productRoot?.value.trim() || "";
  if (!root) {
    if (els.products) {
      els.products.className = "product-list empty";
      els.products.textContent = "请先点击“上传原图文件夹”上传商品图";
    }
    if (els.productCount) els.productCount.textContent = "0";
    renderProductionReadiness("请先点击“上传原图文件夹”上传商品参考图。");
    return;
  }
  const requestManualCheck = Boolean(options.manualCheck);
  state.productRoot = root;
  state.adminAllUploads = false;
  saveProductRootPreference({ silent: true }).catch(() => {});
  els.products.className = "product-list";
  els.products.textContent = requestManualCheck ? "正在刷新三组参考图..." : "正在扫描...";
  els.productCount.textContent = "扫描中";
  renderProductionReadiness(
    requestManualCheck
      ? "正在检查正面、侧面、背面三张素材..."
      : "正在扫描产品目录..."
  );
  const payload = await requestJson(`/api/scan?root=${encodeURIComponent(root)}`);
  state.lastProductScanUsedVisual = false;
  const previousSelection = new Set(state.selectedProducts);
  state.products = payload.products;
  const selectableProducts = state.products.filter((product) => product.complete).map(productSelectionKey);
  const retained = selectableProducts.filter((key) => previousSelection.has(key));
  state.selectedProducts = new Set(retained.length ? retained : selectableProducts);
  renderProducts();
  renderProductionReadiness(
    requestManualCheck
      ? "检查完成：如素材不对，请展开“修改映射”调整正面、侧面、背面。"
      : undefined
  );
}

async function scanAllProductUploads(options = {}) {
  const requestManualCheck = Boolean(options.manualCheck);
  els.products.className = "product-list";
  els.products.textContent = requestManualCheck ? "正在刷新全部账号的参考原图..." : "正在加载全部账号上传的参考原图...";
  els.productCount.textContent = "加载中";
  renderProductionReadiness("管理员正在读取全部账号的参考原图...");
  const payload = await requestJson("/api/product-uploads");
  const previousSelection = new Set(state.selectedProducts);
  state.adminAllUploads = true;
  state.products = payload.products || [];
  state.productRoot = state.products[0]?.product_root || els.productRoot.value.trim() || "";
  const selectableProducts = state.products.filter((product) => product.complete).map(productSelectionKey);
  const retained = selectableProducts.filter((key) => previousSelection.has(key));
  state.selectedProducts = new Set(retained.length ? retained : selectableProducts);
  renderProducts();
  renderProductionReadiness(
    requestManualCheck
      ? "检查完成：管理员当前可查看和管理全部账号上传的参考原图。"
      : undefined
  );
}

function productSelectionKey(product) {
  return String(product?.selection_key || product?.name || "");
}

const PRODUCT_UPLOAD_IMAGE_EXTENSIONS = new Set([".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"]);
const PRODUCT_UPLOAD_IGNORED_FILENAMES = new Set(["thumbs.db", "desktop.ini"]);
const PRODUCT_UPLOAD_BATCH_MAX_BYTES = 20 * 1024 * 1024;
const PRODUCT_UPLOAD_BATCH_MAX_FILES = 30;

function isSupportedProductImagePath(rawPath) {
  const parts = String(rawPath || "")
    .replace(/\\/g, "/")
    .split("/")
    .filter((part) => part && part !== "." && part !== "..");
  if (!parts.length) return false;
  for (const part of parts) {
    if (part.startsWith(".")) return false;
    if (part.toUpperCase() === "__MACOSX") return false;
  }
  const filename = parts[parts.length - 1];
  if (PRODUCT_UPLOAD_IGNORED_FILENAMES.has(filename.toLowerCase())) return false;
  const dotIndex = filename.lastIndexOf(".");
  if (dotIndex <= 0) return false;
  const ext = filename.slice(dotIndex).toLowerCase();
  return PRODUCT_UPLOAD_IMAGE_EXTENSIONS.has(ext);
}

function buildLooseProductFolderName(now = new Date()) {
  const pad = (value) => String(value).padStart(2, "0");
  return `散图上传-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
}

function normalizeProductUploadFiles(entries, options = {}) {
  const looseFolderName = String(options.looseFolderName || "").trim() || buildLooseProductFolderName();
  const folderEntries = [];
  const looseEntries = [];
  let skippedCount = 0;

  for (const entry of entries || []) {
    const file = entry?.file || entry;
    const rawPath = String(entry?.relativePath || file?.webkitRelativePath || file?.name || "").trim();
    if (!isSupportedProductImagePath(rawPath)) {
      skippedCount += 1;
      continue;
    }
    const parts = rawPath
      .replace(/\\/g, "/")
      .split("/")
      .filter((part) => part && part !== "." && part !== "..");
    if (!parts.length) {
      skippedCount += 1;
      continue;
    }
    if (parts.length === 1) {
      looseEntries.push({ file, parts });
    } else {
      folderEntries.push({ file, parts });
    }
  }

  const topFolders = new Set(folderEntries.map((item) => item.parts[0]).filter(Boolean));
  const secondFolders = new Set(folderEntries.filter((item) => item.parts.length >= 3).map((item) => item.parts[1]).filter(Boolean));
  const hasDirectTopFiles = folderEntries.some((item) => item.parts.length === 2);
  const shouldStripParentFolder = topFolders.size === 1 && secondFolders.size > 1 && !hasDirectTopFiles;

  const items = [];
  const productNameSet = new Set();

  for (const item of folderEntries) {
    const relativeParts = shouldStripParentFolder && item.parts.length > 1 ? item.parts.slice(1) : item.parts;
    const productName = relativeParts[0] || "未命名产品";
    productNameSet.add(productName);
    items.push({
      file: item.file,
      productName,
      relativePath: relativeParts.join("/"),
    });
  }

  for (const item of looseEntries) {
    productNameSet.add(looseFolderName);
    items.push({
      file: item.file,
      productName: looseFolderName,
      relativePath: `${looseFolderName}/${item.parts[0]}`,
    });
  }

  return {
    items,
    productNames: Array.from(productNameSet),
    skippedCount,
  };
}

function planProductUploadBatches(items, options = {}) {
  const maxBytes = Number(options.maxBytes) > 0 ? Number(options.maxBytes) : PRODUCT_UPLOAD_BATCH_MAX_BYTES;
  const maxFiles = Number(options.maxFiles) > 0 ? Number(options.maxFiles) : PRODUCT_UPLOAD_BATCH_MAX_FILES;
  const grouped = new Map();

  for (const item of items || []) {
    const productName = String(item?.productName || "未命名产品");
    if (!grouped.has(productName)) grouped.set(productName, []);
    grouped.get(productName).push(item);
  }

  const batches = [];
  for (const [productName, groupItems] of grouped.entries()) {
    const folderBatches = [];
    let current = [];
    let currentBytes = 0;

    for (const item of groupItems) {
      const fileSize = Math.max(0, Number(item?.file?.size || 0));
      const exceedsLimits =
        current.length > 0 && (current.length >= maxFiles || currentBytes + fileSize > maxBytes);
      if (exceedsLimits) {
        folderBatches.push({
          productName,
          items: current,
          totalBytes: currentBytes,
        });
        current = [];
        currentBytes = 0;
      }
      current.push(item);
      currentBytes += fileSize;
    }

    if (current.length > 0) {
      folderBatches.push({
        productName,
        items: current,
        totalBytes: currentBytes,
      });
    }

    const partCount = folderBatches.length;
    folderBatches.forEach((batch, index) => {
      batches.push({
        ...batch,
        partIndex: index + 1,
        partCount,
      });
    });
  }

  return batches;
}

if (typeof globalThis !== "undefined") {
  globalThis.__productUploadHelpers = {
    isSupportedProductImagePath,
    normalizeProductUploadFiles,
    planProductUploadBatches,
  };
}

function readAllDirectoryEntries(directoryEntry) {
  return new Promise((resolve, reject) => {
    const reader = directoryEntry.createReader();
    const collected = [];
    const readNext = () => {
      reader.readEntries(
        (entries) => {
          if (!entries || !entries.length) {
            resolve(collected);
            return;
          }
          collected.push(...entries);
          readNext();
        },
        (error) => reject(error)
      );
    };
    readNext();
  });
}

function readFileEntry(fileEntry) {
  return new Promise((resolve, reject) => {
    fileEntry.file(resolve, reject);
  });
}

async function collectEntriesFromFileSystemEntry(entry, parentPath = "") {
  if (!entry) return [];
  if (entry.isFile) {
    const file = await readFileEntry(entry);
    const relativePath = parentPath ? `${parentPath}/${entry.name}` : entry.name;
    return [{ file, relativePath }];
  }
  if (entry.isDirectory) {
    const dirPath = parentPath ? `${parentPath}/${entry.name}` : entry.name;
    const children = await readAllDirectoryEntries(entry);
    const results = [];
    for (const child of children) {
      const childEntries = await collectEntriesFromFileSystemEntry(child, dirPath);
      results.push(...childEntries);
    }
    return results;
  }
  return [];
}

async function extractDroppedProductEntries(dataTransfer, initialRootEntries = null) {
  const rootEntries = Array.isArray(initialRootEntries)
    ? initialRootEntries
    : Array.from(dataTransfer?.items || [])
        .map((item) => (typeof item.webkitGetAsEntry === "function" ? item.webkitGetAsEntry() : null))
        .filter(Boolean);

  if (rootEntries.length > 0) {
    const collected = [];
    for (const rootEntry of rootEntries) {
      const items = await collectEntriesFromFileSystemEntry(rootEntry, "");
      collected.push(...items);
    }
    if (collected.length > 0) return collected;
  }

  return Array.from(dataTransfer?.files || []).map((file) => ({
    file,
    relativePath: file.webkitRelativePath || file.name,
  }));
}

function setProductUploadStatus(message, tone = "") {
  if (!els.productUploadStatus) return;
  const text = String(message || "").trim();
  els.productUploadStatus.textContent = text;
  els.productUploadStatus.hidden = !text;
  els.productUploadStatus.className = tone ? `upload-status ${tone}` : "upload-status";
}

function setProductUploadProgress({ active = false, percent = 0, text = "" } = {}) {
  const dropzone = els.productUploadDropzone;
  const progress = els.productUploadProgress;
  if (dropzone) dropzone.classList.toggle("is-uploading", Boolean(active));
  if (!progress) return;
  progress.hidden = !active;
  const bar = progress.querySelector(".product-upload-progress-bar");
  const label = progress.querySelector(".product-upload-progress-text");
  const safePercent = Math.max(0, Math.min(100, Math.round(percent)));
  if (bar) bar.style.width = `${safePercent}%`;
  if (label) label.textContent = text;
}

function ensureProductUploadDropzone() {
  const panel = document.querySelector(".product-upload-panel");
  if (!panel) return null;

  let dropzone = document.getElementById("productUploadDropzone");
  if (!dropzone) {
    dropzone = document.createElement("div");
    dropzone.id = "productUploadDropzone";
    dropzone.className = "product-upload-dropzone";
    dropzone.setAttribute("role", "button");
    dropzone.setAttribute("tabindex", "0");
    dropzone.setAttribute("aria-label", "拖拽或点击上传商品原图文件夹");
    dropzone.innerHTML = `
      <div class="product-upload-dropzone-icon" aria-hidden="true">+</div>
      <div class="product-upload-dropzone-copy">
        <strong data-upload-title>把单个或多个商品文件夹直接拖到这里上传</strong>
        <span data-upload-hint>支持一次拖入多个商品文件夹、含多个子文件夹的总文件夹，或直接拖入散图；点击此处也可选择文件夹（云端暂存 7 天）</span>
      </div>
      <div id="productUploadProgress" class="product-upload-progress" hidden>
        <div class="product-upload-progress-track"><div class="product-upload-progress-bar"></div></div>
        <span class="product-upload-progress-text"></span>
      </div>
    `;
    panel.appendChild(dropzone);
  }

  let statusEl = document.getElementById("productUploadStatus");
  if (!statusEl) {
    statusEl = document.createElement("div");
    statusEl.id = "productUploadStatus";
    statusEl.className = "upload-status";
    statusEl.setAttribute("role", "status");
    statusEl.setAttribute("aria-live", "polite");
    statusEl.hidden = true;
    panel.appendChild(statusEl);
  }

  els.productUploadDropzone = dropzone;
  els.productUploadProgress = dropzone.querySelector("#productUploadProgress");
  els.productUploadStatus = statusEl;
  return dropzone;
}

async function uploadProductFolder(sourceEntries = null) {
  if (state.uploadingProductFolders) {
    setProductUploadStatus("正在上传中，请稍候...", "");
    return;
  }

  const rawEntries = Array.isArray(sourceEntries)
    ? sourceEntries
    : Array.from(els.productFolderUploadInput?.files || []).map((file) => ({
        file,
        relativePath: file.webkitRelativePath || file.name,
      }));
  if (!rawEntries.length) return;

  const { items, productNames, skippedCount } = normalizeProductUploadFiles(rawEntries);
  if (!items.length) {
    setProductUploadStatus("未找到可上传的图片文件（支持 JPG/PNG/WEBP 等格式）。", "error");
    if (els.productFolderUploadInput) els.productFolderUploadInput.value = "";
    return;
  }

  const batches = planProductUploadBatches(items);
  const totalFiles = items.length;
  const totalFolders = productNames.length;
  const originalText = els.uploadProductFolderButton?.textContent || "";

  state.uploadingProductFolders = true;
  if (els.uploadProductFolderButton) {
    els.uploadProductFolderButton.disabled = true;
    els.uploadProductFolderButton.textContent = "正在上传...";
  }
  if (els.productSelectionSummary) els.productSelectionSummary.textContent = "正在上传到云端暂存区...";
  setProductUploadStatus(`准备上传 ${totalFolders} 个文件夹、共 ${totalFiles} 张原图...`, "");
  setProductUploadProgress({
    active: true,
    percent: 4,
    text: `准备上传 ${totalFolders} 个文件夹（0/${totalFiles} 张）...`,
  });

  let uploadedCount = 0;
  let lastPayload = null;
  const succeededFolders = new Set();
  const failedFolders = new Map();

  try {
    for (let index = 0; index < batches.length; index += 1) {
      const batch = batches[index];
      const folderOrder = Math.max(1, productNames.indexOf(batch.productName) + 1);
      const partLabel = batch.partCount > 1 ? `（第 ${batch.partIndex}/${batch.partCount} 批）` : "";
      const progressText = `正在上传第 ${folderOrder}/${totalFolders} 个文件夹：${batch.productName}${partLabel}（已完成 ${uploadedCount}/${totalFiles} 张）`;
      setProductUploadStatus(progressText, "");
      setProductUploadProgress({
        active: true,
        percent: Math.max(5, Math.round((uploadedCount / totalFiles) * 100)),
        text: progressText,
      });

      const formData = new FormData();
      formData.append("productName", batch.productName);
      batch.items.forEach((item, itemIndex) => {
        const fieldName = `file${itemIndex}`;
        formData.append(fieldName, item.file, item.file.name);
        formData.append(`relative_${fieldName}`, item.relativePath);
      });

      try {
        const payload = await requestJson("/api/product-upload", {
          method: "POST",
          body: formData,
        });
        lastPayload = payload;
        uploadedCount += Number(payload.uploaded_count || batch.items.length);
        succeededFolders.add(batch.productName);
      } catch (error) {
        if (!failedFolders.has(batch.productName)) {
          failedFolders.set(batch.productName, error?.message || "上传失败");
        }
      }
    }

    if (lastPayload?.product_root) {
      if (els.productRoot) els.productRoot.value = lastPayload.product_root;
      state.productRoot = lastPayload.product_root;
    }

    const retentionDays = lastPayload?.retention_days || 7;
    const skippedNote = skippedCount > 0 ? `（已自动忽略 ${skippedCount} 个非图片/系统文件）` : "";

    if (succeededFolders.size > 0) {
      setProductUploadProgress({
        active: true,
        percent: 100,
        text: `上传完成，正在刷新商品列表...`,
      });
      await scanProducts();
    }

    if (failedFolders.size === 0) {
      const okSummary = `已上传 ${succeededFolders.size} 个文件夹、${uploadedCount} 张原图，云端暂存 ${retentionDays} 天${skippedNote}`;
      if (els.productSelectionSummary) els.productSelectionSummary.textContent = okSummary;
      setProductUploadStatus(`${okSummary}。`, "success");
      if (els.summary) {
        els.summary.textContent = `产品素材已上传到云端暂存区，${retentionDays} 天后自动清理。`;
        els.summary.classList.add("visible");
      }
    } else if (succeededFolders.size > 0) {
      const failedList = Array.from(failedFolders.entries())
        .map(([name, reason]) => `${name}（${reason}）`)
        .join("、");
      const partialSummary = `已成功上传 ${succeededFolders.size} 个文件夹（${uploadedCount} 张），${failedFolders.size} 个失败：${failedList}${skippedNote}`;
      if (els.productSelectionSummary) {
        els.productSelectionSummary.textContent = `已上传 ${succeededFolders.size} 个文件夹，${failedFolders.size} 个失败`;
      }
      setProductUploadStatus(partialSummary, "error");
    } else {
      const firstError = Array.from(failedFolders.values())[0] || "上传失败";
      setProductUploadStatus(`上传失败：${firstError}`, "error");
      throw new Error(firstError);
    }
  } finally {
    state.uploadingProductFolders = false;
    setProductUploadProgress({ active: false, percent: 0, text: "" });
    if (els.uploadProductFolderButton) {
      els.uploadProductFolderButton.disabled = false;
      els.uploadProductFolderButton.textContent = originalText;
    }
    if (els.productFolderUploadInput) els.productFolderUploadInput.value = "";
  }
}

async function saveDirectorySettingsAndScan() {
  if (!els.scanButton) return;
  const productRoot = els.productRoot?.value.trim() || "";
  const outputRoot = els.imagegenOutputRoot?.value.trim() || "";
  if (!productRoot) {
    if (els.directorySettingsStatus) els.directorySettingsStatus.textContent = "请先选择商品素材目录。";
    return;
  }
  const originalText = els.scanButton.textContent;
  els.scanButton.disabled = true;
  els.scanButton.textContent = "正在扫描...";
  if (els.directorySettingsStatus) els.directorySettingsStatus.textContent = "正在保存目录并扫描商品素材...";
  try {
    await saveProductRootPreference({ silent: true });
    await scanProducts();
    const total = state.products.length;
    const complete = state.products.filter((product) => product.complete).length;
    if (els.directorySettingsStatus) els.directorySettingsStatus.textContent = `扫描完成：识别 ${total} 个商品，可出图 ${complete} 个。`;
    els.summary.textContent = `目录已保存并扫描完成：识别 ${total} 个商品，可出图 ${complete} 个。`;
    els.summary.classList.add("visible");
    closeDirectorySettingsDialog();
    openTab("productionPage");
  } catch (error) {
    if (els.directorySettingsStatus) els.directorySettingsStatus.textContent = `保存或扫描失败：${error.message}`;
    throw error;
  } finally {
    els.scanButton.disabled = false;
    els.scanButton.textContent = originalText;
  }
}

async function saveProductRootPreference(options = {}) {
  const productRoot = els.productRoot.value.trim();
  if (!productRoot) return;
  const outputRoot = els.imagegenOutputRoot?.value?.trim() || "";
  state.productRoot = productRoot;
  await requestJson("/api/product-root", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ productRoot, outputRoot }),
  });
  if (!options.silent) {
    els.summary.textContent = "商品根目录已保存";
    els.summary.classList.add("visible");
  }
}

function visualTargetProducts() {
  const selected = state.products.filter((product) => state.selectedProducts.has(productSelectionKey(product))).map((product) => product.name);
  const completeCount = state.products.filter((product) => product.complete).length;
  if (selected.length && selected.length < completeCount) return selected;
  return state.products
    .filter((product) => !product.complete || product.source_mode === "visual_failed" || product.source_mode === "needs_manual_mapping")
    .map((product) => product.name);
}

function renderProducts() {
  const selectedCount = state.products.filter((product) => state.selectedProducts.has(productSelectionKey(product))).length;
  const completeCount = state.products.filter((product) => product.complete).length;
  const missingCount = state.products.length - completeCount;
  if (els.productCount) els.productCount.textContent = String(state.products.length);
  if (els.productDoneCount) els.productDoneCount.textContent = String(completeCount);
  if (els.productMissingCount) els.productMissingCount.textContent = String(missingCount);
  const visibleProductsForSelect = filteredProducts(state.products).map(productSelectionKey);
  if (els.selectAllProducts) {
    els.selectAllProducts.checked = visibleProductsForSelect.length > 0 && visibleProductsForSelect.every((name) => state.selectedProducts.has(name));
    els.selectAllProducts.indeterminate = selectedCount > 0 && !els.selectAllProducts.checked;
  }
  renderProductFilterTabs();
  renderProductSelectionSummary();
  renderProductionMetrics();
  const search = (els.productSearchInput?.value || "").trim().toLowerCase();
  const filteredByStatus = filteredProducts(state.products);
  const visibleProducts = search
    ? filteredByStatus.filter((product) => `${product.name} ${product.owner_username || ""} ${product.path || ""}`.toLowerCase().includes(search))
    : filteredByStatus;
  if (state.products.length === 0) {
    els.products.className = "product-list empty";
    els.products.textContent = "没有找到产品文件夹";
    return;
  }
  if (visibleProducts.length === 0) {
    els.products.className = "product-list empty";
    els.products.textContent = "没有匹配的产品";
    return;
  }
  els.products.className = "product-list";
  els.products.innerHTML = `
    <div class="product-queue">
      ${visibleProducts.map(renderProductCard).join("")}
    </div>
  `;
  els.products.querySelectorAll("[data-product-toggle]").forEach((input) => {
    input.addEventListener("change", () => {
      if (input.checked) state.selectedProducts.add(input.dataset.productToggle);
      else state.selectedProducts.delete(input.dataset.productToggle);
      renderProducts();
      renderProductionReadiness();
    });
  });
  els.products.querySelectorAll("[data-preview]").forEach((button) => {
    button.addEventListener("click", () => openLightbox(button.dataset.preview, button.dataset.title));
  });
  els.products.querySelectorAll("[data-save-mapping]").forEach((button) => {
    button.addEventListener("click", () => saveProductMapping(button.dataset.saveMapping).catch(showError));
  });
  els.products.querySelectorAll("[data-delete-product-upload]").forEach((button) => {
    button.addEventListener("click", () => deleteProductUpload(button.dataset.deleteProductUpload, button.dataset.deleteProductPath).catch(showError));
  });
}

function filteredProducts(products) {
  if (state.productFilter === "complete") return products.filter((product) => product.complete);
  if (state.productFilter === "missing") return products.filter((product) => !product.complete);
  return products;
}

function renderProductFilterTabs() {
  document.querySelectorAll("[data-product-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.productFilter === state.productFilter);
  });
}

function renderProductCard(product) {
  const status = product.complete
    ? `<span class="badge product-recognition-badge">素材识别成功</span>`
    : `<span class="badge warning product-recognition-badge">素材识别失败</span>`;
  const sourceLabel = sourceModeLabel(product.source_mode);
  const error = product.recognition_error ? `<div class="recognition-error">${escapeHtml(product.recognition_error)}</div>` : "";
  const views = Object.entries(product.views)
    .map(([key, item]) => renderViewTile(key, item))
    .join("");
  const mapping = renderManualMapping(product);
  const selectionKey = productSelectionKey(product);
  const selected = state.selectedProducts.has(selectionKey);
  const disabled = "";
  const cover = productQueueCover(product)?.thumbnail || "";
  const presentCount = Object.values(product.views || {}).filter((item) => item.present).length;
  const totalCount = Object.keys(product.views || {}).length || REQUIRED_PRODUCT_VIEW_KEYS.length;
  const coverImage = renderProductCover(product, cover);
  return `
    <article class="product-row product-queue-item ${product.complete ? "" : "warning"}">
      <span class="expand-caret">▸</span>
      <label class="product-check">
        <input type="checkbox" data-product-toggle="${escapeHtml(selectionKey)}" ${selected ? "checked" : ""} ${disabled} />
      </label>
      <button class="queue-thumb" data-preview="${escapeHtml(cover)}" data-title="${escapeHtml(product.name)}">${coverImage}</button>
      <div class="product-title product-card-main">
        <strong>${escapeHtml(product.name)}</strong>
        <div class="product-card-meta">
          ${product.owner_username ? `<span>上传人：${escapeHtml(product.owner_username)}</span>` : ""}
          <span>${presentCount} / ${totalCount}</span>
          <span>${escapeHtml(sourceLabel)}</span>
        </div>
      </div>
      <div class="product-card-actions">
        ${status}
        <button class="ghost danger-link product-delete-button" type="button" data-delete-product-upload="${escapeHtml(product.name)}" data-delete-product-path="${escapeHtml(product.path || "")}">删除素材</button>
      </div>
      ${mapping}
      ${error}
    </article>
  `;
}

function renderProductCover(product, cover) {
  if (cover) {
    return `
      <img
        src="${escapeHtml(listPreviewUrl(cover))}"
        alt=""
        loading="lazy"
        onerror="this.closest('.queue-thumb').classList.add('is-missing-thumb'); this.remove();"
      />
      <span class="queue-thumb-placeholder thumb-error">
        <strong>${escapeHtml((product.name || "?").slice(0, 1))}</strong>
        <small>缩略图未加载</small>
      </span>
    `;
  }
  return `
    <span class="queue-thumb-placeholder">
      <strong>${escapeHtml((product.name || "?").slice(0, 1))}</strong>
      <small>暂无缩略图</small>
    </span>
  `;
}

function productQueueCover(product) {
  const views = product.views || {};
  const preferred = [
    views.model_back,
    views.model_side,
    views.model_front,
  ];
  return (
    preferred.find((item) => item?.present) ||
    Object.values(views).find((item) => item?.present) ||
    (product.images || []).find((item) => item?.thumbnail) ||
    null
  );
}

async function deleteProductUpload(productName, productPath = "") {
  const name = String(productName || "").trim();
  if (!name) return;
  if (!window.confirm(`确定删除“${name}”这个文件夹的原图素材吗？服务器暂存区也会一起删除。`)) return;
  const payload = await requestJson("/api/product-upload-delete", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ productName: name, productPath }),
  });
  const deletedProduct = state.products.find((product) => product.name === name && (!productPath || product.path === productPath));
  state.products = state.products.filter((product) => product !== deletedProduct);
  if (deletedProduct) state.selectedProducts.delete(productSelectionKey(deletedProduct));
  if (payload.product_root && els.productRoot) {
    els.productRoot.value = payload.product_root;
    state.productRoot = payload.product_root;
  }
  renderProducts();
  if (els.productUploadStatus) {
    els.productUploadStatus.textContent = `已删除 ${name} 的原图素材。`;
    els.productUploadStatus.className = "upload-status success";
  }
  await scanProducts();
}

async function deleteSelectedProductUploads() {
  const selected = state.products.filter((product) => state.selectedProducts.has(productSelectionKey(product)));
  if (!selected.length) {
    if (els.productUploadStatus) {
      els.productUploadStatus.textContent = "请先勾选要删除的文件夹。";
      els.productUploadStatus.className = "upload-status error";
    }
    return;
  }
  if (!window.confirm(`确定批量删除 ${selected.length} 个原图文件夹吗？服务器暂存区也会一起删除。`)) return;
  const originalText = els.deleteSelectedProductFoldersButton?.textContent || "";
  if (els.deleteSelectedProductFoldersButton) {
    els.deleteSelectedProductFoldersButton.disabled = true;
    els.deleteSelectedProductFoldersButton.textContent = "正在删除...";
  }
  try {
    const failed = [];
    for (const product of selected) {
      await requestJson("/api/product-upload-delete", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ productName: product.name, productPath: product.path || "" }),
      }).catch((error) => {
        failed.push(`${product.name}：${error.message}`);
      });
      if (!failed.some((item) => item.startsWith(`${product.name}：`))) state.selectedProducts.delete(productSelectionKey(product));
    }
    if (failed.length) {
      throw new Error(`有 ${failed.length} 个文件夹删除失败：${failed.slice(0, 3).join("；")}`);
    }
    if (els.productUploadStatus) {
      els.productUploadStatus.textContent = `已删除 ${selected.length} 个原图文件夹。`;
      els.productUploadStatus.className = "upload-status success";
    }
    await scanProducts();
  } finally {
    if (els.deleteSelectedProductFoldersButton) {
      els.deleteSelectedProductFoldersButton.disabled = false;
      els.deleteSelectedProductFoldersButton.textContent = originalText;
    }
  }
}

function renderProductSelectionSummary() {
  if (!els.productSelectionSummary) return;
  const complete = state.products.filter((product) => product.complete).length;
  const selected = state.products.filter((product) => state.selectedProducts.has(productSelectionKey(product))).length;
  const incomplete = state.products.length - complete;
  els.productSelectionSummary.textContent = `可出图 ${complete} 个，已勾选 ${selected} 个${incomplete ? `，${incomplete} 个缺素材不会生成` : ""}`;
}

function renderProductionMetrics() {
  const selectedCount = state.products.filter((product) => state.selectedProducts.has(productSelectionKey(product))).length;
  const selectedModels = selectedModelItems();
  const sceneCount = state.selectedScenes.size;
  const viewCount = selectedOutputViews().length;
  const estimatedImages = selectedCount * Math.max(selectedModels.length, 0) * Math.max(sceneCount, 0) * viewCount;
  if (els.selectedProductMetric) els.selectedProductMetric.textContent = `${selectedCount} 项`;
  if (els.selectedModelMetric) els.selectedModelMetric.textContent = selectedModels.length ? `${selectedModels.length} 个模特` : "未选择";
  if (els.selectedScenesMetric) els.selectedScenesMetric.textContent = `${sceneCount} 个场景`;
  if (els.selectedViewsMetric) els.selectedViewsMetric.textContent = selectedOutputViews().map((view) => OUTPUT_VIEW_LABELS[view] || view).join(" / ") || "未选择角度";
  if (els.selectedEngineMetric) els.selectedEngineMetric.textContent = "AI 生图";
  if (els.estimatedImagesMetric) els.estimatedImagesMetric.textContent = `${estimatedImages} 张`;
  renderSelectionSummaries();
  updateImagegenPrimaryButton();
}

function selectedOutputViews() {
  if (els.outputViewInputs?.length) {
    return Array.from(els.outputViewInputs)
      .filter((input) => input.checked)
      .map((input) => input.value)
      .filter((value) => OUTPUT_VIEW_LABELS[value]);
  }
  const checked = Array.from(els.outputViewInputs || [])
    .filter((input) => input.checked)
    .map((input) => input.value)
    .filter((value) => OUTPUT_VIEW_LABELS[value]);
  return checked.length ? checked : [...state.selectedViews].filter((value) => OUTPUT_VIEW_LABELS[value]);
}

function refreshBillingReadinessDisplay() {
  renderProductionReadiness();
  updateImagegenPrimaryButton();
}

function selectedModelItems() {
  return state.models.filter((model) => state.selectedModels.has(modelSelectionKey(model)));
}

function selectedSceneItems() {
  return state.scenes.filter((scene) => state.selectedScenes.has(scene.name));
}

function renderSelectionSummaries() {
  renderSelectedAssetSummary(els.selectedModelSummary, selectedModelItems(), "未选择模特", "model");
  renderSelectedAssetSummary(els.selectedSceneSummary, selectedSceneItems(), "未选择场景", "scene");
}

function renderSelectedAssetSummary(element, items, emptyText, type) {
  if (!element) return;
  if (!items.length) {
    element.className = "selected-summary empty";
    element.textContent = emptyText;
    return;
  }
  element.className = "selected-summary";
  element.innerHTML = `
    <span class="selected-thumb-strip">
      ${items.map((item) => renderSelectedAssetThumb(item, type)).join("")}
    </span>
  `;
}

function renderSelectedAssetThumb(item, type) {
  const fallbackName = type === "model" ? modelSelectionKey(item) : item.name;
  const label = item.label || item.name || fallbackName || "";
  const image = item.thumbnail
    ? `<img src="${escapeHtml(listPreviewUrl(item.thumbnail))}" alt="${escapeHtml(label)}" loading="lazy" />`
    : `<span class="selected-thumb-placeholder">${escapeHtml(label.slice(0, 1) || "-")}</span>`;
  return `
    <span class="selected-thumb ${type === "scene" ? "scene-thumb" : "model-thumb"}" title="${escapeHtml(label)}">
      ${image}
      <em>${escapeHtml(label)}</em>
    </span>
  `;
}

function renderViewTile(key, item) {
  const image = item.present
    ? `<button class="view-thumb" data-preview="${item.thumbnail}" data-title="${escapeHtml(item.label)}"><img src="${escapeHtml(listPreviewUrl(item.thumbnail))}" alt="" loading="lazy" decoding="async" /></button>`
    : `<div class="view-thumb missing-thumb">待生成</div>`;
  return `
    <div class="view-tile compact-view">
      ${image}
      <div class="view-label"><span>${escapeHtml(item.label)}</span><span>${escapeHtml(key)}</span></div>
    </div>
  `;
}

function renderManualMapping(product) {
  const images = product.images || [];
  if (!images.length) return "";
  const selectionKey = productSelectionKey(product);
  const makeSelect = (key) => {
    const item = product.views[key] || {};
    const selectedPath = product.mapping?.[key] || item.path || "";
    return [
      `<option value="">选择图片</option>`,
      ...images.map((image) => {
        const selected = image.path === selectedPath ? "selected" : "";
        return `<option value="${escapeHtml(image.path)}" ${selected}>${escapeHtml(image.name)}</option>`;
      }),
    ].join("");
  };
  const groups = [
    ["正面", "model_front", "真狗穿着正面"],
    ["侧面", "model_side", "真狗穿着侧面"],
    ["背面", "model_back", "真狗穿着背面"],
  ];
  const rows = groups
    .map(([title, modelKey, modelLabel]) => {
      return `
        <section class="mapping-pair">
          <h4>${escapeHtml(title)}</h4>
          <label>
            <span>${escapeHtml(modelLabel)}</span>
            <select data-map-view="${escapeHtml(selectionKey)}:${escapeHtml(modelKey)}">${makeSelect(modelKey)}</select>
          </label>
        </section>
      `;
    })
    .join("");
  return `
    <details class="manual-mapping mapping-details">
      <summary>修改映射</summary>
      <div class="mapping-header">
        <strong>三图映射</strong>
        <button data-save-mapping="${escapeHtml(selectionKey)}">保存映射</button>
      </div>
      <div class="mapping-grid">${rows}</div>
    </details>
  `;
}

async function saveProductMapping(selectionKey) {
  const product = state.products.find((item) => productSelectionKey(item) === selectionKey);
  if (!product) return;
  const mapping = {};
  REQUIRED_PRODUCT_VIEW_KEYS.forEach((key) => {
    mapping[key] = document.querySelector(`[data-map-view="${cssEscape(`${selectionKey}:${key}`)}"]`)?.value || "";
  });
  await requestJson("/api/product-mapping", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ productRoot: product.product_root || state.productRoot, productName: product.name, mapping }),
  });
  await scanProducts();
  els.summary.textContent = `${product.name} 的正反面映射已保存`;
  els.summary.classList.add("visible");
}

function renderModels() {
  if (!state.models.length) {
    els.models.innerHTML = `
      <div class="asset-empty-state">
        <strong>暂无可选模特，请联系管理员</strong>
      </div>
    `;
    return;
  }
  els.models.innerHTML = state.models
    .map((model) => {
      const key = modelSelectionKey(model);
      const selected = state.selectedModels.has(key) ? "selected" : "";
      const legacy = model.preset ? "" : "legacy";
      const status = model.preset ? "专属模特" : "旧素材需升级";
      return `
        <button class="model-card ${selected} ${legacy}" data-model="${escapeHtml(key)}">
          <div class="model-avatar"><img class="asset-thumb" src="${escapeHtml(listPreviewUrl(model.thumbnail))}" alt="" loading="lazy" decoding="async" /></div>
          <div class="model-name">${escapeHtml(model.label || model.name)}</div>
          <div class="model-status">${escapeHtml(status)}</div>
          <span class="checkmark">${selected ? "✓" : "□"}</span>
        </button>
      `;
    })
    .join("");
  els.models.querySelectorAll("[data-model]").forEach((button) => {
    button.addEventListener("click", () => {
      const key = button.dataset.model;
      if (state.selectedModels.has(key)) state.selectedModels.delete(key);
      else state.selectedModels.add(key);
      renderModels();
      renderProductionMetrics();
      renderProductionReadiness();
    });
    button.addEventListener("dblclick", () => {
      openLightbox(button.querySelector("img").src, button.dataset.model);
    });
  });
}

function modelSelectionKey(model) {
  return model?.selection_key || model?.id || model?.name || "";
}

function renderScenes() {
  if (!state.scenes.length) {
    els.scenes.innerHTML = `
      <div class="asset-empty-state">
        <strong>暂无可选场景</strong>
      </div>
    `;
    return;
  }
  els.scenes.innerHTML = filteredSceneLibrary(state.scenes, "all", "")
    .map((scene) => {
      const selected = state.selectedScenes.has(scene.name);
      return `
        <button class="scene-card ${selected ? "selected" : ""}" data-scene="${escapeHtml(scene.name)}">
          <div class="scene-image"><img class="scene-thumb" src="${escapeHtml(listPreviewUrl(scene.thumbnail))}" alt="" loading="lazy" decoding="async" /></div>
          <div class="scene-name">${escapeHtml(scene.display_label || scene.label || scene.name)}</div>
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
      renderProductionMetrics();
      renderProductionReadiness();
    });
    button.addEventListener("dblclick", () => {
      openLightbox(button.querySelector("img").src, button.dataset.scene);
    });
  });
}

function openPickerDialog(dialog) {
  if (!dialog) return;
  if (dialog === els.modelPickerDialog) ensureModelPickerRendered();
  if (dialog === els.scenePickerDialog) ensureScenePickerRendered();
  dialog.classList.remove("hidden");
}

function ensureModelPickerRendered() {
  if (state.modelPickerRendered) return;
  renderModels();
  state.modelPickerRendered = true;
}

function ensureScenePickerRendered() {
  if (state.scenePickerRendered) return;
  renderScenes();
  state.scenePickerRendered = true;
}

function ensurePresetManagersRendered(tabId = "") {
  const models = (tabId ? tabId === "modelPage" : document.getElementById("modelPage")?.classList.contains("active")) && !state.modelPresetsRendered;
  const scenes = (tabId ? tabId === "scenePage" : document.getElementById("scenePage")?.classList.contains("active")) && !state.scenePresetsRendered;
  if (models || scenes) renderPresetManagers({ models, scenes });
}

function closePickerDialog(dialog) {
  if (!dialog) return;
  dialog.classList.add("hidden");
}

function closeAllPickerDialogs() {
  closePickerDialog(els.modelPickerDialog);
  closePickerDialog(els.scenePickerDialog);
}

async function chooseDirectory(targetInput, prompt) {
  if (!targetInput) return;
  directoryPickerState.targetInput = targetInput;
  const targetLabel = targetInput === els.productRoot ? "商品素材目录" : targetInput === els.imagegenOutputRoot ? "出图保存目录" : "目标目录";
  els.directoryPickerTitle.textContent = `选择${targetLabel}`;
  if (els.directoryPickerHelp) {
    els.directoryPickerHelp.textContent = `进入目标文件夹后，点“使用此文件夹”带回目录管理。`;
  }
  els.directoryPickerDialog.classList.remove("hidden");
  await loadDirectoryPicker(targetInput.value.trim() || "");
}

async function loadDirectoryPicker(path) {
  els.directoryPickerStatus.textContent = "正在读取文件夹...";
  const payload = await requestJson("/api/list-directories", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path }),
  });
  renderDirectoryPicker(payload);
}

function renderDirectoryPicker(payload) {
  els.directoryPickerPath.value = payload.path || "";
  directoryPickerState.parent = payload.parent || "";
  renderDirectoryBreadcrumb(payload.path || "");
  if (els.directoryPickerUp) {
    els.directoryPickerUp.disabled = !payload.parent;
    els.directoryPickerUp.dataset.directoryPath = payload.parent || "";
  }
  els.directoryPickerShortcuts.innerHTML = (payload.shortcuts || [])
    .map((item) => `<button type="button" data-directory-path="${escapeHtml(item.path)}">${escapeHtml(item.name)}</button>`)
    .join("");
  const parentButton = payload.parent
    ? `<button class="directory-up" type="button" data-directory-path="${escapeHtml(payload.parent)}"><span>上级</span><small>${escapeHtml(payload.parent)}</small></button>`
    : "";
  const rows = (payload.entries || [])
    .map(
      (item) => `
        <button class="directory-entry" type="button" data-directory-path="${escapeHtml(item.path)}">
          <span>目录</span>
          <small>${escapeHtml(item.name)}</small>
        </button>
      `
    )
    .join("");
  els.directoryPickerList.innerHTML = parentButton + rows || "当前文件夹没有可继续进入的子文件夹";
  els.directoryPickerStatus.textContent = `当前选中：${payload.path || ""}`;
  document.querySelectorAll("[data-directory-path]").forEach((button) => {
    button.addEventListener("click", () => loadDirectoryPicker(button.dataset.directoryPath).catch(showError));
  });
}

function renderDirectoryBreadcrumb(path) {
  if (!els.directoryBreadcrumb) return;
  const parts = String(path || "")
    .split("/")
    .filter(Boolean);
  if (!parts.length) {
    els.directoryBreadcrumb.innerHTML = `<span>根目录</span>`;
    return;
  }
  let current = path.startsWith("/") ? "" : "";
  els.directoryBreadcrumb.innerHTML = parts
    .map((part, index) => {
      current += `/${part}`;
      const label = index === parts.length - 1 ? `<strong>${escapeHtml(part)}</strong>` : escapeHtml(part);
      return `<button type="button" data-directory-path="${escapeHtml(current)}">${label}</button>`;
    })
    .join("<span>/</span>");
}

async function selectDirectoryPickerPath() {
  const targetInput = directoryPickerState.targetInput;
  if (!targetInput) return;
  const selectedPath = els.directoryPickerPath.value.trim();
  if (!selectedPath) {
    els.directoryPickerStatus.textContent = "没有选中文件夹";
    return;
  }
  targetInput.value = selectedPath;
  els.directoryPickerDialog.classList.add("hidden");
  els.summary.textContent = `已带回目录：${selectedPath}。请在目录管理里点击“保存并扫描”。`;
  els.summary.classList.add("visible");
}

function openDirectorySettingsDialog() {
  if (!els.directorySettingsDialog) return;
  if (els.directorySettingsStatus) els.directorySettingsStatus.textContent = "等待保存目录。";
  els.directorySettingsDialog.classList.remove("hidden");
}

function closeDirectorySettingsDialog() {
  if (!els.directorySettingsDialog) return;
  els.directorySettingsDialog.classList.add("hidden");
}

function sceneOwnerName(value) {
  const name = String(value || "").trim();
  return name === "小王" ? "小琴" : name;
}

function filteredSceneLibrary(scenes, owner, query) {
  const keywords = String(query || "").trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return scenes.filter((scene) => {
    const isPrivate = scene.access_scope === "exclusive";
    if (owner === "shared" && isPrivate) return false;
    if (owner === "mine" && !isPrivate) return false;
    if (owner.startsWith("owner:") && (!isPrivate || sceneOwnerName(scene.owner_username) !== sceneOwnerName(owner.slice(6)))) return false;
    const text = [scene.scene_code, scene.label, scene.name, scene.id, scene.display_label]
      .map((value) => String(value || "").toLocaleLowerCase()).join(" ");
    return keywords.every((keyword) => text.includes(keyword));
  }).sort((a, b) => {
    const nameA = String(a.label || a.name || a.id || "").trim();
    const nameB = String(b.label || b.name || b.id || "").trim();
    return nameA.localeCompare(nameB, "zh-CN")
      || Number(a.scene_code || 0) - Number(b.scene_code || 0)
      || String(a.id || "").localeCompare(String(b.id || ""));
  });
}

function renderSceneLibraryFilters() {
  if (!els.sceneOwnerFilter) return;
  const options = [["all", "全部所属"], ["shared", "共用场景"]];
  if (isAdminAccount()) {
    const owners = [...new Set(state.scenes.filter((scene) => scene.access_scope === "exclusive")
      .map((scene) => sceneOwnerName(scene.owner_username)).filter(Boolean))];
    owners.sort((a, b) => a.localeCompare(b, "zh-CN"));
    owners.forEach((owner) => options.push([`owner:${owner}`, `${owner}专属`]));
  } else {
    options.push(["mine", "我的私有场景"]);
  }
  if (!options.some(([value]) => value === state.sceneLibraryOwner)) state.sceneLibraryOwner = "all";
  els.sceneOwnerFilter.innerHTML = options.map(([value, label]) =>
    `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`).join("");
  els.sceneOwnerFilter.value = state.sceneLibraryOwner;

}

function reconcileSceneCards(container, html) {
  const template = document.createElement("template");
  template.innerHTML = html;
  const existing = new Map([...container.querySelectorAll("[data-scene-key]")].map((node) => [node.dataset.sceneKey, node]));
  const focused = container.contains(document.activeElement) ? document.activeElement : null;
  const selection = focused && typeof focused.selectionStart === "number" ? [focused.selectionStart, focused.selectionEnd] : null;
  const positions = [];
  for (let node = container; node; node = node.parentElement) {
    positions.push([node, node.scrollTop, node.scrollLeft]);
  }
  template.content.querySelectorAll("[data-scene-key]").forEach((node) => {
    const old = existing.get(node.dataset.sceneKey);
    if (old && old.dataset.sceneRevision === node.dataset.sceneRevision) node.replaceWith(old);
  });
  container.replaceChildren(template.content);
  if (focused?.isConnected) {
    focused.focus({ preventScroll: true });
    if (selection) focused.setSelectionRange(...selection);
  }
  positions.forEach(([node, top, left]) => { node.scrollTop = top; node.scrollLeft = left; });
}

function renderPresetManagers(options = { models: false, scenes: true }) {
  if (options.models) {
    els.modelPresets.innerHTML = state.models.map(renderModelPresetCard).join("");
    state.modelPresetsRendered = true;
  }
  if (options.scenes) {
    renderSceneLibraryFilters();
    const scenes = filteredSceneLibrary(state.scenes, state.sceneLibraryOwner, state.sceneLibraryQuery);
    const sharedScenes = scenes.filter((scene) => scene.access_scope !== "exclusive");
    const privateScenes = scenes.filter((scene) => scene.access_scope === "exclusive");
    if (els.sceneLibraryResultCount) els.sceneLibraryResultCount.textContent = `${scenes.length} / ${state.scenes.length} 个场景`;
    const privateTitle = isAdminAccount() ? "私有场景" : "我的私有场景";
    reconcileSceneCards(els.scenePresets, scenes.length ? `
      ${renderScenePresetGroup("共用场景", sharedScenes, "所有店长都可以使用，共用场景不能由店长删除")}
      ${renderScenePresetGroup(privateTitle, privateScenes, isAdminAccount() ? "按所属店长显示全部私有场景" : "只有你可以使用，也只有你可以永久删除")}
    ` : `<div class="scene-group-empty">没有符合条件的场景</div>`);
    state.scenePresetsRendered = true;
  }
  // Bind once per node. Unchanged cards retain drafts, images and their handlers.
  [els.modelPresets, els.scenePresets].filter(Boolean).forEach((container) => {
    container.querySelectorAll("[data-delete-scene], [data-save-prompt], [data-manager-preview], [data-scene-detail]").forEach((button) => {
      if (button.dataset.speedBound) return;
      button.dataset.speedBound = "1";
      if (button.hasAttribute("data-delete-scene")) button.addEventListener("click", () => deleteScenePreset(button.dataset.deleteScene).catch(() => notifySceneLibrary("删除未完成，请刷新确认后重试。")));
      if (button.hasAttribute("data-scene-detail")) button.addEventListener("click", () => openSceneDetailDialog(button.dataset.sceneDetail));
      if (button.hasAttribute("data-save-prompt")) button.addEventListener("click", () => savePrompt(button.dataset.promptKind, button.dataset.assetId));
      if (button.hasAttribute("data-manager-preview")) button.addEventListener("click", () => openLightbox(button.dataset.managerPreview, button.dataset.title));
    });
  });
}

function renderScenePresetGroup(title, scenes, description) {
  if (!scenes.length) return "";
  const cards = scenes.length
    ? scenes.map(renderScenePresetCard).join("")
    : `<div class="scene-group-empty">当前没有${escapeHtml(title)}</div>`;
  return `
    <section class="scene-preset-group">
      <header>
        <div>
          <h3>${escapeHtml(title)}</h3>
          ${description ? `<span class="scene-group-desc">${escapeHtml(description)}</span>` : ""}
        </div>
        <strong>${scenes.length} 个</strong>
      </header>
      <div class="manager-grid">${cards}</div>
    </section>
  `;
}

function renderModelPresetCard(model) {
  const promptStatus = model.prompt ? "提示词已配置" : "提示词待补充";
  const poseLabels = [
    ["standing_front", "站正"],
    ["standing_side", "站侧"],
    ["sitting_front", "坐正"],
    ["sitting_side", "坐侧"],
    ["sitting_back", "坐背"],
  ];
  const availablePoses = poseLabels.filter(([key]) => model[key]).map(([, label]) => label);
  const poseStatus = availablePoses.length ? `${availablePoses.length}/5 视图` : "旧素材";
  return `
    <article class="manager-card model-readonly-card">
      <button class="manager-thumb" data-manager-preview="${escapeHtml(model.thumbnail)}" data-title="${escapeHtml(model.label || model.name)}">
        <img src="${escapeHtml(listPreviewUrl(model.thumbnail))}" alt="" loading="lazy" decoding="async" />
      </button>
      <div class="manager-main">
        <strong>${escapeHtml(model.label || model.name)}</strong>
        <div class="model-readonly-status">
          <span>${escapeHtml(poseStatus)}</span>
          <span>${promptStatus}</span>
        </div>
      </div>
    </article>
  `;
}

function renderScenePresetCard(scene) {
  const id = scene.id || scene.name;
  const label = scene.display_label || scene.label || scene.name;
  const accessText = scene.access_scope === "exclusive" ? `所属：${sceneOwnerName(scene.owner_username) || "店长"}` : "共用";
  const deleteButton = isAdminAccount() || scene.can_permanently_delete
    ? `<button class="danger-link" data-delete-scene="${escapeHtml(scene.id || scene.name)}" data-permanent="${scene.can_permanently_delete ? "true" : "false"}">${scene.can_permanently_delete ? "永久删除" : "删除"}</button>`
    : "";
  return `
    <article class="scene-gallery-card" data-scene-key="${escapeHtml(scene.id || scene.name)}" data-scene-revision="${escapeHtml(JSON.stringify([scene, isAdminAccount()]))}">
      <button class="scene-gallery-image" type="button" data-scene-detail="${escapeHtml(id)}" aria-label="查看场景：${escapeHtml(label)}">
        <img src="${escapeHtml(listPreviewUrl(scene.preview || scene.thumbnail))}" alt="${escapeHtml(label)}" loading="lazy" decoding="async" />
      </button>
      <div class="scene-gallery-info">
        <strong>${escapeHtml(label)}</strong>
        <span>${escapeHtml(accessText)}</span>
        <div class="scene-gallery-actions">
          <button type="button" data-scene-detail="${escapeHtml(id)}">详情</button>
          ${deleteButton}
        </div>
      </div>
    </article>
  `;
}

function rememberSceneModalPosition() {
  state.sceneModalReturn = {
    x: window.scrollX, y: window.scrollY,
    list: els.scenePresets.scrollTop, trigger: document.activeElement,
  };
  document.body.classList.add("scene-modal-open");
}

function restoreSceneModalPosition(sceneId = "") {
  document.body.classList.remove("scene-modal-open");
  const position = state.sceneModalReturn;
  state.sceneModalReturn = null;
  if (!position) return;
  requestAnimationFrame(() => {
    const trigger = position.trigger?.isConnected ? position.trigger
      : sceneId ? els.scenePresets.querySelector(`[data-scene-detail="${cssEscape(sceneId)}"]`) : els.openSceneCreate;
    trigger?.focus({ preventScroll: true });
    els.scenePresets.scrollTop = position.list;
    window.scrollTo(position.x, position.y);
  });
}

function sceneDetailValues() {
  return JSON.stringify([els.sceneDetailPositive.value, els.sceneDetailNegative.value, els.sceneDetailNote.value]);
}

function openSceneDetailDialog(sceneId) {
  const scene = state.scenes.find((item) => (item.id || item.name) === sceneId);
  if (!scene || els.sceneDetailDialog.open) return;
  state.sceneDetailId = sceneId;
  els.sceneDetailLabel.textContent = scene.display_label || scene.label || scene.name;
  els.sceneDetailImage.src = scene.preview || scene.thumbnail;
  els.sceneDetailImage.alt = scene.label || scene.name;
  els.sceneDetailOwner.textContent = scene.access_scope === "exclusive"
    ? `所属：${sceneOwnerName(scene.owner_username) || "店长"}` : "所属：共用";
  els.sceneDetailPositive.value = scene.prompt || "";
  els.sceneDetailNegative.value = scene.negative_prompt || "";
  els.sceneDetailNote.value = scene.note || "";
  const editable = isAdminAccount();
  [els.sceneDetailPositive, els.sceneDetailNegative, els.sceneDetailNote].forEach((field) => { field.readOnly = !editable; });
  els.saveSceneDetail.hidden = !editable;
  els.saveSceneDetail.disabled = !editable;
  els.cancelSceneDetail.textContent = editable ? "取消" : "关闭";
  els.sceneDetailStatus.textContent = "";
  state.sceneDetailSavedValues = sceneDetailValues();
  rememberSceneModalPosition();
  els.sceneDetailDialog.showModal();
}

function closeSceneDetailDialog() {
  if (state.sceneDetailSaving) return;
  if (isAdminAccount() && sceneDetailValues() !== state.sceneDetailSavedValues
    && !window.confirm("修改尚未保存，确定放弃修改吗？")) return;
  const sceneId = state.sceneDetailId;
  els.sceneDetailDialog.close();
  state.sceneDetailId = "";
  restoreSceneModalPosition(sceneId);
}

async function saveSceneDetail(event) {
  event.preventDefault();
  if (!isAdminAccount() || !state.sceneDetailId || state.sceneDetailSaving) return;
  state.sceneDetailSaving = true;
  els.saveSceneDetail.disabled = true;
  els.sceneDetailStatus.textContent = "正在保存…";
  const sceneId = state.sceneDetailId;
  const values = sceneDetailValues();
  const [positivePrompt, negativePrompt, note] = JSON.parse(values);
  try {
    const payload = await requestJson("/api/prompt-update", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ kind: "scene", id: sceneId, positivePrompt, negativePrompt, note }),
    });
    updateLibraries(payload.libraries);
    state.sceneDetailSavedValues = values;
    els.sceneDetailStatus.textContent = "已保存";
  } catch (error) {
    els.sceneDetailStatus.textContent = "保存未成功，请稍后重试；修改内容已保留。";
  } finally {
    state.sceneDetailSaving = false;
    els.saveSceneDetail.disabled = !isAdminAccount();
  }
}

function sceneCreateValues() {
  return JSON.stringify(Array.from(els.sceneForm.elements).filter((field) => field.name).map((field) => [
    field.name, field.type === "file" ? Array.from(field.files || []).map((file) => file.name) : field.value,
  ]));
}

function openSceneCreateDialog() {
  if (els.sceneCreateDialog.open) return;
  renderSceneAccessOptions();
  els.sceneFormStatus.textContent = "";
  state.sceneCreateInitialValues = sceneCreateValues();
  rememberSceneModalPosition();
  els.sceneCreateDialog.showModal();
}

function closeSceneCreateDialog(force = false) {
  if (!force && state.sceneCreateSaving) return;
  if (!force && sceneCreateValues() !== state.sceneCreateInitialValues
    && !window.confirm("新增资料尚未保存，确定关闭吗？")) return;
  els.sceneCreateDialog.close();
  restoreSceneModalPosition();
}

function notifySceneLibrary(message) {
  els.sceneLibraryNotice.textContent = message;
  els.sceneLibraryNotice.hidden = false;
}

async function createScenePreset(event) {
  event.preventDefault();
  if (state.sceneCreateSaving) return;
  state.sceneCreateSaving = true;
  const submitButton = els.sceneForm.querySelector('button[type="submit"]');
  setFormStatus(els.sceneFormStatus, "正在新增场景，请稍等...", "busy");
  submitButton.disabled = true;
  const originalText = submitButton.textContent;
  submitButton.textContent = "新增中...";
  try {
    const formData = new FormData(els.sceneForm);
    const payload = await requestJson("/api/scene-create", { method: "POST", body: formData });
    state.sceneLibraryOwner = "all";
    state.sceneLibraryQuery = "";
    if (els.sceneLibrarySearch) els.sceneLibrarySearch.value = "";
    updateLibraries(payload.libraries);
    els.sceneForm.reset();
    renderSceneAccessOptions();
    const presetId = payload.preset?.id || "新场景";
    const ownershipMessage = !isAdminAccount() ? "，已加入我的私有场景" : "";
    notifySceneLibrary(`已新增场景：${presetId}${ownershipMessage}`);
    closeSceneCreateDialog(true);
    els.summary.textContent = `已新增场景：${presetId}`;
    els.summary.classList.add("visible");
  } catch (error) {
    setFormStatus(els.sceneFormStatus, `新增失败：${error.message}`, "error");
    throw error;
  } finally {
    state.sceneCreateSaving = false;
    submitButton.disabled = false;
    submitButton.textContent = originalText;
  }
}

async function deleteScenePreset(sceneId) {
  if (!confirmTaskImpact(`删除场景预设：${sceneId}`)) return;
  const scene = state.scenes.find((item) => (item.id || item.name) === sceneId);
  const permanent = Boolean(scene?.can_permanently_delete);
  const warning = permanent
    ? "这是永久删除：场景图片、配置和权限记录都会立即删除，无法恢复。确定继续吗？"
    : "删除后，此场景将不能用于出图。如需恢复，请联系维护人员。确认删除？";
  if (!window.confirm(warning)) return;
  const payload = await requestJson("/api/scene-delete", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ sceneId }),
  });
  updateLibraries(payload.libraries);
  notifySceneLibrary(`已删除场景：${sceneId}`);
  els.summary.textContent = `${payload.permanent ? "已永久删除" : "场景预设已删除"}：${sceneId}`;
  els.summary.classList.add("visible");
}

function setFormStatus(element, message, tone = "") {
  if (!element) return;
  element.textContent = message;
  element.className = `form-status ${tone}`.trim();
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

async function exportBatchImagegenJobs() {
  if (!validateImagegenReadiness(true)) return;
  if (!(await confirmImagegenSubmission())) return;
  const engine = "ark";
  els.exportBatchImagegenButton.disabled = true;
  els.exportBatchImagegenButton.textContent = "出图中...";
  try {
    if (!state.productRoot) await scanProducts();
    const scenes = [...state.selectedScenes];
    const models = [...state.selectedModels];
    const selectedProducts = selectedCompleteProducts();
    const productGroups = new Map();
    selectedProducts.forEach((product) => {
      const root = product.product_root || state.productRoot;
      if (!productGroups.has(root)) productGroups.set(root, []);
      productGroups.get(root).push(product.name);
    });
    if (state.imagegenQuota && state.imagegenQuota.reached) {
      const msg = `当前作品已达上限（${state.imagegenQuota.limit}组），请马上下载之前的作品，然后删除；要出新品请先删掉旧作品。`;
      window.alert(msg);
      renderProductionReadiness(msg, "error");
      return;
    }
    renderImagegenProgress({
      total: 0,
      output_exists: 0,
      imported: 0,
      pending_import: 0,
      missing_outputs: 0,
      diagnostic_message: "正在生成出图任务",
    });
    renderProductionReadiness("正在生成任务并调用 AI 生图，请稍等...");
    const createdTaskIds = [];
    let lastPayload = null;
    for (const [productRoot, productNames] of productGroups.entries()) {
      const payload = await requestJson("/api/imagegen-run", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          productRoot,
          model: models[0] || "",
          models,
          scenes,
          selectedProducts: productNames,
          views: selectedOutputViews(),
          useVisualMapping: false,
          engine,
          provider: selectedModelSelection().provider,
          arkModel: selectedModelSelection().arkModel,
          promptVersion: els.promptVersionSelect?.value || "v6.0",
          arkSize: selectedArkSize(),
          aspectRatio: els.arkAspectRatio?.value || "1:1",
          outputRoot: els.imagegenOutputRoot.value.trim(),
        }),
      });
      lastPayload = payload;
      state.currentPackagePath = payload.package_ref || taskPackageRef(payload.task || {}) || payload.package_path || "";
      applyBillingUpdate(payload.billing);
      updateImagegenTasks(payload.tasks || (payload.task ? [payload.task, ...state.imagegenTasks] : state.imagegenTasks));
      const historyTask = (state.historyTasks || []).find((task) => taskPackageRef(task) === state.currentPackagePath);
    if (historyTask && payload.status) historyTask.status = payload.status;
    renderImagegenBatchStatus(payload.status);
      if (payload.task?.task_id) createdTaskIds.push(taskRecordId(payload.task));
      const arkRun = payload.ark_run || {};
      if (arkRun.error) throw new Error(arkRun.error);
    }
    if (els.batchSummary) els.batchSummary.textContent = `出图任务已生成：${createdTaskIds.join("、") || state.currentPackagePath}`;
    const lastArkRun = lastPayload?.ark_run || {};
    els.summary.textContent = lastArkRun.already_running
      ? "AI 生图任务已在服务器后台运行；可以关闭页面，回来刷新任务列表查看进度。"
      : `AI 生图任务已交给服务器后台${createdTaskIds.length > 1 ? `，按上传账号拆分为 ${createdTaskIds.length} 个任务` : ""}；可以关闭页面，完成后回来刷新任务列表并加入审核。`;
    els.summary.classList.add("visible");
    renderProductionReadiness("AI 生图已在服务器后台运行。页面关闭不会中断；完成后重新打开系统，刷新任务列表，点“加入审核”后下载图片。");
    startImagegenStatusPolling();
  } catch (error) {
    renderImagegenError(error);
    throw error;
  } finally {
    els.exportBatchImagegenButton.disabled = false;
    updateImagegenPrimaryButton();
  }
}

function confirmImagegenSubmission() {
  const products = selectedCompleteProducts();
  const models = selectedModelItems();
  const scenes = selectedSceneItems();
  const views = selectedOutputViews();
  const total = products.length * models.length * scenes.length * views.length;
  const estimate = estimatedImagegenCompletion(total);
  const submittedAt = new Date();
  const operator = accountDisplayName(state.account || {}) || "当前账号";
  const rows = [
    ["操作人", operator],
    ["提交时间", submittedAt.toLocaleString("zh-CN", { hour12: false })],
    ["商品款式", compactGenerationList(products.map((product) => product.name), "款")],
    ["宠物模特", compactGenerationList(models.map((model) => model.label || model.name || modelSelectionKey(model)), "个")],
    ["出图场景", compactGenerationList(scenes.map((scene) => scene.display_label || scene.label || scene.name), "个")],
    ["出图角度", views.map((view) => OUTPUT_VIEW_LABELS[view] || view).join("、") || "-"],
    ["预计图片", `共 ${total} 张`],
    ["生图模型", selectedModelSelection().label],
    ["提示词版本", els.promptVersionSelect?.selectedOptions?.[0]?.textContent || "自然真实新版（v6.0）"],
    ["预估费用", isOpenAIProvider(selectedImageProvider()) ? "待确认，以 OpenAI 实际账单为准" : state.referenceUnitPriceCents > 0
      ? `¥${((total * state.referenceUnitPriceCents) / 100).toFixed(2)}（${total} 张 × ¥${(state.referenceUnitPriceCents / 100).toFixed(2)}）`
      : "参考单价待管理员设置"],
    ["预计完成", isOpenAIProvider(selectedImageProvider()) ? "以实际生成进度为准" : `${estimate.finishText}（约 ${estimate.durationText}）`],
  ];
  if (!els.generationConfirmDialog || !els.generationConfirmBody) {
    return Promise.resolve(window.confirm(rows.map(([label, value]) => `${label}：${value}`).join("\n") + "\n\n确认生成吗？"));
  }
  els.generationConfirmBody.innerHTML = rows
    .map(
      ([label, value]) => `
        <div class="generation-confirm-row">
          <span>${escapeHtml(label)}</span>
          <strong>${escapeHtml(value)}</strong>
        </div>
      `
    )
    .join("");
  els.generationConfirmDialog.classList.remove("hidden");
  return new Promise((resolve) => {
    const finish = (confirmed) => {
      els.generationConfirmDialog.classList.add("hidden");
      els.submitGenerationConfirm.onclick = null;
      els.cancelGenerationConfirm.onclick = null;
      resolve(confirmed);
    };
    els.submitGenerationConfirm.onclick = () => finish(true);
    els.cancelGenerationConfirm.onclick = () => finish(false);
  });
}

async function saveReferenceUnitPrice() {
  const yuan = Number(els.referenceUnitPriceInput?.value || 0);
  const unitPriceCents = Math.round(yuan * 100);
  if (unitPriceCents <= 0) throw new Error("参考单价必须大于 0。");
  const payload = await requestJson("/api/admin/reference-price", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ unitPriceCents }),
  });
  state.referenceUnitPriceCents = Number(payload.unit_price_cents || unitPriceCents);
  if (els.referenceUnitPriceInput) {
    els.referenceUnitPriceInput.value = (state.referenceUnitPriceCents / 100).toFixed(2);
  }
  setAuthStatus("AI 出图参考单价已保存；只用于预估费用，不影响生图权限。");
}

function compactGenerationList(values, unit) {
  const uniqueValues = [...new Set(values.map((value) => String(value || "").trim()).filter(Boolean))];
  if (!uniqueValues.length) return "-";
  const visible = uniqueValues.slice(0, 4);
  const remainder = uniqueValues.length - visible.length;
  return `${visible.join("、")}${remainder > 0 ? ` 等 ${uniqueValues.length} ${unit}` : ""}`;
}

function estimatedImagegenCompletion(totalImages) {
  const averages = state.imagegenTasks
    .map((task) => {
      const total = Number(task.status?.total || 0);
      const started = new Date(task.created_at || "").getTime();
      const completed = new Date(task.completed_at || "").getTime();
      if (!total || !Number.isFinite(started) || !Number.isFinite(completed) || completed <= started) return 0;
      return (completed - started) / total;
    })
    .filter((value) => value >= 15000 && value <= 180000);
  const averagePerImageMs = averages.length
    ? averages.reduce((sum, value) => sum + value, 0) / averages.length
    : 60000;
  const durationMs = Math.max(60000, totalImages * averagePerImageMs);
  const finishAt = new Date(Date.now() + durationMs);
  return {
    durationText: formatDuration(durationMs),
    finishText: finishAt.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false }),
  };
}

async function runArkImagegenBatch(packagePath) {
  const sel = selectedModelSelection();
  const payload = await requestJson("/api/ark-imagegen-run", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ packageRef: packagePath, provider: sel.provider, arkModel: sel.arkModel, size: selectedArkSize(), aspectRatio: els.arkAspectRatio?.value || "1:1" }),
  });
  applyBillingUpdate(payload.billing);
  renderImagegenBatchStatus(payload.status);
  updateImagegenTasks(payload.tasks || state.imagegenTasks);
  if (payload.error) {
    els.summary.textContent = `AI 生图未开始：${payload.error}`;
    els.summary.classList.add("visible");
    renderProductionReadiness(`AI 生图未开始：${payload.error}`);
    return;
  }
  if (payload.started || payload.already_running) {
    els.summary.textContent = payload.already_running
      ? "AI 生图任务已在服务器后台运行；可以关闭页面，回来刷新任务列表查看进度。"
      : "AI 生图任务已交给服务器后台；可以关闭页面，完成后回来刷新任务列表并加入审核。";
    els.summary.classList.add("visible");
    renderProductionReadiness("AI 生图已在服务器后台运行。页面关闭不会中断；完成后重新打开系统，刷新任务列表，点“加入审核”后下载图片。");
    return;
  }
  const failed = Number(payload.summary?.failed || 0);
  const generated = Number(payload.summary?.generated || 0);
  els.summary.textContent = failed
    ? `AI 生图已生成 ${generated} 张，${failed} 张失败，请检查任务状态。`
    : `AI 生图已生成 ${generated} 张。下一步：在任务列表栏加入审核。`;
  els.summary.classList.add("visible");
  renderProductionReadiness(failed ? "AI 生图完成但有失败项，请查看下方清单状态。" : "AI 生图完成。下一步：点“加入审核”，下方出图审核会直接显示缩略图。");
}

function startImagegenStatusPolling() {
  if (state.imagegenStatusPollTimer) window.clearInterval(state.imagegenStatusPollTimer);
  state.imagegenStatusPollTimer = window.setInterval(() => {
    refreshImagegenBatchStatus({ silent: true }).catch(() => {});
  }, 10000);
}

async function refreshImagegenBatchStatus(options = {}) {
  if (state.imagegenStatusPollInFlight || !state.currentPackagePath) return;
  state.imagegenStatusPollInFlight = true;
  try {
    if (!options.silent) renderProductionReadiness("正在检查清单里的图片是否已经落到目标文件夹...");
    const payload = await requestJson("/api/imagegen-batch-status", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ packageRef: state.currentPackagePath }),
    });
    const historyTask = (state.historyTasks || []).find((task) => taskPackageRef(task) === state.currentPackagePath);
    if (historyTask && payload.status) historyTask.status = payload.status;
    renderImagegenBatchStatus(payload.status);
    applyBillingUpdate(payload.status?.settlement);
    updateImagegenTasks(payload.tasks || state.imagegenTasks);
    if (payload.status?.missing_outputs === 0 && state.imagegenStatusPollTimer) {
      if (Number(payload.status?.pending_import || 0) === 0) {
        window.clearInterval(state.imagegenStatusPollTimer);
        state.imagegenStatusPollTimer = null;
      }
    }
  } finally {
    state.imagegenStatusPollInFlight = false;
  }
}

async function importImagegenBatchOutputs(options = {}) {
  const packagePath = options.packagePath || state.currentPackagePath;
  if (!packagePath) throw new Error("请先选择任务");
  if (!options.silent) renderProductionReadiness("正在加入已落图图片到审核...");
  const payload = await requestJson("/api/imagegen-batch-import", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ packageRef: packagePath }),
  });
  renderImagegenBatchStatus(payload.status);
  applyBillingUpdate(payload.status?.settlement);
  updateImagegenTasks(payload.tasks || state.imagegenTasks);
  updateReview(payload.review);
  if (!options.silent) {
    const feedback = imagegenImportFeedback(payload.summary);
    els.summary.textContent = feedback.summaryText;
    els.summary.classList.add("visible");
    showProductionReviewQueue(feedback.reviewText);
    renderProductionReadiness();
  }
  return payload;
}

async function importAllImagegenBatchOutputs() {
  const packagePaths = state.imagegenTasks.map((task) => taskPackageRef(task)).filter(Boolean);
  if (!packagePaths.length) throw new Error("暂无可加入审核的任务");
  renderProductionReadiness("正在把所有任务的已落图图片加入审核...");
  let imported = 0;
  let skippedMissing = 0;
  let skippedExisting = 0;
  for (const packagePath of packagePaths) {
    state.currentPackagePath = packagePath;
    const payload = await importImagegenBatchOutputs({ packagePath, silent: true });
    imported += Number(payload.summary?.imported || 0);
    skippedMissing += Number(payload.summary?.skipped_missing || 0);
    skippedExisting += Number(payload.summary?.skipped_existing || 0);
  }
  await refreshImagegenTasks({ silent: true });
  const feedback = imagegenImportFeedback({ imported, skipped_missing: skippedMissing, skipped_existing: skippedExisting });
  els.summary.textContent = feedback.summaryText;
  els.summary.classList.add("visible");
  showProductionReviewQueue(feedback.reviewText);
  renderProductionReadiness();
}

async function refreshAllImagegenTasksFromButton(button) {
  if (button) {
    button.disabled = true;
    button.textContent = "刷新中";
  }
  try {
    await refreshImagegenTasks();
    els.summary.textContent = "任务列表已刷新。";
    els.summary.classList.add("visible");
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = "刷新今日任务";
    }
  }
}

async function importAllImagegenTasksFromButton(button) {
  if (button) {
    button.disabled = true;
    button.textContent = "加入中";
  }
  try {
    await importAllImagegenBatchOutputs();
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = "全部加入审核";
    }
  }
}

function imagegenImportFeedback(summary = {}) {
  const imported = Number(summary.imported || 0);
  const skippedMissing = Number(summary.skipped_missing || 0);
  const skippedExisting = Number(summary.skipped_existing || 0);
  const reviewReady = imported + skippedExisting;
  const summaryText = `本条任务审核图 ${reviewReady} 张，本次新增 ${imported} 张，缺失输出 ${skippedMissing} 张`;
  const reviewText =
    reviewReady > 0
      ? `本条任务已有 ${reviewReady} 张进入审核；下方审核区仍显示当前账号可见的审核总清单。`
      : `没有可加入审核的成图，缺失输出 ${skippedMissing} 张。`;
  return { summaryText, reviewText };
}

async function openOutputDirectory(event) {
  event.preventDefault();
  const path = els.imagegenOutputRoot?.value?.trim() || "";
  if (!path) throw new Error("请先填写输出根目录");
  const payload = await requestJson("/api/open-output-directory", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path, packagePath: state.currentPackagePath || "" }),
  });
  els.summary.textContent = `已打开输出目录：${payload.path}`;
  els.summary.classList.add("visible");
}

async function refreshImagegenTasks(options = {}) {
  const payload = await requestJson("/api/imagegen-tasks");
  updateImagegenTasks(payload.tasks || []);
  if (payload.imagegen_quota) {
    state.imagegenQuota = payload.imagegen_quota;
    renderImagegenQuotaBanner();
  }
  refreshReviewAssetSummary().catch(() => {});
  if (!options.silent && state.currentPackagePath) {
    const task = allLoadedTasks().find((item) => taskPackageRef(item) === state.currentPackagePath);
    if (task?.status) renderImagegenBatchStatus(task.status);
  }
}

function allLoadedTasks() { return [...state.imagegenTasks, ...(state.historyTasks || [])]; }

async function openTaskHistoryDialog() {
  state.taskHistoryOpen = true;
  const dialog = document.getElementById("taskHistoryDialog");
  dialog.classList.remove("hidden");
  document.getElementById("closeTaskHistoryButton").focus();
  document.getElementById("historyTaskList").textContent = "正在加载…";
  try {
    const payload = await requestJson("/api/imagegen-tasks?scope=history");
    state.historyTasks = payload.tasks || [];
    if (state.taskHistoryOpen) renderTaskHistory(true);
  } catch (error) {
    document.getElementById("historyTaskList").textContent = "加载失败，请关闭后重试。";
    showError(error);
  }
}

function closeTaskHistoryDialog() {
  state.taskHistoryOpen = false;
  document.getElementById("taskHistoryDialog").classList.add("hidden");
  document.getElementById("openTaskHistoryButton").focus();
}

document.getElementById("openTaskHistoryButton").addEventListener("click", openTaskHistoryDialog);
document.getElementById("closeTaskHistoryButton").addEventListener("click", closeTaskHistoryDialog);
document.getElementById("taskHistoryDialog").addEventListener("click", (event) => {
  if (event.target.id === "taskHistoryDialog") closeTaskHistoryDialog();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && state.taskHistoryOpen && els.taskDetailDialog?.classList.contains("hidden")) closeTaskHistoryDialog();
});

function updateImagegenTasks(tasks) {
  state.imagegenTasks = tasks || [];
  if (!state.currentPackagePath && state.imagegenTasks.length) {
    state.currentPackagePath = taskPackageRef(state.imagegenTasks[0]);
  }
  renderTaskHistory();
  if (state.taskHistoryOpen) renderTaskHistory(true);
  renderInfoDialog();
}

function taskPackageRef(task) {
  return task.package_ref || task.packagePath || task.package_path || "";
}

function taskDisplayState(task = {}, status = {}) {
  const total = Number(status.total || 0);
  const done = Number(status.output_exists || 0);
  const diagnostic = String(status.diagnostic_type || "");
  if (status.cancelled || status.cancel_requested || diagnostic.includes("cancel")) {
    return { label: "已停止", className: "warning-text", final: true };
  }
  if (total > 0 && done >= total) {
    return { label: "已完成", className: "ok-text", final: true };
  }
  if (diagnostic === "image_size_mismatch" && status.backend_running === false) {
    return { label: "失败", className: "error-text", final: true };
  }
  if (diagnostic === "image_size_mismatch" && status.backend_running === true) {
    return { label: "进行中", className: "progress-text", final: false };
  }
  if (diagnostic === "ark_generation_failed" || diagnostic === "ark_api_key_missing") {
    return { label: "失败", className: "error-text", final: true };
  }
  if (diagnostic === "ark_interrupted_partial_generation") {
    return { label: "已中断", className: "warning-text", final: true };
  }
  if (diagnostic === "ark_not_started_or_interrupted" || (diagnostic === "model_generation_not_started" && status.backend_running === false)) {
    return { label: "未启动/中断", className: "warning-text", final: true };
  }
  if (done > 0) {
    return { label: "进行中", className: "progress-text", final: false };
  }
  return { label: "待生成", className: "muted-text", final: false };
}

function taskRecoveryAction(status = {}) {
  return null;
}

function taskBillingExplanation(status = {}) {
  const action = taskRecoveryAction(status);
  const actionText = action ? `${action.explanation} ` : "";
  return `${actionText}缺图时请重新建立一条任务；系统不会直接补发或自动重试。费用需按所选服务商账单核对。`;
}

function renderTaskHistory(history = false) {
  history = history === true;
  const taskList = history ? document.getElementById("historyTaskList") : els.taskHistory;
  const tasks = history ? (state.historyTasks || []) : state.imagegenTasks;
  if (!taskList) return;
  if (!tasks.length) {
    taskList.className = "task-history empty";
    taskList.textContent = "暂无任务";
    return;
  }
  taskList.className = "task-history";
  const canDeleteTaskRecords = isAdminAccount();
  const search = String(history ? "" : (els.taskSearchInput?.value || "")).trim().toLowerCase();
  const visibleTasks = tasks.filter((task) => {
    if (!search) return true;
    const status = task.status || {};
    const haystack = [
      taskRecordId(task),
      task.task_id,
      ...(task.selected_products || status.products || []),
      ...(task.models || (task.model ? [task.model] : [])),
      ...(task.scenes || status.scenes || []),
    ]
      .join(" ")
      .toLowerCase();
    return haystack.includes(search);
  });
  const rows = visibleTasks
    .map((task) => {
      const packageRef = taskPackageRef(task);
      const status = task.status || {};
      const active = packageRef === state.currentPackagePath ? "active" : "";
      const productCount = (task.selected_products || []).length;
      const modelCount = (task.models || (task.model ? [task.model] : [])).length;
      const total = Number(status.total || 0);
      const done = Number(status.output_exists || 0);
      const imported = Number(status.imported || 0);
      const reviewStats = task.review_stats || {};
      const reviewed = Number(reviewStats.reviewed || 0);
      const approved = Number(reviewStats.approved || 0);
      const retry = Number(reviewStats.needs_regeneration || 0);
      const percent = total > 0 ? Math.round((done / total) * 100) : 0;
      const stateInfo = taskDisplayState(task, status);
      const stateText = stateInfo.label;
      const timing = taskTimingText(task, status);
      const closeHint = taskCloseHint(task, status, stateInfo);
      const completionStats = taskCompletionStatsText(task, status);
      const canStop = task.engine === "ark" && !stateInfo.final && packageRef;
      const recoveryAction = taskRecoveryAction(status);
      const canRecoverTask = task.engine === "ark" && packageRef && recoveryAction && stateInfo.final;
      const taskId = task.task_id || "-";
      const shortId = taskRecordId(task);
      const operatorName = taskRecordAccountText(task);
      return `
        <div class="task-row ${active}" data-task-package="${escapeHtml(packageRef)}">
          <span class="task-id-cell">
            <button type="button" class="task-id-detail" data-task-copy="${escapeHtml(shortId)}" title="点击复制任务编号">${escapeHtml(shortId)}</button>
          </span>
          <span class="task-time-cell">
            <b>创建 ${escapeHtml(formatTaskTime(task.created_at))}</b>
            <small>${escapeHtml(timing)}</small>
            ${completionStats ? `<small>${escapeHtml(completionStats)}</small>` : ""}
          </span>
          <span title="${escapeHtml(operatorName)}">${escapeHtml(operatorName)}<small>${imageProviderLabel(task.provider)}</small></span>
          <span>${productCount}</span>
          <span>${modelCount}</span>
          <span>${(task.scenes || []).length} / 3</span>
          <span class="${escapeHtml(stateInfo.className)}">${escapeHtml(stateText)}</span>
          <span class="task-progress-cell">
            <b>${done} / ${total}</b>
            <i><em style="width:${percent}%"></em></i>
            <small>${escapeHtml(closeHint)}</small>
          </span>
          <span class="task-review-cell">
            <b>导入 ${imported}</b>
            <small>审核 ${reviewed}｜通过 ${approved}｜重出 ${retry}</small>
          </span>
          <div class="task-actions">
            <button type="button" data-task-refresh="${escapeHtml(packageRef)}" title="刷新这条任务的生图进度">刷新任务</button>
            <button type="button" data-task-import="${escapeHtml(packageRef)}" title="把已生成的图片加入输出审核">加入审核</button>
            ${
              canRecoverTask
                ? `<button type="button" class="task-rerun-button" data-task-rerun="${escapeHtml(packageRef)}" title="继续生成这条任务缺失的图片">${escapeHtml(recoveryAction.label)}</button>`
                : ""
            }
            ${
              canStop
                ? `<button type="button" class="task-stop-button" data-task-stop="${escapeHtml(packageRef)}" title="停止这条正在运行的任务">停止任务</button>`
                : ""
            }
            ${
              canDeleteTaskRecords
                ? `<button type="button" class="danger-link" data-task-delete="${escapeHtml(task.task_id || "")}" data-task-package="${escapeHtml(
                    packageRef
                  )}" title="只删除任务记录，保留已生成的图片">删除记录</button>`
                : ""
            }
          </div>
        </div>
      `;
    })
    .join("");
  taskList.innerHTML = `
    <div class="task-close-feedback">
      <strong>任务交给后台后，可以关闭页面。</strong>
      <span>服务器会继续生图；下次打开系统，刷新任务列表，完成后点“加入审核”，再到输出审核里下载图片。正在跑的任务不要点“停止”。</span>
    </div>
    <div class="task-table">
      <div class="task-row task-row-head">
        <span>任务编号</span><span>任务时间</span><span>操作员</span><span>商品数</span><span>模特数</span><span>场景/视角</span><span>状态</span><span>落图</span><span>审核</span><span>操作</span>
      </div>
      ${rows || `<div class="task-search-empty">没有找到编号“${escapeHtml(search)}”对应的任务</div>`}
    </div>
  `;
  taskList.querySelectorAll(".task-row[data-task-package]").forEach((row) => {
    row.addEventListener("click", () => {
      state.currentPackagePath = row.dataset.taskPackage;
      const task = allLoadedTasks().find((item) => taskPackageRef(item) === state.currentPackagePath);
      if (task?.status) renderImagegenBatchStatus(task.status);
      if (task?.task_id) openTaskDetailDialog(task.task_id);
      renderTaskHistory();
    });
  });
  taskList.querySelectorAll("[data-task-copy]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const taskNumber = button.dataset.taskCopy || "";
      copyText(taskNumber);
      if (els.batchSummary) els.batchSummary.textContent = `已复制任务编号：${taskNumber}`;
    });
  });
  taskList.querySelectorAll("[data-task-refresh]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      refreshImagegenTaskStatus(button.dataset.taskRefresh, button).catch(showError);
    });
  });
  taskList.querySelectorAll("[data-task-import]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      importImagegenTaskOutputs(button.dataset.taskImport, button).catch(showError);
    });
  });
  taskList.querySelectorAll("[data-task-stop]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      stopImagegenTask(button.dataset.taskStop, button).catch(showError);
    });
  });
  taskList.querySelectorAll("[data-task-rerun]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      rerunMissingArkTask(button.dataset.taskRerun, button).catch(showError);
    });
  });
  taskList.querySelectorAll("[data-task-delete]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      deleteImagegenTask(button.dataset.taskDelete, button.dataset.taskPackage).catch(showError);
    });
  });
}

function taskCloseHint(task = {}, status = {}, stateInfo = taskDisplayState(task, status)) {
  const total = Number(status.total || 0);
  const done = Number(status.output_exists || 0);
  const pendingImport = Number(status.pending_import || 0);
  const missing = Number(status.missing_outputs || Math.max(0, total - done));
  if (total > 0 && done >= total) {
    return pendingImport > 0 ? "已落图，可重开后加入审核" : "已完成，可重开后下载";
  }
  if (!stateInfo.final && total > 0) {
    return "后台运行中，可关闭页面";
  }
  if (stateInfo.final && missing > 0) {
    return "未完成，请重新建立任务；原记录会保留追查";
  }
  return "提交后会在后台运行";
}

function openTaskDetailDialog(taskId) {
  if (!els.taskDetailDialog || !els.taskDetailBody) return;
  const task = allLoadedTasks().find((item) => String(item.task_id || item.id || "") === String(taskId));
  if (!task) return;
  const packageRef = taskPackageRef(task);
  if (packageRef) state.currentPackagePath = packageRef;
  const status = task.status || {};
  const stateInfo = taskDisplayState(task, status);
  const recoveryAction = taskRecoveryAction(status);
  const detailRows = [
    ["任务编号", taskRecordId(task)],
    ["操作员", taskRecordAccountText(task)],
    ["创建时间", formatFullDateTime(task.created_at || task.started_at || "")],
    ["完成时间", task.completed_at ? formatFullDateTime(task.completed_at) : "-"],
    ["当前状态", stateInfo.label],
    ["后台运行", status.backend_running === true ? "正在运行" : status.backend_running === false ? "没有运行" : "未知"],
    ["API 结果", status.ark_result_exists === true ? "已有结果文件" : status.ark_result_exists === false ? "没有结果文件" : "未知"],
    ["API 提交", `${Number(status.total || taskRecordSubmittedCount(task) || 0)} 张`],
    ["成功落图", `${Number(status.output_exists || taskRecordSuccessOutputCount(task) || 0)} 张`],
    ["未落图", `${Number(status.missing_outputs || taskRecordMissingOutputCount(task) || 0)} 张`],
    ["已导入审核", `${Number(status.imported || 0)} 张`],
    ["待导入审核", `${Number(status.pending_import || 0)} 张`],
    ["可执行动作", recoveryAction ? recoveryAction.label : "暂无需要继续的缺图"],
  ];
  const products = taskDetailList(task.selected_products || status.product_names || []);
  const models = taskDetailList(task.models || (task.model ? [task.model] : status.model_names || []));
  const scenes = taskDetailList(task.scenes || status.scene_names || []);
  const missingItems = Array.isArray(status.missing_items) ? status.missing_items : [];
  const failedItems = Array.isArray(status.failed_items) ? status.failed_items : [];
  els.taskDetailTitle.textContent = `任务详情：${taskRecordId(task)}`;
  els.taskDetailBody.innerHTML = `
    <section class="task-detail-status ${escapeHtml(stateInfo.className)}">
      <b>${escapeHtml(stateInfo.label)}</b>
      <span>${escapeHtml(status.diagnostic_message || "暂无异常说明。")}</span>
      <small>${escapeHtml(taskBillingExplanation(status))}</small>
    </section>
    <section class="task-detail-grid">
      ${detailRows
        .map(([label, value]) => `<div><span>${escapeHtml(label)}</span><b>${escapeHtml(value)}</b></div>`)
        .join("")}
    </section>
    <section class="task-detail-lists">
      <div><span>商品</span><p>${escapeHtml(products || "-")}</p></div>
      <div><span>模特</span><p>${escapeHtml(models || "-")}</p></div>
      <div><span>场景</span><p>${escapeHtml(scenes || "-")}</p></div>
    </section>
    ${renderTaskIssueList("缺图明细", missingItems)}
    ${renderTaskIssueList("失败明细", failedItems)}
  `;
  els.taskDetailDialog.classList.remove("hidden");
  renderTaskHistory();
}

function closeTaskDetailDialog() {
  els.taskDetailDialog?.classList.add("hidden");
}

function taskDetailList(values = []) {
  const items = values
    .map((item) => {
      if (item && typeof item === "object") {
        return String(item.name || item.product_name || item.model_breed || item.model_name || item.scene_name || item.scene_id || "").trim();
      }
      return String(item || "").trim();
    })
    .filter(Boolean);
  if (!items.length) return "";
  return items.slice(0, 12).join("、") + (items.length > 12 ? ` 等 ${items.length} 项` : "");
}

function renderTaskIssueList(title, items = []) {
  if (!items.length) return "";
  const rows = items.slice(0, 20).map((item) => {
    const product = item.product_name || item.product || "-";
    const model = item.model_breed || item.model_name || item.model || "-";
    const scene = item.scene_id || item.scene_name || "-";
    const view = item.view || item.output_view || "-";
    const error = item.error || item.message || "";
    return `<li><span>${escapeHtml(product)}</span><span>${escapeHtml(model)}</span><span>${escapeHtml(scene)}</span><span>${escapeHtml(view)}</span>${error ? `<em>${escapeHtml(error)}</em>` : ""}</li>`;
  });
  return `
    <section class="task-detail-issues">
      <header><b>${escapeHtml(title)}</b><span>${items.length > 20 ? `显示前 20 条，共 ${items.length} 条` : `共 ${items.length} 条`}</span></header>
      <ul>${rows.join("")}</ul>
    </section>
  `;
}

function shortTaskId(taskId) {
  const value = String(taskId || "-");
  if (value.length <= 18) return value;
  return `${value.slice(0, 8)}…${value.slice(-6)}`;
}

function viewImagegenTaskStatus(packagePath) {
  if (!packagePath) return;
  state.currentPackagePath = packagePath;
  const task = allLoadedTasks().find((item) => taskPackageRef(item) === state.currentPackagePath);
  if (task?.status) renderImagegenBatchStatus(task.status);
  renderTaskHistory();
  els.taskHistory?.scrollIntoView({ behavior: "smooth", block: "center" });
  if (els.batchSummary) els.batchSummary.textContent = task?.task_id ? `正在查看任务：${taskRecordId(task)}` : "正在查看当前任务";
}

async function refreshImagegenTaskStatus(packagePath, button) {
  if (!packagePath) return;
  state.currentPackagePath = packagePath;
  button.disabled = true;
  button.textContent = "刷新中";
  try {
    await refreshImagegenBatchStatus();
  } finally {
    button.disabled = false;
    button.textContent = "刷新";
  }
}

async function importImagegenTaskOutputs(packagePath, button) {
  if (!packagePath) return;
  state.currentPackagePath = packagePath;
  button.disabled = true;
  button.textContent = "加入中";
  try {
    await importImagegenBatchOutputs({ packagePath });
  } finally {
    button.disabled = false;
    button.textContent = "加入审核";
  }
}

async function rerunMissingArkTask(packagePath, button) {
  if (!packagePath) return;
  state.currentPackagePath = packagePath;
  const task = allLoadedTasks().find((item) => taskPackageRef(item) === packagePath);
  const action = taskRecoveryAction(task?.status || {});
  const idleLabel = action?.label || "重新建立任务";
  renderTaskHistory();
  button.disabled = true;
  button.textContent = action?.runningLabel || "生成中";
  try {
    await runArkImagegenBatch(packagePath);
    await refreshImagegenTasks({ silent: true });
    startImagegenStatusPolling();
  } finally {
    button.disabled = false;
    button.textContent = idleLabel;
  }
}

async function stopImagegenTask(packagePath, button) {
  if (!packagePath) return;
  state.currentPackagePath = packagePath;
  if (!confirmTaskImpact("停止任务", { includePackagePaths: [packagePath] })) return;
  button.disabled = true;
  button.textContent = "停止中";
  try {
    const payload = await requestJson("/api/imagegen-batch-cancel", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ packageRef: packagePath }),
    });
    const historyTask = (state.historyTasks || []).find((task) => taskPackageRef(task) === state.currentPackagePath);
    if (historyTask && payload.status) historyTask.status = payload.status;
    renderImagegenBatchStatus(payload.status);
    if (els.batchSummary) els.batchSummary.textContent = payload.message || "已请求停止任务。";
    els.summary.textContent = payload.message || "已请求停止任务。";
    els.summary.classList.add("visible");
    await refreshImagegenTasks({ silent: true });
  } finally {
    button.disabled = false;
    button.textContent = "停止";
  }
}

async function deleteImagegenTask(taskId, packagePath) {
  if (!taskId) return;
  if (!confirmTaskImpact(`删除任务记录：${taskId}`, { includeTaskIds: [taskId] })) return;
  if (!window.confirm("删除这个任务记录？不会删除清单、已经生成的图片和审核图。")) return;
  const payload = await requestJson("/api/imagegen-task-delete", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ taskId }),
  });
  updateImagegenTasks(payload.tasks || []);
  if (payload.imagegen_quota) {
    state.imagegenQuota = payload.imagegen_quota;
    renderImagegenQuotaBanner();
  }
  if (packagePath && state.currentPackagePath === packagePath) {
    state.currentPackagePath = taskPackageRef(state.imagegenTasks[0] || {});
    state.imagegenPending = false;
    state.lastImagegenStatus = null;
    if (state.imagegenQuota && state.imagegenQuota.reached) {
      const msg = `当前作品已达上限（${state.imagegenQuota.limit}组），请马上下载之前的作品，然后删除；要出新品请先删掉旧作品。`;
      window.alert(msg);
      renderProductionReadiness(msg, "error");
      return;
    }
    renderImagegenProgress({ total: 0, output_exists: 0, imported: 0, pending_import: 0, missing_outputs: 0 });
    if (els.batchSummary) els.batchSummary.textContent = "已删除任务记录，清单和已生成图片保留。";
  }
  els.summary.textContent = "已删除任务记录，清单和已生成图片保留。";
  els.summary.classList.add("visible");
}

function renderImagegenQuotaBanner() {
  const q = state.imagegenQuota;
  if (!q) return;
  let badge = document.getElementById("imagegenQuotaBadge");
  if (!badge) {
    const anchor = els.imagegenTaskList?.parentElement || els.batchSummary?.parentElement;
    if (!anchor) return;
    badge = document.createElement("div");
    badge.id = "imagegenQuotaBadge";
    badge.style.cssText = "margin:6px 0;padding:6px 10px;border-radius:6px;font-size:12px;border:1px solid #e5e3df;background:#f6f5f4;color:#37352f;";
    anchor.insertBefore(badge, anchor.firstChild);
  }
  const warn = q.reached;
  badge.style.borderColor = warn ? "#cf222e" : "#e5e3df";
  badge.style.background = warn ? "#fff5f5" : "#f6f5f4";
  badge.style.color = warn ? "#cf222e" : "#37352f";
  badge.textContent = warn
    ? `作品空间：${q.count} / ${q.limit} 组（保留${q.retention_days}天）— 已达上限，请马上下载之前的作品然后删除，再出新品`
    : `作品空间：${q.count} / ${q.limit} 组（一过性作品仅保留${q.retention_days}天，超限请先下载后删除）`;
}

function formatTaskTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return `${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")} ${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

function formatFullDateTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")} ${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}:${String(date.getSeconds()).padStart(2, "0")}`;
}

function taskTimingText(task, status) {
  const total = Number(status?.total || 0);
  const done = Number(status?.output_exists || 0);
  if (total > 0 && done >= total) {
    return `完成 ${formatTaskTime(task.completed_at || "")}`;
  }
  if (total <= 0) return "预计完成：等待生成";
  if (done <= 0) return "预计完成：等待首张落图";
  const createdAt = new Date(task.created_at || "");
  const now = new Date();
  if (Number.isNaN(createdAt.getTime()) || now <= createdAt) return "预计完成：计算中";
  const elapsedMs = now.getTime() - createdAt.getTime();
  const totalMs = (elapsedMs / done) * total;
  const estimatedAt = new Date(createdAt.getTime() + totalMs);
  if (Number.isNaN(estimatedAt.getTime()) || estimatedAt <= now) return "预计完成：计算中";
  return `预计完成 ${formatTaskTime(estimatedAt.toISOString())}`;
}

function taskCompletionStatsText(task, status) {
  const total = Number(status?.total || 0);
  const done = Number(status?.output_exists || 0);
  if (total <= 0 || done < total || !task.created_at || !task.completed_at) return "";
  const createdAt = new Date(task.created_at);
  const completedAt = new Date(task.completed_at);
  if (Number.isNaN(createdAt.getTime()) || Number.isNaN(completedAt.getTime()) || completedAt <= createdAt) return `共 ${total} 张`;
  const durationMs = completedAt.getTime() - createdAt.getTime();
  const averageMs = durationMs / total;
  return `共 ${total} 张｜总耗时 ${formatDuration(durationMs)}｜平均每张 ${formatDuration(averageMs)}`;
}

function formatDuration(ms) {
  const totalSeconds = Math.max(0, Math.round(Number(ms || 0) / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  if (hours > 0) return `${hours}小时${minutes}分`;
  if (minutes > 0) return `${minutes}分${seconds ? `${seconds}秒` : ""}`;
  return `${seconds}秒`;
}

function renderImagegenBatchStatus(status) {
  state.lastImagegenStatus = status;
  state.imagegenPending = Number(status.total || 0) > 0 && (Number(status.missing_outputs || 0) > 0 || Number(status.pending_import || 0) > 0);
  const missing = (status.missing_items || [])
    .slice(0, 5)
    .map((item) => `${item.product_name} / ${item.model_breed} / ${item.scene_id} / ${item.view}`)
    .join("；");
  const missingText = missing ? `。缺失项：${missing}${status.missing_items.length > 5 ? " 等" : ""}` : "";
  if (els.batchSummary) els.batchSummary.textContent = `清单状态：共 ${status.total} 张，已落图 ${status.output_exists} 张，未落图 ${status.missing_outputs} 张，已导入审核 ${status.imported} 张。${status.diagnostic_message || ""}${missingText}`;
  renderImagegenProgress(status);
}

function renderImagegenProgress(status) {
  const total = Number(status.total || 0);
  const generated = Number(status.output_exists || 0);
  const imported = Number(status.imported || 0);
  const pendingImport = Number(status.pending_import || 0);
  const missing = Number(status.missing_outputs || Math.max(0, total - generated));
  const percent = total > 0 ? Math.min(100, Math.round((generated / total) * 100)) : 0;
  const title = total > 0 ? `落图进度：${generated}/${total}` : "等待生成任务";
  const task = currentImagegenTask();
  const engine = status.engine || task?.engine || "ark";
  const isArk = engine === "ark";
  const eta =
    total > 0 && missing === 0
      ? pendingImport > 0
        ? "图片已全部落到目标文件夹，可在任务列表栏点“加入审核”。"
        : "图片已全部生成并导入审核，可在输出审核查看。"
        : "AI 生图中；如果返回中断，系统不会自动重发。请保留原任务记录，15 分钟后重新建立任务。";
  if (els.imagegenProgressTitle) els.imagegenProgressTitle.textContent = title;
  if (els.imagegenProgressPercent) els.imagegenProgressPercent.textContent = `${percent}%`;
  if (els.imagegenProgressFill) els.imagegenProgressFill.style.width = `${percent}%`;
  if (els.imagegenProgressStats) {
    els.imagegenProgressStats.textContent = total
      ? `已落图 ${generated} 张，已导入 ${imported} 张，待导入 ${pendingImport} 张，未落图 ${missing} 张`
      : "还没有生成任务";
  }
  if (els.imagegenProgressEta) els.imagegenProgressEta.textContent = eta;
  renderProductionReadiness(
    total > 0 && missing === 0
      ? "图片已全部落到目标文件夹。下一步：在任务列表栏点“加入审核”，再到“输出审核”看缩略图。"
      : total > 0
        ? "AI 生图任务已生成。页面会自动刷新落图数量；返回异常时不会自动重发。"
        : ""
  );
}

function currentImagegenTask() {
  return allLoadedTasks().find((item) => item.package_path === state.currentPackagePath) || null;
}

function runningTaskSummaries(options = {}) {
  const includeTaskIds = new Set(options.includeTaskIds || []);
  const includePackagePaths = new Set(options.includePackagePaths || []);
  return (state.imagegenTasks || [])
    .filter((task) => {
      const status = task.status || {};
      const total = Number(status.total || 0);
      const missing = Number(status.missing_outputs || 0);
      const pendingImport = Number(status.pending_import || 0);
      const generated = Number(status.output_exists || 0);
      const unfinished = missing + pendingImport;
      if (!total || unfinished <= 0) return false;
      if (includeTaskIds.size) return includeTaskIds.has(task.task_id);
      if (includePackagePaths.size) return includePackagePaths.has(task.package_path);
      if (generated > 0 || pendingImport > 0) return true;
      return task.package_path === state.currentPackagePath;
    })
    .map((task) => {
      const status = task.status || {};
      const total = Number(status.total || 0);
      const generated = Number(status.output_exists || 0);
      const imported = Number(status.imported || 0);
      const pendingImport = Number(status.pending_import || 0);
      const missing = Number(status.missing_outputs || Math.max(0, total - generated));
      const unfinished = missing + pendingImport;
      const products = (task.selected_products || status.products || []).join("、") || "-";
      const scenes = (task.scenes || status.scenes || []).join("、") || "-";
      return [
        `任务：${taskRecordId(task)}`,
        `模型：${displayGenerationModel(task.generation_model, task.engine)}`,
        `商品：${products}`,
        `场景：${scenes}`,
        `数量：${total}`,
        `已成功：${generated}`,
        `已导入审核：${imported}`,
        `未完成：${unfinished}（未落图 ${missing}，待导入 ${pendingImport}）`,
      ].join("\n");
    });
}

function confirmTaskImpact(actionLabel, options = {}) {
  const summaries = runningTaskSummaries(options);
  if (!summaries.length) return true;
  const message = [
    `操作会影响进行中的任务：${actionLabel}`,
    "",
    summaries.join("\n\n"),
    "",
    "确认继续操作吗？",
  ].join("\n");
  return window.confirm(message);
}

function renderImagegenError(error) {
  const billingMessage = billingErrorMessage(error);
  if (els.imagegenProgressTitle) els.imagegenProgressTitle.textContent = "任务未创建";
  if (els.imagegenProgressPercent) els.imagegenProgressPercent.textContent = "0%";
  if (els.imagegenProgressFill) els.imagegenProgressFill.style.width = "0%";
  if (els.imagegenProgressStats) els.imagegenProgressStats.textContent = "出图准备失败";
  if (els.imagegenProgressEta) els.imagegenProgressEta.textContent = billingMessage || `错误：${error.message || error}`;
  renderProductionReadiness(billingMessage || `出图准备失败：${error.message || error}`);
}

function billingErrorMessage(error) {
  const payload = error?.payload || {};
  const errorText = `${payload.error || error?.message || ""}`.toLowerCase();
  if (error?.status !== 402 && !errorText.includes("insufficient balance")) return "";
  const estimatedImages = payload.estimated_image_count ?? estimatedImageCount();
  return `任务记录异常：预计张数 ${estimatedImages}。当前版本只记录出图数量，请刷新后重试。`;
}

function billingReadinessIssue(estimatedImages = estimatedImageCount()) {
  return null;
}

function selectedCompleteProductNames() {
  return selectedCompleteProducts().map((product) => product.name);
}

function selectedCompleteProducts() {
  return state.products.filter((product) => product.complete && state.selectedProducts.has(productSelectionKey(product)));
}

function estimatedImageCount() {
  const selectedProductCount = selectedCompleteProductNames().length;
  return selectedProductCount * Math.max(state.selectedModels.size, 0) * Math.max(state.selectedScenes.size, 0) * selectedOutputViews().length;
}

function imagegenReadinessIssue() {
  const selectedProductCount = selectedCompleteProductNames().length;
  const selectedModels = selectedModelItems();
  if (!state.productRoot || state.products.length === 0) return { message: "请先上传原图文件夹", target: els.uploadProductFolderButton || els.productRoot };
  if (!selectedProductCount) return { message: "请先勾选素材识别成功的产品", target: els.products };
  if (!state.selectedModels.size) return { message: "请先选择宠物模特", target: els.openModelPicker || els.models };
  if (selectedModels.some((model) => !model.preset)) return { message: "请先升级模特五视图", target: els.openModelPicker || els.models };
  if (!state.selectedScenes.size) return { message: "请先选择出图场景", target: els.scenes };
  if (!selectedOutputViews().length) return { message: "请选择至少一个出图角度", target: els.outputViewInputs?.[0] || els.arkAspectRatio };
  const billingIssue = billingReadinessIssue();
  if (billingIssue) return billingIssue;
  return null;
}

function validateImagegenReadiness(showMessage = false) {
  const issue = imagegenReadinessIssue();
  if (!issue) return true;
  if (showMessage) {
    const message = `AI 生图未开始：${issue.message}`;
    els.summary.textContent = message;
    els.summary.classList.add("visible");
    if (els.batchSummary) els.batchSummary.textContent = message;
    renderImagegenError(new Error(issue.message));
    highlightImagegenTarget(issue.target);
  }
  return false;
}

function highlightImagegenTarget(target) {
  if (!target) return;
  const element = target.closest?.(".panel, .imagegen-controls, .scene-grid, .model-strip") || target;
  element.classList.add("needs-attention");
  element.scrollIntoView({ behavior: "smooth", block: "center" });
  window.setTimeout(() => element.classList.remove("needs-attention"), 2200);
}

function renderProductionReadiness(message) {
  if (message) {
    if (els.productionNextStep) els.productionNextStep.textContent = message;
    return;
  }
  const productCount = state.products.length;
  const selectedProductCount = selectedCompleteProductNames().length;
  const sceneCount = state.selectedScenes.size;
  const modelCount = state.selectedModels.size;
  if (!state.productRoot) {
    if (els.productionNextStep) els.productionNextStep.textContent = "流程：选择目录读取图片素材 → 选择模特 → 选择场景 → 生成图片 → 刷新任务 → 筛选审核 → 导出合格图片，不合格重出。";
    return;
  }
  if (!productCount) {
    if (els.productionNextStep) els.productionNextStep.textContent = `当前：未识别产品，已选 ${modelCount} 个模特，已选 ${sceneCount} 个场景。下一步：扫描产品根目录。`;
    return;
  }
  if (!modelCount) {
    if (els.productionNextStep) els.productionNextStep.textContent = `当前：已识别 ${productCount} 个产品，未选择模特。下一步：选择宠物模特。`;
    return;
  }
  if (!sceneCount) {
    if (els.productionNextStep) els.productionNextStep.textContent = `当前：已识别 ${productCount} 个产品，已选 ${modelCount} 个模特，未选择场景。下一步：选择出图场景。`;
    return;
  }
  if (!selectedProductCount) {
    if (els.productionNextStep) els.productionNextStep.textContent = `当前：已识别 ${productCount} 个产品，但未勾选待出图产品。`;
    return;
  }
  const billingIssue = billingReadinessIssue();
  if (billingIssue) {
    if (els.productionNextStep) els.productionNextStep.textContent = billingIssue.message;
    return;
  }
  if (els.productionNextStep) els.productionNextStep.textContent = `已准备好：勾选 ${selectedProductCount}/${productCount} 个产品，${modelCount} 个模特 × ${sceneCount} 个场景并线出图。下一步：点“AI 生图”。`;
}

function updateImagegenPrimaryButton() {
  if (!els.exportBatchImagegenButton) return;
  const issue = imagegenReadinessIssue();
  els.exportBatchImagegenButton.textContent = "开始出图";
  els.exportBatchImagegenButton.classList.toggle("needs-input", Boolean(issue));
}

async function auditOutputs() {
  els.auditButton.disabled = true;
  els.reviewSummary.textContent = "正在刷新审核列表...";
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
    const total = Number(payload.review?.summary?.total || 0);
    els.reviewSummary.textContent = total ? `审核列表已刷新：${total} 张` : "没有可审核图片，请先生成并导入审核";
  } finally {
    els.auditButton.disabled = false;
  }
}

async function setReviewStatus(jobId, status, noteOverride = "", options = {}) {
  const typedNote = noteOverride || reviewNoteValue(jobId);
  const defaultNote = status === "approved" ? "人工确认合格" : status === "revision" ? "人工标记不通过" : "人工要求重出";
  const note = typedNote || defaultNote;
  setReviewActionBusy(jobId, true, status === "approved" ? "通过中..." : "加入重出...");
  try {
    const payload = await requestJson("/api/review-status", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jobId, status, note }),
    });
    updateReview(payload.review);
    els.reviewSummary.textContent = status === "approved" ? "已通过，审核清单已更新" : "已标记重出，审核清单已更新";
  } finally {
    setReviewActionBusy(jobId, false);
  }
}

async function toggleQualityIssue(jobId, qualityIssue, wasActive = false) {
  const label = qualityIssueLabel(qualityIssue);
  const typedNote = reviewNoteValue(jobId);
  setReviewActionBusy(jobId, true, "保存中...");
  try {
    let payload = await requestJson("/api/review-quality", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jobId, qualityIssue, note: typedNote || `人工质检：${label}` }),
    });
    if (!wasActive) {
      payload = await requestJson("/api/review-status", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ jobId, status: "regenerate", note: typedNote || `有问题需重出：${label}` }),
      });
    }
    updateReview(payload.review);
    els.reviewSummary.textContent = wasActive ? "已取消问题标记" : `已标记“${label}”，并加入重出`;
  } finally {
    setReviewActionBusy(jobId, false);
  }
}

function openReviewIssueDialog(jobId) {
  const item = (state.review?.items || []).find((candidate) => String(candidate.job_id || "") === String(jobId));
  if (!item || !els.reviewIssueDialog) return;
  state.reviewIssueDialogItem = item;
  const modelName = item.model_label || item.model_id || item.model_breed || "-";
  const taskId = item.generation_task_id || item.task_id || "";
  const taskTime = formatTaskTime(item.generation_task_created_at || item.created_at || "");
  const engine = item.generation_engine || "pipeline";
  const invocation = reviewInvocationInfo(item);
  const qualityIssues = item.quality_issues || [];
  const issues = (item.issues || []).join(", ") || "-";
  const title = `${item.product_name || "-"} / ${modelName} / ${item.scene_id || "-"} / ${reviewViewLabel(item.view || "")}`;
  const outputUrl = item.output_url || (item.output_path ? `/media?path=${encodeURIComponent(item.output_path)}` : "");
  if (els.reviewIssueDialogImage) {
    els.reviewIssueDialogImage.src = outputUrl;
    els.reviewIssueDialogImage.alt = title;
  }
  if (els.reviewIssueDialogTitle) els.reviewIssueDialogTitle.textContent = "审核详情 / 标记问题";
  if (els.reviewIssueDialogMeta) els.reviewIssueDialogMeta.textContent = title;
  if (els.reviewIssueDialogInfo) {
    els.reviewIssueDialogInfo.innerHTML = [
      ["商品", item.product_name || "-"],
      ["尺寸", imageSizeLabel(item)],
      ["模特", modelName],
      ["场景", item.scene_id || "-"],
      ["视角", reviewViewLabel(item.view || "")],
      ["状态", reviewStatusLabel(item.review_status || "")],
      ["出图时间", taskTime || "-"],
      ["任务编号", taskId ? displayTaskId(taskId) : "-"],
      ["生成方式", isOpenAIProvider(item.generation_provider) ? imageProviderLabel(item.generation_provider) : item.generation_provider === "ark" ? "豆包" : displayEngineName(engine)],
      ["调用模型", invocation.model],
      ["调用人", invocation.operator],
      ["问题点", qualityIssues.length ? qualityIssues.map(qualityIssueLabel).join(" / ") : "未标记"],
      ["系统提示", issues],
    ]
      .map(([label, value]) => `<span title="${escapeHtml(`${label}：${value}`)}"><b>${escapeHtml(label)}</b>${escapeHtml(value)}</span>`)
      .join("");
  }
  if (els.reviewIssueDialogNote) els.reviewIssueDialogNote.value = item.review_note || reviewNoteValue(item.job_id);
  if (els.reviewIssueDialogOptions) {
    const selected = new Set(item.quality_issues || []);
    els.reviewIssueDialogOptions.innerHTML = [
      renderReviewIssueCheckboxGroup("问题类型", REVIEW_ISSUE_TYPES, selected),
      renderReviewIssueCheckboxGroup("问题位置", REVIEW_ISSUE_LOCATIONS, selected),
    ].join("");
  }
  if (els.reviewIssueDialogStatus) els.reviewIssueDialogStatus.textContent = "可多选问题类型和问题位置";
  [els.reviewDialogApprove, els.reviewDialogRegenerate].forEach((button) => {
    if (button) button.dataset.jobId = item.job_id;
  });
  els.reviewIssueDialog.classList.remove("hidden");
}

function renderReviewIssueCheckboxGroup(title, items, selected) {
  return `
    <fieldset>
      <legend>${escapeHtml(title)}</legend>
      <div class="review-issue-checkbox-grid">
        ${items
          .map(
            ([value, label]) => `
              <label>
                <input type="checkbox" value="${escapeHtml(value)}" ${selected.has(value) ? "checked" : ""} />
                <span>${escapeHtml(label)}</span>
              </label>
            `
          )
          .join("")}
      </div>
    </fieldset>
  `;
}

function closeReviewIssueDialog() {
  state.reviewIssueDialogItem = null;
  els.reviewIssueDialog?.classList.add("hidden");
}

async function markReviewIssueDialogForRegenerate() {
  const item = state.reviewIssueDialogItem;
  if (!item) return;
  const qualityIssues = [...els.reviewIssueDialogOptions.querySelectorAll('input[type="checkbox"]:checked')].map((input) => input.value);
  const note = els.reviewIssueDialogNote?.value.trim() || (
    qualityIssues.length ? `人工标记问题：${qualityIssues.map(qualityIssueLabel).join("、")}` : "人工要求重出"
  );
  els.reviewDialogRegenerate.disabled = true;
  els.reviewIssueDialogStatus.textContent = qualityIssues.length ? "正在保存问题并标记重出..." : "正在标记重出...";
  els.reviewIssueDialogStatus.classList.remove("error");
  try {
    const payload = qualityIssues.length
      ? await requestJson("/api/review-quality-bulk", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ jobId: item.job_id, qualityIssues, note }),
        })
      : await requestJson("/api/review-status", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ jobId: item.job_id, status: "regenerate", note }),
        });
    updateReview(payload.review);
    els.reviewSummary.textContent = qualityIssues.length ? "已标记问题并加入重出，整改 Prompt 会使用这些问题点" : "已标记重出，审核清单已更新";
    closeReviewIssueDialog();
  } finally {
    els.reviewDialogRegenerate.disabled = false;
  }
}

async function approveReviewDialog() {
  const item = state.reviewIssueDialogItem;
  if (!item) return;
  const note = els.reviewIssueDialogNote?.value.trim() || "人工确认合格";
  await setReviewStatus(item.job_id, "approved", note);
  closeReviewIssueDialog();
}

async function regenerateReviewDialog() {
  await markReviewIssueDialogForRegenerate();
}

async function deleteAllReviewItems() {
  if (!confirmTaskImpact("清空审核列表")) return;
  if (!window.confirm("只清空当前账号可见的审核列表，不会删除文件夹里的图片。确定清空吗？")) return;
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

function confirmDeleteSelectedReviewImages(items) {
  const count = items.length;
  if (
    !els.reviewDeleteConfirmDialog ||
    !els.reviewDeleteConfirmBody ||
    !els.reviewDeleteConfirmAck ||
    !els.submitReviewDeleteConfirm ||
    !els.cancelReviewDeleteConfirm
  ) {
    return Promise.resolve(
      window.confirm(`【危险操作·不是下载】确定永久删除选中的 ${count} 张审核图片吗？这会删除服务器上的成品图片文件，且无法恢复。`)
        ? "delete"
        : "cancel"
    );
  }
  const products = [...new Set(items.map((item) => String(item.product_name || "未命名商品").trim()).filter(Boolean))];
  const productSummary =
    products.length <= 3 ? products.join("、") : `${products.slice(0, 3).join("、")} 等 ${products.length} 款商品`;
  const previewItems = items.slice(0, 6);
  const extraCount = Math.max(0, count - previewItems.length);
  const thumbsHtml = previewItems
    .map((item) => {
      const rawUrl = item.output_url || (item.output_path ? `/media?path=${encodeURIComponent(item.output_path)}` : "");
      const thumbUrl = rawUrl ? listPreviewUrl(rawUrl) : "";
      const label = `${item.product_name || "未命名"} · ${reviewViewLabel(item.view || "")}`;
      return thumbUrl
        ? `<span class="review-delete-thumb" title="${escapeHtml(label)}"><img src="${escapeHtml(thumbUrl)}" alt="${escapeHtml(label)}" loading="lazy" decoding="async" /></span>`
        : `<span class="review-delete-thumb empty" title="${escapeHtml(label)}">无图</span>`;
    })
    .join("");
  const extraHtml = extraCount > 0 ? `<span class="review-delete-thumb more">+${extraCount} 张</span>` : "";

  if (els.reviewDeleteConfirmTitle) {
    els.reviewDeleteConfirmTitle.textContent = `确定删除选中的 ${count} 张图片吗？`;
  }
  els.reviewDeleteConfirmBody.innerHTML = `
    <div class="review-delete-meta">
      <div><span>即将移入回收站</span><strong class="review-delete-count">共 ${count} 张图片（保留 ${state.reviewTrashRetentionHours || 36} 小时）</strong></div>
      <div><span>涉及商品</span><strong>${escapeHtml(productSummary || "-")}</strong></div>
    </div>
    <div class="review-delete-thumb-strip">${thumbsHtml}${extraHtml}</div>
  `;
  els.reviewDeleteConfirmAck.checked = false;
  if (els.reviewDeleteConfirmAckText) {
    els.reviewDeleteConfirmAckText.textContent = `我确认这不是下载操作，同意删除这 ${count} 张图片`;
  }
  els.submitReviewDeleteConfirm.disabled = true;
  els.submitReviewDeleteConfirm.textContent = `确认删除（${count} 张）`;
  const downloadableCount = items.filter((item) => item.output_url || item.output_path).length;
  if (els.switchToDownloadFromDelete) {
    els.switchToDownloadFromDelete.hidden = downloadableCount <= 0;
    els.switchToDownloadFromDelete.textContent = `改为下载选中图片（${downloadableCount}）`;
  }
  els.reviewDeleteConfirmDialog.classList.remove("hidden");
  setTimeout(() => els.cancelReviewDeleteConfirm?.focus(), 0);

  return new Promise((resolve) => {
    const cleanupAndResolve = (action) => {
      els.reviewDeleteConfirmDialog.classList.add("hidden");
      els.reviewDeleteConfirmAck.onchange = null;
      els.submitReviewDeleteConfirm.onclick = null;
      els.cancelReviewDeleteConfirm.onclick = null;
      if (els.switchToDownloadFromDelete) els.switchToDownloadFromDelete.onclick = null;
      els.reviewDeleteConfirmDialog.onclick = null;
      document.removeEventListener("keydown", onKeyDown, true);
      resolve(action);
    };
    const onKeyDown = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        cleanupAndResolve("cancel");
      }
    };
    els.reviewDeleteConfirmAck.onchange = () => {
      els.submitReviewDeleteConfirm.disabled = !els.reviewDeleteConfirmAck.checked;
    };
    els.cancelReviewDeleteConfirm.onclick = () => cleanupAndResolve("cancel");
    if (els.switchToDownloadFromDelete) {
      els.switchToDownloadFromDelete.onclick = () => cleanupAndResolve("download");
    }
    els.submitReviewDeleteConfirm.onclick = () => {
      if (!els.reviewDeleteConfirmAck.checked) return;
      cleanupAndResolve("delete");
    };
    els.reviewDeleteConfirmDialog.onclick = (event) => {
      if (event.target === els.reviewDeleteConfirmDialog) cleanupAndResolve("cancel");
    };
    document.addEventListener("keydown", onKeyDown, true);
  });
}

async function deleteSelectedReviewImages() {
  const items = selectedReviewItems();
  const jobIds = items.map((item) => String(item.job_id || "")).filter(Boolean);
  if (!jobIds.length) {
    els.reviewSummary.textContent = "请先选择要删除的图片。";
    return;
  }
  const decision = await confirmDeleteSelectedReviewImages(items);
  if (decision === "download") {
    await downloadSelectedReviewImages();
    return;
  }
  if (decision !== "delete") return;
  if (els.deleteSelectedReviewButton) {
    els.deleteSelectedReviewButton.disabled = true;
    els.deleteSelectedReviewButton.textContent = "删除中...";
  }
  try {
    const payload = await requestJson("/api/review-delete-files", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jobIds }),
    });
    state.selectedReviewJobIds.clear();
    state.selectedRegenerateJobIds.clear();
    updateReview(payload.review);
    if (payload.trash_count !== undefined) {
      updateReviewTrashCount(payload.trash_count, payload.retention_hours);
    }
    await refreshReviewAssetSummary().catch(() => {});
    const deletedWithoutDownload = Number(payload.deleted_without_download_count || 0);
    const retentionHours = Number(payload.retention_hours || state.reviewTrashRetentionHours || 36);
    els.reviewSummary.textContent = deletedWithoutDownload
      ? `已将选中的 ${payload.deleted_count || jobIds.length} 张图片移入回收站（保留 ${retentionHours} 小时，其中未下载 ${deletedWithoutDownload} 张），误删可在「回收站」找回。`
      : `已将选中的 ${payload.deleted_count || jobIds.length} 张图片移入回收站（保留 ${retentionHours} 小时），误删可在「回收站」找回。`;
  } finally {
    renderRegenerateSelectionControls();
  }
}

function updateReviewTrashCount(count, retentionHours) {
  const safeCount = Math.max(0, Number(count || 0));
  state.reviewTrashCount = safeCount;
  if (retentionHours) state.reviewTrashRetentionHours = Number(retentionHours) || 36;
  if (!els.openReviewTrashButton) return;
  els.openReviewTrashButton.textContent = safeCount > 0 ? `回收站（${safeCount}）` : "回收站";
  els.openReviewTrashButton.classList.toggle("has-items", safeCount > 0);
}

function formatTrashRemaining(remainingSeconds) {
  const sec = Math.max(0, Number(remainingSeconds || 0));
  const hours = Math.floor(sec / 3600);
  const mins = Math.floor((sec % 3600) / 60);
  if (hours >= 1) return `剩余 ${hours} 小时 ${mins} 分`;
  if (mins >= 1) return `剩余 ${mins} 分钟`;
  return "即将到期";
}

function renderReviewTrashControls() {
  const total = state.reviewTrashItems.length;
  const selectedCount = state.selectedReviewTrashIds.size;
  if (els.selectAllReviewTrashButton) {
    els.selectAllReviewTrashButton.disabled = total <= 0;
    els.selectAllReviewTrashButton.textContent = total > 0 ? `全选（${total}）` : "全选";
  }
  if (els.clearReviewTrashSelectionButton) {
    els.clearReviewTrashSelectionButton.disabled = selectedCount <= 0;
  }
  if (els.restoreSelectedReviewTrashButton) {
    els.restoreSelectedReviewTrashButton.disabled = selectedCount <= 0;
    els.restoreSelectedReviewTrashButton.textContent = selectedCount > 0 ? `恢复选中图片（${selectedCount}）` : "恢复选中图片";
  }
}

function renderReviewTrashList() {
  if (!els.reviewTrashList) return;
  const items = state.reviewTrashItems || [];
  const validIds = new Set(items.map((item) => String(item.trash_id || "")));
  [...state.selectedReviewTrashIds].forEach((id) => {
    if (!validIds.has(String(id))) state.selectedReviewTrashIds.delete(id);
  });
  renderReviewTrashControls();
  if (!items.length) {
    els.reviewTrashList.innerHTML = `<div class="review-trash-empty">回收站是空的（最近 ${state.reviewTrashRetentionHours || 36} 小时内没有可恢复的已删除图片）</div>`;
    if (els.reviewTrashStatus) {
      els.reviewTrashStatus.textContent = `保留 ${state.reviewTrashRetentionHours || 36} 小时，到期自动永久清理`;
    }
    return;
  }
  if (els.reviewTrashStatus) {
    els.reviewTrashStatus.textContent = `共 ${items.length} 张可恢复（超时自动永久清理）`;
  }
  els.reviewTrashList.innerHTML = items
    .map((item) => {
      const trashId = String(item.trash_id || "");
      const checked = state.selectedReviewTrashIds.has(trashId);
      const title = `${item.product_name || "未命名商品"} · ${reviewViewLabel(item.view || "")}`;
      const meta = [item.model_label || item.model_breed || "", item.scene_id || ""].filter(Boolean).join(" / ");
      const remaining = formatTrashRemaining(item.remaining_seconds);
      const expiringSoon = Number(item.remaining_seconds || 0) < 6 * 3600;
      const deletedText = formatTaskTime(item.deleted_at || "");
      const operatorTag = item.operator_username ? `<span class="review-trash-op">操作员：${escapeHtml(item.operator_username)}</span>` : "";
      const undownloadedTag = item.downloaded_before_delete ? "" : `<span class="review-trash-warn">删前未下载</span>`;
      return `
        <article class="review-trash-card ${checked ? "selected" : ""}" data-trash-card="${escapeHtml(trashId)}">
          <label class="review-trash-check">
            <input type="checkbox" data-trash-select="${escapeHtml(trashId)}" ${checked ? "checked" : ""} />
            <span>选择</span>
          </label>
          <button type="button" class="review-trash-thumb" data-trash-preview="${escapeHtml(item.image_url || "")}" data-trash-title="${escapeHtml(title)}" aria-label="放大查看">
            <img src="${escapeHtml(item.preview_url || item.image_url || "")}" alt="${escapeHtml(title)}" loading="lazy" decoding="async" />
          </button>
          <div class="review-trash-info">
            <strong title="${escapeHtml(title)}">${escapeHtml(title)}</strong>
            <span class="review-trash-meta" title="${escapeHtml(meta)}">${escapeHtml(meta || "-")}</span>
            <div class="review-trash-tags">
              <span class="review-trash-remain ${expiringSoon ? "soon" : ""}">${escapeHtml(remaining)}</span>
              ${undownloadedTag}
            </div>
            <div class="review-trash-foot">
              <span>删除于 ${escapeHtml(deletedText || item.deleted_at || "-")}</span>
              ${operatorTag}
            </div>
            <button type="button" class="primary small review-trash-restore-one" data-trash-restore="${escapeHtml(trashId)}">恢复到审核</button>
          </div>
        </article>
      `;
    })
    .join("");

  els.reviewTrashList.querySelectorAll("[data-trash-select]").forEach((input) => {
    input.addEventListener("change", () => {
      const id = String(input.dataset.trashSelect || "");
      if (!id) return;
      if (input.checked) state.selectedReviewTrashIds.add(id);
      else state.selectedReviewTrashIds.delete(id);
      input.closest(".review-trash-card")?.classList.toggle("selected", input.checked);
      renderReviewTrashControls();
    });
  });
  els.reviewTrashList.querySelectorAll("[data-trash-preview]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openLightbox(btn.dataset.trashPreview || "", btn.dataset.trashTitle || "");
    });
  });
  els.reviewTrashList.querySelectorAll("[data-trash-restore]").forEach((btn) => {
    btn.addEventListener("click", () => {
      restoreReviewTrashItems([String(btn.dataset.trashRestore || "")]).catch(showError);
    });
  });
}

async function openReviewTrashDialog() {
  if (!els.reviewTrashDialog) return;
  state.selectedReviewTrashIds.clear();
  els.reviewTrashDialog.classList.remove("hidden");
  if (els.reviewTrashStatus) els.reviewTrashStatus.textContent = "正在读取回收站...";
  if (els.reviewTrashList) els.reviewTrashList.innerHTML = "";
  const payload = await requestJson("/api/review-trash");
  state.reviewTrashItems = Array.isArray(payload.items) ? payload.items : [];
  updateReviewTrashCount(payload.count ?? state.reviewTrashItems.length, payload.retention_hours);
  renderReviewTrashList();
}

function closeReviewTrashDialog() {
  if (!els.reviewTrashDialog) return;
  els.reviewTrashDialog.classList.add("hidden");
}

async function restoreReviewTrashItems(trashIds) {
  const ids = (trashIds || []).map((id) => String(id || "").trim()).filter(Boolean);
  if (!ids.length) return;
  if (els.restoreSelectedReviewTrashButton) {
    els.restoreSelectedReviewTrashButton.disabled = true;
    els.restoreSelectedReviewTrashButton.textContent = "恢复中...";
  }
  if (els.reviewTrashStatus) els.reviewTrashStatus.textContent = `正在恢复 ${ids.length} 张图片...`;
  try {
    const payload = await requestJson("/api/review-trash-restore", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ trashIds: ids }),
    });
    ids.forEach((id) => state.selectedReviewTrashIds.delete(id));
    if (payload.review) updateReview(payload.review);
    const trash = payload.trash || {};
    state.reviewTrashItems = Array.isArray(trash.items) ? trash.items : [];
    updateReviewTrashCount(payload.trash_count ?? state.reviewTrashItems.length, trash.retention_hours);
    renderReviewTrashList();
    const restoredCount = Number(payload.restored_count || 0);
    const missingCount = Number(payload.missing_count || 0);
    const message = missingCount
      ? `已恢复 ${restoredCount} 张图片回「出图审核」，另有 ${missingCount} 张已过期或不存在。`
      : `已恢复 ${restoredCount} 张图片回「出图审核」，可直接查看和下载。`;
    if (els.reviewTrashStatus) els.reviewTrashStatus.textContent = message;
    if (els.reviewSummary) els.reviewSummary.textContent = message;
  } finally {
    renderReviewTrashControls();
  }
}

async function exportReviewCsv() {
  if (!els.exportReviewCsvButton) return;
  els.exportReviewCsvButton.disabled = true;
  els.reviewSummary.textContent = "正在导出审核记录...";
  try {
    const payload = await requestJson("/api/export-review-csv", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({}),
    });
    updateReview(payload.review);
    els.reviewSummary.textContent = "审核记录已导出，可在新窗口下载查看";
    if (payload.csv_url) window.open(payload.csv_url, "_blank", "noopener");
  } finally {
    els.exportReviewCsvButton.disabled = false;
  }
}

function regenerateCandidateItems(items = filteredReviewItems(state.review?.items || [])) {
  return items.filter((item) => item.review_status === "needs_regeneration" || item.review_status === "revision_requested");
}

function pruneRegenerateSelection() {
  const validJobIds = new Set(regenerateCandidateItems(state.review?.items || []).map((item) => String(item.job_id || "")));
  [...state.selectedRegenerateJobIds].forEach((jobId) => {
    if (!validJobIds.has(String(jobId))) state.selectedRegenerateJobIds.delete(jobId);
  });
}

function pruneReviewSelection() {
  const validJobIds = new Set((state.review?.items || []).map((item) => String(item.job_id || "")));
  [...state.selectedReviewJobIds].forEach((jobId) => {
    if (!validJobIds.has(String(jobId))) state.selectedReviewJobIds.delete(jobId);
  });
}

function selectedReviewItems() {
  const selected = new Set([...state.selectedReviewJobIds].map(String));
  return (state.review?.items || []).filter((item) => selected.has(String(item.job_id || "")));
}

function renderRegenerateSelectionControls() {
  const selectedCandidates = selectedReviewItems().filter(
    (item) => item.review_status === "needs_regeneration" || item.review_status === "revision_requested"
  );
  const selectedCount = new Set([...state.selectedRegenerateJobIds, ...selectedCandidates.map((item) => String(item.job_id || ""))]).size;
  const selectedReviewCount = state.selectedReviewJobIds.size;
  const visibleCandidateCount = regenerateCandidateItems().length;
  const currentPageCount = currentReviewPageItems().filter((item) => item.job_id).length;
  if (els.selectCurrentReviewPageButton) {
    els.selectCurrentReviewPageButton.disabled = currentPageCount <= 0;
    els.selectCurrentReviewPageButton.textContent = currentPageCount ? `本页全选（${currentPageCount}）` : "本页全选";
  }
  if (els.regenerateButton) {
    els.regenerateButton.textContent = selectedCount ? `生成选中重出任务（${selectedCount}）` : "生成选中重出任务";
    els.regenerateButton.disabled = !selectedCount;
    els.regenerateButton.title = !selectedCount && selectedReviewCount
      ? "当前勾选的图片尚未标记“重出”，请先点卡片上的“重出”后再生成重出任务"
      : "";
  }
  const batchApproveCount = selectedReviewItems().filter((item) => item.job_id && item.review_status !== "approved").length;
  if (els.batchApproveReviewButton) {
    els.batchApproveReviewButton.disabled = !batchApproveCount;
    els.batchApproveReviewButton.textContent = batchApproveCount ? `通过选中（${batchApproveCount}）` : "通过选中";
    els.batchApproveReviewButton.title = batchApproveCount ? "批量将当前勾选且未通过的图片标记为已通过" : "请先勾选待通过的图片";
  }
  if (els.selectAllRegenerateButton) {
    els.selectAllRegenerateButton.disabled = !visibleCandidateCount;
    els.selectAllRegenerateButton.textContent = visibleCandidateCount ? `全选重出（${visibleCandidateCount}）` : "全选重出";
  }
  if (els.clearRegenerateSelectionButton) {
    els.clearRegenerateSelectionButton.disabled = !selectedReviewCount && !state.selectedRegenerateJobIds.size;
    els.clearRegenerateSelectionButton.textContent = selectedReviewCount ? `清空选择（${selectedReviewCount}）` : "清空选择";
  }
  if (els.deleteSelectedReviewButton) {
    els.deleteSelectedReviewButton.disabled = !selectedReviewCount;
    els.deleteSelectedReviewButton.textContent = selectedReviewCount ? `删除选中图片（${selectedReviewCount}）` : "删除选中图片";
  }
}

function selectVisibleRegenerateItems() {
  regenerateCandidateItems().forEach((item) => {
    if (item.job_id) state.selectedRegenerateJobIds.add(String(item.job_id));
  });
  renderReviewQueue();
}

function selectCurrentReviewPageItems() {
  const pageItems = currentReviewPageItems();
  pageItems.forEach((item) => {
    if (item.job_id) state.selectedReviewJobIds.add(String(item.job_id));
  });
  renderReviewQueue();
}

function clearRegenerateSelection() {
  state.selectedRegenerateJobIds.clear();
  state.selectedReviewJobIds.clear();
  renderReviewQueue();
}

async function batchApproveReviewItems() {
  const targetIds = selectedReviewItems()
    .filter((item) => item.job_id && item.review_status !== "approved")
    .map((item) => String(item.job_id || ""))
    .filter(Boolean);
  if (!targetIds.length) {
    els.reviewSummary.textContent = "请先勾选尚未通过的审核图片。";
    return;
  }
  if (els.batchApproveReviewButton) {
    els.batchApproveReviewButton.disabled = true;
    els.batchApproveReviewButton.textContent = "处理中...";
  }
  try {
    const payload = await requestJson("/api/review-status-bulk", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jobIds: targetIds, status: "approved", note: "人工批量通过" }),
    });
    state.selectedReviewJobIds.clear();
    updateReview(payload.review);
    els.reviewSummary.textContent = `已批量通过 ${targetIds.length} 张，审核清单已更新。`;
  } finally {
    renderRegenerateSelectionControls();
  }
}

async function regenerateReviewItems() {
  const selectedCandidates = selectedReviewItems()
    .filter((item) => item.review_status === "needs_regeneration" || item.review_status === "revision_requested")
    .map((item) => String(item.job_id || ""))
    .filter(Boolean);
  const selectedJobIds = [...new Set([...state.selectedRegenerateJobIds, ...selectedCandidates])].filter(Boolean);
  if (!selectedJobIds.length) {
    els.reviewSummary.textContent = "请先在审核卡片上点“重出”标记问题，再勾选并点击“生成选中重出任务”。";
    renderRegenerateSelectionControls();
    return;
  }
  if (!confirmTaskImpact("生成重出任务")) return;
  els.regenerateButton.disabled = true;
  const engine = "ark";
  els.reviewSummary.textContent = `正在生成 ${selectedJobIds.length} 张 AI 重出任务...`;
  try {
    const payload = await requestJson("/api/review-regenerate-imagegen", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        jobIds: selectedJobIds,
        engine,
        provider: selectedModelSelection().provider,
        arkModel: selectedModelSelection().arkModel,
        promptVersion: els.promptVersionSelect?.value || "v6.0",
        arkSize: selectedArkSize(),
        aspectRatio: els.arkAspectRatio?.value || "1:1",
        outputRoot: els.imagegenOutputRoot?.value || "",
        includeAutoFailed: Boolean(els.includeAutoFailed?.checked),
      }),
    });
    state.currentPackagePath = payload.package_path;
    updateImagegenTasks(payload.tasks || (payload.task ? [payload.task, ...state.imagegenTasks] : state.imagegenTasks));
    const historyTask = (state.historyTasks || []).find((task) => taskPackageRef(task) === state.currentPackagePath);
    if (historyTask && payload.status) historyTask.status = payload.status;
    renderImagegenBatchStatus(payload.status);
    const taskId = payload.task?.task_id || "";
    const total = payload.status?.total || 0;
    const createdSummary = taskId ? `重出任务 ${displayTaskId(taskId)} 已生成：${total} 张` : `重出任务已生成：${total} 张`;
    if (!payload.started) await runArkImagegenBatch(payload.package_path);
    els.summary.textContent = `${createdSummary}。AI 生图已开始执行，页面正在刷新落图进度。`;
    els.summary.classList.add("visible");
    renderProductionReadiness("AI 重出已提交，页面会刷新落图进度。");
    state.selectedRegenerateJobIds.clear();
    state.selectedReviewJobIds.clear();
    startImagegenStatusPolling();
    refreshImagegenBatchStatus({ silent: true }).catch(() => {});
  } finally {
    renderRegenerateSelectionControls();
  }
}

function updateReview(review) {
  state.review = review || null;
  pruneReviewSelection();
  pruneRegenerateSelection();
  const summary = state.review?.summary || {};
  const total = summary.total || 0;
  const filteredTotal = filteredReviewItems(state.review?.items || []).length;
  const totalPages = Math.max(1, Math.ceil(filteredTotal / REVIEW_PAGE_SIZE));
  state.reviewPage = Math.min(Math.max(1, state.reviewPage || 1), totalPages);
  if (!total) {
    els.reviewSummary.textContent = "未生成审核清单";
  } else {
    els.reviewSummary.textContent = `待审核 ${summary.pending_review || 0}/${total}，已通过 ${summary.approved || 0}，返修 ${
      summary.revision_requested || 0
    }，需重出 ${summary.needs_regeneration || 0}`;
  }
  if (els.reviewAllCount) els.reviewAllCount.textContent = String(total || 0);
  if (els.reviewPendingCount) els.reviewPendingCount.textContent = String(summary.pending_review || 0);
  if (els.reviewApprovedCount) els.reviewApprovedCount.textContent = String(summary.approved || 0);
  if (els.reviewRetryCount) els.reviewRetryCount.textContent = String((summary.revision_requested || 0) + (summary.needs_regeneration || 0));
  renderReviewOperatorFilter();
  renderReviewFilterTabs();
  renderReviewQueue();
}

function renderReviewOperatorFilter() {
  if (!els.reviewOperatorFilter) return;
  const current = state.reviewOperatorFilter || "";
  const operators = new Map();
  (state.review?.items || []).forEach((item) => {
    const userId = String(item.operator_user_id || "").trim();
    if (!userId) return;
    operators.set(userId, item.operator_username || `账号 ${userId}`);
  });
  els.reviewOperatorFilter.innerHTML = [
    `<option value="">全部操作员</option>`,
    ...[...operators.entries()]
      .sort((left, right) => left[1].localeCompare(right[1], "zh-Hans-CN"))
      .map(([userId, username]) => `<option value="${escapeHtml(userId)}">${escapeHtml(username)}</option>`),
  ].join("");
  els.reviewOperatorFilter.value = operators.has(current) ? current : "";
  state.reviewOperatorFilter = els.reviewOperatorFilter.value;
}

function renderReviewQueue() {
  const items = filteredReviewItems(state.review?.items || []);
  if (!items.length) {
    els.reviewQueue.classList.add("visible");
    reviewInvocationResizeObserver?.disconnect();
    els.reviewItems.innerHTML = "";
    if (els.reviewPagination) els.reviewPagination.innerHTML = `<span>当前筛选没有图片</span>`;
    renderRegenerateSelectionControls();
    renderReviewDownloadControls([]);
    return;
  }
  els.reviewQueue.classList.add("visible");
  const totalPages = Math.max(1, Math.ceil(items.length / REVIEW_PAGE_SIZE));
  state.reviewPage = Math.min(Math.max(1, state.reviewPage || 1), totalPages);
  const pageStart = (state.reviewPage - 1) * REVIEW_PAGE_SIZE;
  const pageItems = currentReviewPageItems(items);
  els.reviewItems.innerHTML = pageItems.map(renderReviewItem).join("");
  fitReviewInvocationRows();
  renderReviewPagination(items.length, pageStart + 1, pageStart + pageItems.length, totalPages);
  renderRegenerateSelectionControls();
  renderReviewDownloadControls();
  renderAdminAccess();
  els.reviewItems.querySelectorAll("[data-review-action]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      setReviewStatus(button.dataset.jobId, button.dataset.reviewAction).catch(showError);
    });
  });
  els.reviewItems.querySelectorAll("[data-review-reject]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (button.dataset.jobId) state.selectedReviewJobIds.add(String(button.dataset.jobId));
      openReviewIssueDialog(button.dataset.jobId);
    });
  });
  els.reviewItems.querySelectorAll("[data-review-download-single]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const item = state.review?.items?.find((entry) => String(entry.job_id || "") === String(button.dataset.jobId || ""));
      downloadSingleReviewImage(item, button.dataset.reviewDownloadSingle || "");
    });
  });
  els.reviewItems.querySelectorAll("[data-review-select]").forEach((input) => {
    input.addEventListener("click", (event) => event.stopPropagation());
    input.addEventListener("change", (event) => {
      event.stopPropagation();
      const jobId = String(input.dataset.reviewSelect || "");
      if (!jobId) return;
      if (input.checked) state.selectedReviewJobIds.add(jobId);
      else {
        state.selectedReviewJobIds.delete(jobId);
        state.selectedRegenerateJobIds.delete(jobId);
      }
      renderReviewQueue();
    });
  });
  els.reviewItems.querySelectorAll("[data-review-preview]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      openLightbox(button.dataset.reviewPreview || "", button.dataset.reviewTitle || "");
    });
  });
  els.reviewItems.querySelectorAll("[data-review-card]").forEach((card) => {
    card.addEventListener("click", () => {
      toggleReviewSelection(card.dataset.jobId);
    });
    card.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      toggleReviewSelection(card.dataset.jobId);
    });
  });
  els.reviewItems.querySelectorAll("[data-review-regenerate-select]").forEach((input) => {
    input.addEventListener("click", (event) => event.stopPropagation());
    input.addEventListener("change", (event) => {
      event.stopPropagation();
      const jobId = String(input.dataset.reviewRegenerateSelect || "");
      if (!jobId) return;
      if (input.checked) state.selectedRegenerateJobIds.add(jobId);
      else state.selectedRegenerateJobIds.delete(jobId);
      renderRegenerateSelectionControls();
    });
  });
  els.reviewItems.querySelectorAll("[data-review-select-stop]").forEach((element) => {
    element.addEventListener("click", (event) => event.stopPropagation());
  });
  els.reviewItems.querySelectorAll("[data-quality-issue]").forEach((button) => {
    button.addEventListener("click", () =>
      toggleQualityIssue(button.dataset.jobId, button.dataset.qualityIssue, button.dataset.qualityActive === "true").catch(showError)
    );
  });
  els.reviewItems.querySelectorAll("[data-review-mark-issues]").forEach((button) => {
    button.addEventListener("click", () => openReviewIssueDialog(button.dataset.jobId));
  });
}

function currentReviewPageItems(items = filteredReviewItems(state.review?.items || [])) {
  const pageStart = (Math.max(1, state.reviewPage || 1) - 1) * REVIEW_PAGE_SIZE;
  return items.slice(pageStart, pageStart + REVIEW_PAGE_SIZE);
}

function currentApprovedReviewPageItems() {
  if (state.reviewFilter !== "approved") return [];
  return currentReviewPageItems(filteredReviewItems(state.review?.items || [])).filter(
    (item) => item.review_status === "approved" && (item.output_url || item.output_path)
  );
}

function toggleReviewSelection(jobId) {
  const id = String(jobId || "");
  if (!id) return;
  if (state.selectedReviewJobIds.has(id)) {
    state.selectedReviewJobIds.delete(id);
    state.selectedRegenerateJobIds.delete(id);
  } else {
    state.selectedReviewJobIds.add(id);
  }
  renderReviewQueue();
}

function renderReviewDownloadControls() {
  if (!els.downloadApprovedReviewButton) return;
  const count = selectedReviewItems().filter((item) => item.output_url || item.output_path).length;
  els.downloadApprovedReviewButton.disabled = count <= 0;
  els.downloadApprovedReviewButton.textContent = count > 0 ? `下载选中图片（${count}）` : "下载选中图片";
  els.downloadApprovedReviewButton.title = count > 0 ? "下载已勾选的审核图片" : "请先选择要下载的图片";
}

function showProductionReviewQueue(message = "") {
  openTab("productionPage");
  if (message && els.reviewSummary) els.reviewSummary.textContent = message;
  els.reviewQueue?.classList.add("visible", "review-queue-highlight");
  els.reviewQueue?.scrollIntoView({ behavior: "smooth", block: "start" });
  window.setTimeout(() => els.reviewQueue?.classList.remove("review-queue-highlight"), 1200);
}

function approvedDownloadSafeName(value, fallback = "未命名") {
  return (
    String(value || fallback)
      .replace(/[\\/:*?"<>|]+/g, "_")
      .replace(/\s+/g, " ")
      .trim()
      .replace(/^[. ]+|[. ]+$/g, "") || fallback
  );
}

function approvedDownloadFileName(item, index) {
  const productName = approvedDownloadSafeName(item.product_name, "未命名产品");
  const modelName = approvedDownloadSafeName(item.model_breed || item.model_label || item.model_id, "未命名模特");
  const sceneName = approvedDownloadSafeName(item.scene_id, "未命名场景");
  const outputText = String(item.output_path || item.output_url || "");
  const suffixMatch = outputText.match(/\.([a-zA-Z0-9]{2,5})(?:$|[?#])/);
  const suffix = suffixMatch ? `.${suffixMatch[1]}` : ".png";
  return `${productName}-${modelName}-${sceneName}-${String(index).padStart(2, "0")}${suffix}`;
}

async function downloadSelectedReviewImages() {
  const items = selectedReviewItems().filter((item) => item.output_url || item.output_path);
  if (!items.length) {
    els.reviewSummary.textContent = "请先选择要下载的图片。";
    return;
  }
  if (window.showDirectoryPicker) {
    await saveApprovedReviewPageToFolder(items);
    return;
  }
  downloadApprovedReviewPageZip(items);
}

async function saveApprovedReviewPageToFolder(items) {
  let rootHandle;
  try {
    rootHandle = await window.showDirectoryPicker({ mode: "readwrite" });
  } catch (error) {
    if (error?.name === "AbortError") {
      els.reviewSummary.textContent = "已取消下载。";
      return;
    }
    throw error;
  }
  els.downloadApprovedReviewButton.disabled = true;
  els.downloadApprovedReviewButton.textContent = "下载中";
  try {
    for (const [index, item] of items.entries()) {
      const productName = approvedDownloadSafeName(item.product_name, "未命名产品");
      const folder = await rootHandle.getDirectoryHandle(productName, { create: true });
      const outputUrl = item.output_url || (item.output_path ? `/media?path=${encodeURIComponent(item.output_path)}` : "");
      const response = await fetch(outputUrl);
      if (!response.ok) throw new Error(`图片下载失败：${item.product_name || item.job_id || ""}`);
      const fileHandle = await folder.getFileHandle(approvedDownloadFileName(item, index + 1), { create: true });
      const writable = await fileHandle.createWritable();
      await writable.write(await response.blob());
      await writable.close();
    }
    await recordReviewDownloads(items);
    await refreshReviewAssetSummary().catch(() => {});
    els.reviewSummary.textContent = `已下载选中图片 ${items.length} 张。`;
  } finally {
    renderReviewDownloadControls();
  }
}

function downloadApprovedReviewPageZip(items) {
  const jobIds = items.map((item) => item.job_id).filter(Boolean);
  const link = document.createElement("a");
  link.href = `/api/review-approved-download?jobIds=${encodeURIComponent(jobIds.join(","))}`;
  link.download = "PETCIRCLE选中审核图片.zip";
  document.body.appendChild(link);
  link.click();
  link.remove();
  els.reviewSummary.textContent = "浏览器不支持直接保存文件夹，已改为下载整理好的压缩包。";
  setTimeout(() => refreshReviewAssetSummary().catch(() => {}), 1500);
}

function downloadSingleReviewImage(item, outputUrl = "") {
  const href = outputUrl || item?.output_url || (item?.output_path ? `/media?path=${encodeURIComponent(item.output_path)}` : "");
  if (!href) {
    els.reviewSummary.textContent = "这张图还没有可保存的图片。";
    return;
  }
  const link = document.createElement("a");
  link.href = href;
  link.download = approvedDownloadFileName(item || {}, 1);
  document.body.appendChild(link);
  link.click();
  link.remove();
  recordReviewDownloads([item])
    .then(() => refreshReviewAssetSummary())
    .catch(() => {});
  els.reviewSummary.textContent = "已开始保存当前图片。";
}

async function recordReviewDownloads(items = []) {
  const jobIds = items.map((item) => String(item?.job_id || "")).filter(Boolean);
  if (!jobIds.length) return;
  await requestJson("/api/review-download-record", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ jobIds }),
  });
}

function filteredReviewItems(items) {
  let filtered = items.filter(reviewItemMatchesScopeFilters);
  if (state.reviewFilter === "pending_review") return filtered.filter((item) => item.review_status === "pending_review");
  if (state.reviewFilter === "approved") return filtered.filter((item) => item.review_status === "approved");
  if (state.reviewFilter === "retry") {
    return filtered.filter((item) => item.review_status === "revision_requested" || item.review_status === "needs_regeneration");
  }
  return filtered;
}

function reviewItemMatchesScopeFilters(item) {
  if (state.reviewOperatorFilter && String(item.operator_user_id || "") !== String(state.reviewOperatorFilter)) return false;
  const dateText = reviewItemDateKey(item);
  if (state.reviewStartDate && dateText && dateText < state.reviewStartDate) return false;
  if (state.reviewEndDate && dateText && dateText > state.reviewEndDate) return false;
  if ((state.reviewStartDate || state.reviewEndDate) && !dateText) return false;
  return true;
}

function reviewItemDateKey(item) {
  const raw = String(item.generation_task_created_at || item.created_at || item.updated_at || "").trim();
  const match = raw.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (match) return `${match[1]}-${match[2]}-${match[3]}`;
  const shortMatch = raw.match(/^(\d{2})-(\d{2})/);
  if (shortMatch) return `${new Date().getFullYear()}-${shortMatch[1]}-${shortMatch[2]}`;
  return "";
}

function renderReviewFilterTabs() {
  document.querySelectorAll("[data-review-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.reviewFilter === state.reviewFilter);
  });
}

function renderReviewPagination(total, firstItem, lastItem, totalPages) {
  if (!els.reviewPagination) return;
  if (totalPages <= 1) {
    els.reviewPagination.innerHTML = `<span>共 ${total} 张，全部已显示</span>`;
    return;
  }
  els.reviewPagination.innerHTML = `
    <span>第 ${state.reviewPage} / ${totalPages} 页，显示 ${firstItem}-${lastItem} / ${total}</span>
    <div class="review-page-actions">
      <button type="button" data-review-page="prev" ${state.reviewPage <= 1 ? "disabled" : ""}>上一页</button>
      <button type="button" data-review-page="next" ${state.reviewPage >= totalPages ? "disabled" : ""}>下一页</button>
    </div>
  `;
  els.reviewPagination.querySelectorAll("[data-review-page]").forEach((button) => {
    button.addEventListener("click", () => {
      const direction = button.dataset.reviewPage;
      state.reviewPage += direction === "next" ? 1 : -1;
      renderReviewQueue();
      els.reviewQueue.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });
}

function setReviewActionBusy(jobId, busy, label = "处理中...") {
  els.reviewItems.querySelectorAll(`[data-job-id="${cssEscape(jobId)}"]`).forEach((button) => {
    button.disabled = busy;
    button.setAttribute("aria-busy", busy ? "true" : "false");
    if (busy && button.tagName === "BUTTON" && !button.classList.contains("review-icon-button")) {
      button.dataset.originalText = button.dataset.originalText || button.textContent;
      button.textContent = label;
    } else if (!busy && button.dataset.originalText) {
      button.textContent = button.dataset.originalText;
      delete button.dataset.originalText;
    }
  });
}

function reviewGenerationModelName(model) {
  const value = String(model || "").trim();
  const normalized = value.toLowerCase();
  const image = normalized.match(/^(?:gpt[-_])?image[-_]?([12](?:\.\d+)?)(?:$|[-_])/);
  if (image) return `GPT${image[1]}`;
  const seedream = normalized.match(/(?:doubao[-_])?seedream[-_ ]?(\d+)[._-](\d+)(?:$|[-_])/);
  if (seedream) return `豆包${seedream[1]}.${seedream[2]}`;
  if (!value || /^(?:ai(?: 生图)?|ark|openai|manual|imagegen|pipeline|历史任务|豆包)$/i.test(value) || normalized.startsWith("ep-")) return "未记录";
  return value.length > 10 ? `${value.slice(0, 10)}…` : value;
}

function reviewInvocationInfo(item) {
  const rawModel = String(item.generation_model || "").trim();
  const model = reviewGenerationModelName(rawModel);
  const operator = String(item.operator_username || "").trim() || "未记录";
  const fullModel = rawModel && rawModel !== model ? `${model}（${rawModel}）` : model;
  return { model, operator, title: `调用模型：${fullModel}；调用人：${operator}` };
}

let reviewInvocationResizeObserver;

function fitReviewInvocationRows() {
  reviewInvocationResizeObserver?.disconnect();
  const fit = (row) => {
    const parts = [...row.children];
    parts.forEach((part) => { part.hidden = false; });
    const widths = parts.map((part) => part.getBoundingClientRect().width);
    const gap = parseFloat(getComputedStyle(row).columnGap) || 0;
    let used = 0;
    let count = 0;
    parts.forEach((part, index) => {
      const needed = widths[index] + (count ? gap : 0);
      part.hidden = used + needed > row.clientWidth;
      if (!part.hidden) { used += needed; count += 1; }
    });
    row.dataset.fitted = "true";
  };
  reviewInvocationResizeObserver = new ResizeObserver((entries) => entries.forEach(({ target }) => fit(target)));
  els.reviewItems.querySelectorAll(".review-card-invocation").forEach((row) => {
    fit(row);
    reviewInvocationResizeObserver.observe(row);
  });
}

function renderReviewItem(item) {
  const modelName = item.model_label || item.model_id || item.model_breed || "-";
  const title = `${item.product_name || "-"} / ${modelName} / ${item.scene_id || "-"} / ${reviewViewLabel(item.view || "")}`;
  const taskId = item.generation_task_id || item.task_id || "";
  const taskTime = formatTaskTime(item.generation_task_created_at || item.created_at || "");
  const qualityIssues = item.quality_issues || [];
  const isWrongEngineRerun = qualityIssues.includes("WRONG_ENGINE_RERUN");
  const reviewOutputUrl = item.output_url || (item.output_path ? `/media?path=${encodeURIComponent(item.output_path)}` : "");
  const canPreview = Boolean(reviewOutputUrl) && !isWrongEngineRerun;
  const outputUrl = canPreview ? reviewOutputUrl : "";
  const thumbnail = canPreview
    ? `<button class="review-thumb review-thumb-zoom" type="button" data-review-preview="${escapeHtml(outputUrl)}" data-review-title="${escapeHtml(
        title
      )}" aria-label="放大查看图片"><img src="${escapeHtml(listPreviewUrl(outputUrl))}" alt="" loading="lazy" decoding="async" /><span>放大查看</span></button>`
    : `<div class="review-thumb missing">${isWrongEngineRerun ? "错误重出，待重新生成" : "无图"}</div>`;
  const statusLabel = reviewStatusLabel(item.review_status || "");
  const sizeLabel = imageSizeLabel(item);
  const issueBadge = qualityIssues.length ? `<span class="review-issue-count">${qualityIssues.length} 个问题</span>` : "";
  const taskTag = taskId ? `<span title="任务编号 ${escapeHtml(displayTaskId(taskId))}">任务：${escapeHtml(displayTaskId(taskId))}</span>` : "";
  const invocation = reviewInvocationInfo(item);
  const selected = state.selectedReviewJobIds.has(String(item.job_id || ""));
  const reviewSelect = `
    <label class="review-regenerate-select review-card-select" data-review-select-stop="true">
      <input type="checkbox" data-review-select="${escapeHtml(item.job_id)}" ${selected ? "checked" : ""} />
      <span>${selected ? "已选择" : "选择"}</span>
    </label>
  `;
  const quickActions = `
    <div class="review-status-actions" aria-label="快速审核操作">
      ${
        canPreview
          ? `<button class="review-icon-button review-download-single" type="button" data-job-id="${escapeHtml(
              item.job_id
            )}" data-review-download-single="${escapeHtml(outputUrl)}" title="保存这张图片">保存</button>`
          : ""
      }
      <button class="review-icon-button review-pass" type="button" data-job-id="${escapeHtml(
        item.job_id
      )}" data-review-action="approved" title="审核通过">通过</button>
      <button class="review-icon-button reject-regenerate" type="button" data-job-id="${escapeHtml(
        item.job_id
      )}" data-review-reject="true" title="标记重出">重出</button>
    </div>
  `;
  return `
    <article class="review-item ${escapeHtml(item.review_status || "")} ${selected ? "selected" : ""}" data-review-card="true" data-job-id="${escapeHtml(
      item.job_id
    )}" role="button" tabindex="0" aria-label="选择审核图片：${escapeHtml(title)}">
      ${thumbnail}
      ${reviewSelect}
      <div class="review-body">
        <div class="review-main">
          <strong title="${escapeHtml(item.product_name || "-")}">${escapeHtml(item.product_name || "-")}</strong>
          <span>${escapeHtml(sizeLabel)} · ${escapeHtml(modelName)}</span>
        </div>
        <div class="review-card-meta" title="${escapeHtml(item.scene_id || "-")}">${escapeHtml(item.scene_id || "-")}</div>
        <div class="review-card-invocation" title="${escapeHtml(invocation.title)}" aria-label="${escapeHtml(invocation.title)}" tabindex="0">
          <span>${escapeHtml(invocation.model)}</span>
          <span>调用人：${escapeHtml(invocation.operator)}</span>
        </div>
        <div class="review-card-foot">
          <span>${escapeHtml(taskTime || "-")}</span>
          ${taskTag}
        </div>
        <div class="review-card-state">
          <span class="review-status-pill">${escapeHtml(statusLabel)}</span>
          ${issueBadge}
        </div>
        ${quickActions}
      </div>
    </article>
  `;
}

function reviewViewLabel(view) {
  return { front: "正面", back: "背面", side: "侧面" }[view] || view || "-";
}

function imageSizeLabel(item) {
  const width = Number(item?.width || 0);
  const height = Number(item?.height || 0);
  if (width > 0 && height > 0) return `${width}x${height}`;
  return "无图";
}

function displayEngineName(engine) {
  if (engine === "ark" || engine === "doubao") return "AI 生图";
  if (engine === "imagegen" || engine === "manual") return "历史任务";
  return engine || "-";
}

function displayGenerationModel(model, engine) {
  const value = String(model || "").trim();
  if (!value) return displayEngineName(engine);
  const normalized = value.toLowerCase();
  if (normalized.startsWith("gpt-image")) return `OpenAI · ${value}`;
  if (normalized.startsWith("ep-")) return "豆包";
  if (normalized.includes("imagegen") || normalized.includes("image2")) return "历史任务";
  if (normalized.includes("doubao") || normalized.includes("seedream") || engine === "ark" || engine === "doubao") return "豆包";
  return value;
}

function accountDisplayName(item) {
  const username = String(item?.username || "").trim();
  if (username) return username;
  return String(item?.email || item?.name || "").trim() || "-";
}

function accountParentDisplayName(item) {
  const parentId = item?.parent_user_id;
  if (parentId === undefined || parentId === null || parentId === "") return "主账号";
  const parent = (state.adminAccounts || []).find((account) => String(account.id ?? account.user_id ?? "") === String(parentId));
  return parent ? accountDisplayName(parent) : "主账号";
}

function adminAccountLabel(accountId) {
  const account = (state.adminAccounts || []).find((item) => String(item.id ?? item.user_id ?? "") === String(accountId));
  return account ? accountDisplayName(account) : "该账号";
}

function reportTimeRange(item) {
  const first = formatTaskTime(item?.first_generated_at || "");
  const last = formatTaskTime(item?.last_generated_at || "");
  if (first && last && first !== last) return `${first} - ${last}`;
  return first || last || "-";
}

function reportDuration(item) {
  const durationMs = Number(item?.generation_duration_ms || 0);
  return durationMs > 0 ? formatDuration(durationMs) : "-";
}

function reviewNoteValue(jobId) {
  return document.querySelector(`[data-review-note="${cssEscape(jobId)}"]`)?.value.trim() || "";
}

function reviewStatusLabel(status) {
  return {
    pending_review: "待审核",
    approved: "已通过",
    revision_requested: "有问题",
    needs_regeneration: "需重出",
  }[status] || status || "-";
}

function renderSemanticChecks(checks) {
  const pending = Object.entries(checks)
    .filter(([, status]) => status)
    .map(([key]) => semanticCheckLabel(key));
  if (!pending.length) return "";
  return `<span class="semantic-line" title="${escapeHtml(JSON.stringify(checks))}">语义待检：${pending.map(escapeHtml).join(" / ")}</span>`;
}

const REVIEW_ISSUE_TYPES = [
  ["clothing_inconsistency", "衣服不一致"],
  ["garment_fit", "穿着不合理"],
  ["garment_perspective", "透视错误"],
  ["body_pose_distortion", "动作扭曲"],
  ["fabric_material_mismatch", "面料不一致"],
  ["product_detail", "产品细节"],
  ["view_anchor", "视角锚定"],
  ["model_identity", "模特不一致"],
  ["scene_match", "场景不一致"],
  ["pose_preserve_breed_swap", "保姿势换犬"],
];

const REVIEW_ISSUE_LOCATIONS = [
  ["location_hood", "帽子"],
  ["location_collar", "领子"],
  ["location_chest", "胸前"],
  ["location_back", "背后"],
  ["location_graphic", "图形"],
  ["location_fabric", "面料"],
  ["location_silhouette", "版型"],
  ["location_sleeve", "袖口"],
  ["location_hem", "下摆"],
  ["location_button", "扣子"],
  ["location_d_ring", "D环"],
];

function renderQualityChips(item, qualityIssues) {
  if (!qualityIssues.length) {
    return `<div class="review-issue-chips empty">未标记问题</div>`;
  }
  return `
    <div class="review-issue-chips" aria-label="已标记问题">
      ${qualityIssues
        .map(
          (issue) => `
            <button class="quality-active" data-job-id="${escapeHtml(item.job_id)}" data-quality-issue="${escapeHtml(
            issue
          )}" data-quality-active="true" title="点击移除">${escapeHtml(qualityIssueLabel(issue))} ×</button>
          `
        )
        .join("")}
    </div>
  `;
}

function openLightbox(src, title) {
  if (!src) return;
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

function copyText(value) {
  const text = String(value || "");
  if (!text) return;
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).catch(() => fallbackCopyText(text));
    return;
  }
  fallbackCopyText(text);
}

function fallbackCopyText(text) {
  const input = document.createElement("textarea");
  input.value = text;
  input.setAttribute("readonly", "readonly");
  input.style.position = "fixed";
  input.style.left = "-9999px";
  document.body.appendChild(input);
  input.select();
  document.execCommand("copy");
  input.remove();
}

function sourceModeLabel(mode) {
  const labels = {
    standard: "标准命名",
    manual_subject_names: "人工命名",
    inferred_raw: "按正面/背面/侧面文件名识别",
    inferred_subject_ai: "按方向命名 + 主体识别",
    visual_ai: "本地视觉模型识别",
    manual_mapping: "手动映射",
    visual_failed_fallback: "AI 识别失败，沿用当前映射",
    visual_failed: "视觉识别失败，已拦截",
    needs_manual_mapping: "需标准命名或手动整理",
    unknown: "未识别",
  };
  return labels[mode] || mode || "未识别";
}

function qualityIssueLabel(issue) {
  const labels = {
    clothing_inconsistency: "衣服不一致",
    body_pose_distortion: "动作扭曲",
    fabric_material_mismatch: "面料不一致",
    product_detail: "细节",
    garment_fit: "版型",
    view_anchor: "视角",
    garment_perspective: "透视",
    pose_preserve_breed_swap: "保姿势换犬",
    model_identity: "模特",
    scene_match: "场景",
    location_hood: "帽子",
    location_collar: "领子",
    location_chest: "胸前",
    location_back: "背后",
    location_graphic: "图形",
    location_fabric: "面料",
    location_silhouette: "版型",
    location_sleeve: "袖口",
    location_hem: "下摆",
    location_button: "扣子",
    location_d_ring: "D环",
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

async function openArkKeyConfig() {
  const payload = await requestJson("/api/image-provider-config");
  applyImageProviderConfig(payload.image_provider_config);
  els.imageKeyProviderSelect.value = selectedImageProvider();
  els.arkKeyInput.value = "";
  renderImageKeyBinding();
  els.arkKeyDialog.classList.remove("hidden");
}

function closeArkKeyDialog() {
  els.arkKeyInput.value = "";
  els.arkKeyDialog.classList.add("hidden");
}

async function saveArkKey() {
  const apiKey = els.arkKeyInput.value.trim();
  const provider = els.imageKeyProviderSelect?.value || "ark";
  if (!apiKey && !state.imageProviderConfig?.providers?.[provider]?.bound) {
    els.arkKeyConfigStatus.textContent = "请先填写出图密钥。";
    els.arkKeyConfigStatus.classList.add("error");
    return;
  }
  els.saveArkKeyButton.disabled = true;
  els.arkKeyConfigStatus.textContent = "正在提交并校验...";
  els.arkKeyConfigStatus.classList.remove("error", "success");
  els.arkKeyConfigStatus.classList.add("busy");
  try {
    const payload = await requestJson("/api/image-provider-key", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ apiKey, provider, baseUrl: provider === "openai" ? els.imageBaseUrlInput.value.trim() : undefined }),
    });
    applyImageProviderConfig(payload.image_provider_config);
    els.arkKeyInput.value = "";
    renderImageKeyBinding();
    els.arkKeyConfigStatus.textContent = imageKeySavedMessage(provider, true);
    els.arkKeyConfigStatus.classList.add("success");
  } catch (error) {
    const message = error.message || "密钥校验失败。";
    els.arkKeyConfigStatus.textContent = message;
    els.arkKeyConfigStatus.classList.add("error");
    els.configSummary.textContent = "密钥异常";
    els.configSummary.title = message;
  } finally {
    els.arkKeyConfigStatus.classList.remove("busy");
    els.saveArkKeyButton.disabled = false;
  }
}

els.imageProviderSelect?.addEventListener("change", () => changeImageProvider());
els.arkModelInput?.addEventListener("change", () => changeImageProvider());
els.imageKeyProviderSelect?.addEventListener("change", renderImageKeyBinding);
els.accountImageKeyProviderSelect?.addEventListener("change", renderAdminImageKeyBinding);
els.costProviderSelect?.addEventListener("change", () => refreshOperatorDailySummary().catch(showError));
els.scanButton?.addEventListener("click", () => saveDirectorySettingsAndScan().catch(() => {}));
els.aiScanButton?.addEventListener("click", () => scanProducts({ manualCheck: true }).catch(showError));
els.rescanButton?.addEventListener("click", () => scanProducts().catch(showError));
els.productRoot?.addEventListener("change", () => scanProducts().catch(showError));
if (els.chooseProductRoot) els.chooseProductRoot.addEventListener("click", () => chooseDirectory(els.productRoot, "选择商品根目录").catch(showError));
if (els.chooseOutputRoot) els.chooseOutputRoot.addEventListener("click", () => chooseDirectory(els.imagegenOutputRoot, "选择输出根目录").catch(showError));
if (els.directoryPickerGo) els.directoryPickerGo.addEventListener("click", () => loadDirectoryPicker(els.directoryPickerPath.value.trim()).catch(showError));
if (els.directoryPickerUp) els.directoryPickerUp.addEventListener("click", () => {
  const parent = els.directoryPickerUp.dataset.directoryPath || directoryPickerState.parent || "";
  if (parent) loadDirectoryPicker(parent).catch(showError);
});
if (els.directoryPickerSelect) els.directoryPickerSelect.addEventListener("click", () => selectDirectoryPickerPath().catch(showError));
if (els.directoryPickerClose) els.directoryPickerClose.addEventListener("click", () => els.directoryPickerDialog.classList.add("hidden"));
document.querySelectorAll("[data-directory-picker-cancel]").forEach((button) => {
  button.addEventListener("click", () => els.directoryPickerDialog?.classList.add("hidden"));
});
if (els.directoryPickerDialog) {
  els.directoryPickerDialog.addEventListener("click", (event) => {
    if (event.target === els.directoryPickerDialog) els.directoryPickerDialog.classList.add("hidden");
  });
}
if (els.openArkKeyConfig) els.openArkKeyConfig.addEventListener("click", () => openArkKeyConfig().catch(showError));
if (els.closeArkKeyConfig) els.closeArkKeyConfig.addEventListener("click", closeArkKeyDialog);
if (els.saveArkKeyButton) els.saveArkKeyButton.addEventListener("click", () => saveArkKey().catch(showError));
if (els.loginForm) els.loginForm.addEventListener("submit", submitAuthForm);
if (els.saveReferenceUnitPriceButton) {
  els.saveReferenceUnitPriceButton.addEventListener("click", () => saveReferenceUnitPrice().catch(showError));
}
if (els.openDirectorySettings) els.openDirectorySettings.addEventListener("click", openDirectorySettingsDialog);
if (els.closeDirectorySettings) els.closeDirectorySettings.addEventListener("click", closeDirectorySettingsDialog);
if (els.cancelDirectorySettings) els.cancelDirectorySettings.addEventListener("click", closeDirectorySettingsDialog);
if (els.directorySettingsDialog) {
  els.directorySettingsDialog.addEventListener("click", (event) => {
    if (event.target === els.directorySettingsDialog) closeDirectorySettingsDialog();
  });
}
if (els.openInfoDialog) els.openInfoDialog.addEventListener("click", openInfoDialog);
if (els.closeInfoDialog) els.closeInfoDialog.addEventListener("click", closeInfoDialog);
if (els.infoManagementDialog) {
  els.infoManagementDialog.addEventListener("click", (event) => {
    if (event.target === els.infoManagementDialog) closeInfoDialog();
  });
}
if (els.infoDialogTabs) {
  els.infoDialogTabs.addEventListener("click", (event) => {
    const button = event.target.closest("[data-info-tab]");
    if (button) switchInfoTab(button.dataset.infoTab);
  });
}
if (els.infoAccountForm) els.infoAccountForm.addEventListener("submit", submitInfoAccountForm);
if (els.refreshInfoDailyButton) els.refreshInfoDailyButton.addEventListener("click", () => refreshOperatorDailySummary().catch(showError));
if (els.infoDailyStartDate) els.infoDailyStartDate.addEventListener("change", () => refreshOperatorDailySummary().catch(showError));
if (els.infoDailyEndDate) els.infoDailyEndDate.addEventListener("change", () => refreshOperatorDailySummary().catch(showError));
if (els.infoDailyUserFilter) els.infoDailyUserFilter.addEventListener("change", renderOperatorDailySummary);
document.querySelectorAll("[data-info-range]").forEach((button) => {
  button.addEventListener("click", () => {
    const range = button.dataset.infoRange || "month";
    setInfoDailyRange(range);
    if (range !== "custom") refreshOperatorDailySummary().catch(showError);
  });
});
if (els.costRiskOnly) els.costRiskOnly.addEventListener("change", () => {
  state.costRiskOnly = Boolean(els.costRiskOnly.checked);
  renderCostCalls(state.costDashboard?.calls || []);
});
if (els.infoDailyTable) els.infoDailyTable.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-warning-user]");
  if (!button || !isAdminAccount()) return;
  const currentYuan = (Number(button.dataset.warningCents || 0) / 100).toFixed(2);
  const next = window.prompt("请输入此人每日费用预警线（元）。达到后只提醒，不停止生图。", currentYuan);
  if (next === null) return;
  const amountCents = Math.round(Number(next) * 100);
  if (!Number.isFinite(amountCents) || amountCents <= 0) {
    showError(new Error("预警线必须是大于 0 的金额。"));
    return;
  }
  await requestJson("/api/consumption/warning-line", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ userId: Number(button.dataset.warningUser), amountCents }),
  });
  await refreshOperatorDailySummary();
});
if (els.costRiskTasks) els.costRiskTasks.addEventListener("click", (event) => {
  const button = event.target.closest("[data-cost-task]");
  if (!button) return;
  state.costRiskOnly = true;
  if (els.costRiskOnly) els.costRiskOnly.checked = true;
  renderCostCalls((state.costDashboard?.calls || []).filter((row) => row.task_id === button.dataset.costTask));
  els.costCallTable?.scrollIntoView({ behavior: "smooth", block: "start" });
});
if (els.refreshInfoTasksButton) els.refreshInfoTasksButton.addEventListener("click", () => refreshInfoDialogData());
if (els.infoTaskDate) els.infoTaskDate.addEventListener("change", renderInfoDialog);
if (els.infoTaskSearch) els.infoTaskSearch.addEventListener("input", renderInfoDialog);
if (els.refreshAdminAccountsButton) els.refreshAdminAccountsButton.addEventListener("click", () => loadAdminAccounts().catch(() => {}));
if (els.adminAccountsTable) {
  els.adminAccountsTable.addEventListener("click", (event) => {
    const ledgerButton = event.target.closest("[data-account-ledger]");
    if (ledgerButton) {
      const accountId = ledgerButton.dataset.accountLedger;
      state.billingLedgerUserId = accountId;
      switchInfoTab("tasks", { keepAccountFilter: true });
      renderInfoDialog();
      return;
    }
    const keyButton = event.target.closest("[data-account-key]");
    if (keyButton) {
      openAccountArkKeyDialog(keyButton.dataset.accountKey);
    }
  });
}
if (els.arkKeyDialog) {
  els.arkKeyDialog.addEventListener("click", (event) => {
    if (event.target === els.arkKeyDialog) closeArkKeyDialog();
  });
}
if (els.accountArkKeyDialog) {
  els.accountArkKeyDialog.addEventListener("click", (event) => {
    if (event.target === els.accountArkKeyDialog) closeAccountArkKeyDialog();
  });
}
els.closeAccountArkKeyDialog?.addEventListener("click", closeAccountArkKeyDialog);
els.saveAccountArkKeyButton?.addEventListener("click", () => saveAccountArkKey().catch(showError));
els.productRoot?.addEventListener("keydown", (event) => {
  if (event.key !== "Enter") return;
  event.preventDefault();
  scanProducts().catch(showError);
});
if (els.uploadProductFolderButton) {
  els.uploadProductFolderButton.addEventListener("click", () => els.productFolderUploadInput?.click());
}
if (els.deleteSelectedProductFoldersButton) {
  els.deleteSelectedProductFoldersButton.addEventListener("click", () => deleteSelectedProductUploads().catch(showError));
}
if (els.productFolderUploadInput) {
  els.productFolderUploadInput.addEventListener("change", () => uploadProductFolder().catch(showError));
}
const productDropzone = ensureProductUploadDropzone();
if (productDropzone) {
  let dragDepth = 0;
  const setDropzoneTitle = (isDragOver) => {
    const titleEl = productDropzone.querySelector("[data-upload-title]");
    if (!titleEl) return;
    titleEl.textContent = isDragOver
      ? "松开鼠标，立即批量上传原图文件夹"
      : "把单个或多个商品文件夹直接拖到这里上传";
  };
  productDropzone.addEventListener("click", () => {
    if (state.uploadingProductFolders) return;
    els.productFolderUploadInput?.click();
  });
  productDropzone.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    if (state.uploadingProductFolders) return;
    els.productFolderUploadInput?.click();
  });
  productDropzone.addEventListener("dragenter", (event) => {
    event.preventDefault();
    dragDepth += 1;
    productDropzone.classList.add("is-dragover");
    setDropzoneTitle(true);
  });
  productDropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    productDropzone.classList.add("is-dragover");
    setDropzoneTitle(true);
  });
  productDropzone.addEventListener("dragleave", (event) => {
    event.preventDefault();
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0 || !productDropzone.contains(event.relatedTarget)) {
      dragDepth = 0;
      productDropzone.classList.remove("is-dragover");
      setDropzoneTitle(false);
    }
  });
  productDropzone.addEventListener("drop", async (event) => {
    event.preventDefault();
    dragDepth = 0;
    productDropzone.classList.remove("is-dragover");
    setDropzoneTitle(false);
    if (state.uploadingProductFolders) {
      setProductUploadStatus("正在上传中，请稍候...", "");
      return;
    }
    const syncRootEntries = Array.from(event.dataTransfer?.items || [])
      .map((item) => (typeof item.webkitGetAsEntry === "function" ? item.webkitGetAsEntry() : null))
      .filter(Boolean);
    setProductUploadStatus("正在读取拖入的文件夹...", "");
    try {
      const droppedEntries = await extractDroppedProductEntries(event.dataTransfer, syncRootEntries);
      await uploadProductFolder(droppedEntries);
    } catch (error) {
      setProductUploadStatus(`读取或上传失败：${error?.message || "未知错误"}`, "error");
      showError(error);
    }
  });
}
els.exportBatchImagegenButton.addEventListener("click", () => exportBatchImagegenJobs().catch(showError));
if (els.arkAspectRatio) els.arkAspectRatio.addEventListener("change", renderProductionMetrics);
els.outputViewInputs?.forEach((input) => {
  input.addEventListener("change", () => {
    state.selectedViews = new Set(selectedOutputViews());
    renderProductionMetrics();
    renderProductionReadiness();
  });
});
if (els.imagegenBatchStatusButton) els.imagegenBatchStatusButton.addEventListener("click", () => refreshAllImagegenTasksFromButton(els.imagegenBatchStatusButton).catch(showError));
if (els.importImagegenBatchButton) els.importImagegenBatchButton.addEventListener("click", () => importAllImagegenTasksFromButton(els.importImagegenBatchButton).catch(showError));
if (els.taskSearchInput) els.taskSearchInput.addEventListener("input", renderTaskHistory);
if (els.openModelPicker) els.openModelPicker.addEventListener("click", () => openPickerDialog(els.modelPickerDialog));
if (els.openScenePicker) els.openScenePicker.addEventListener("click", () => openPickerDialog(els.scenePickerDialog));
if (els.closeModelPicker) els.closeModelPicker.addEventListener("click", () => closePickerDialog(els.modelPickerDialog));
if (els.closeScenePicker) els.closeScenePicker.addEventListener("click", () => closePickerDialog(els.scenePickerDialog));
document.querySelectorAll(".picker-dialog").forEach((dialog) => {
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) closePickerDialog(dialog);
  });
});
if (els.productSearchInput) els.productSearchInput.addEventListener("input", renderProducts);
document.querySelectorAll("[data-product-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    state.productFilter = button.dataset.productFilter || "all";
    renderProducts();
  });
});
if (els.selectAllProducts) {
  els.selectAllProducts.addEventListener("change", () => {
    const visibleProducts = filteredProducts(state.products).map(productSelectionKey);
    if (els.selectAllProducts.checked) {
      visibleProducts.forEach((name) => state.selectedProducts.add(name));
    } else {
      visibleProducts.forEach((name) => state.selectedProducts.delete(name));
    }
    renderProducts();
    renderProductionReadiness();
  });
}
function openTab(tabId, activeButton = null) {
  if (adminOnlyPages.has(tabId) && !isAdminAccount()) tabId = "productionPage";
  if (tabId === "modelPage" || tabId === "scenePage") ensurePresetManagersRendered(tabId);
  els.tabs.forEach((tab) => {
    const active = activeButton ? tab === activeButton : tab.dataset.tab === tabId && !tab.dataset.scrollTarget;
    tab.classList.toggle("active", active);
  });
  els.pages.forEach((page) => page.classList.toggle("active", page.id === tabId));
}

function scrollTabTargetIntoView(targetId) {
  const target = targetId ? document.getElementById(targetId) : null;
  if (!target) return;
  target.scrollIntoView({ behavior: "smooth", block: "start" });
}

els.tabs.forEach((button) => {
  button.addEventListener("click", () => {
    openTab(button.dataset.tab, button);
    scrollTabTargetIntoView(button.dataset.scrollTarget || "");
  });
});
document.querySelectorAll("[data-open-tab]").forEach((button) => {
  button.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    closeAllPickerDialogs();
    openTab(button.dataset.openTab);
  });
});
document.querySelectorAll("[data-review-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    state.reviewFilter = button.dataset.reviewFilter || "all";
    state.reviewPage = 1;
    renderReviewFilterTabs();
    renderReviewQueue();
  });
});
els.reviewOperatorFilter?.addEventListener("change", () => {
  state.reviewOperatorFilter = els.reviewOperatorFilter.value || "";
  state.reviewPage = 1;
  renderReviewQueue();
});
els.reviewStartDate?.addEventListener("change", () => {
  state.reviewStartDate = els.reviewStartDate.value || "";
  state.reviewPage = 1;
  renderReviewQueue();
});
els.reviewEndDate?.addEventListener("change", () => {
  state.reviewEndDate = els.reviewEndDate.value || "";
  state.reviewPage = 1;
  renderReviewQueue();
});
els.applyReviewScopeFilters?.addEventListener("click", () => {
  state.reviewOperatorFilter = els.reviewOperatorFilter?.value || "";
  state.reviewStartDate = els.reviewStartDate?.value || "";
  state.reviewEndDate = els.reviewEndDate?.value || "";
  state.reviewPage = 1;
  renderReviewQueue();
});
els.clearReviewScopeFilters?.addEventListener("click", () => {
  state.reviewOperatorFilter = "";
  state.reviewStartDate = "";
  state.reviewEndDate = "";
  if (els.reviewOperatorFilter) els.reviewOperatorFilter.value = "";
  if (els.reviewStartDate) els.reviewStartDate.value = "";
  if (els.reviewEndDate) els.reviewEndDate.value = "";
  state.reviewPage = 1;
  renderReviewQueue();
});
if (els.selectAllScenes) {
  els.selectAllScenes.addEventListener("click", () => {
    if (state.selectedScenes.size === state.scenes.length) state.selectedScenes.clear();
    else state.scenes.forEach((scene) => state.selectedScenes.add(scene.name));
    renderScenes();
    renderProductionMetrics();
    renderProductionReadiness();
  });
}
els.sceneForm.addEventListener("submit", (event) => {
  createScenePreset(event).catch((error) => {
    els.summary.textContent = error.message;
    els.summary.classList.add("visible");
  });
});
els.sceneAccessScope?.addEventListener("change", renderSceneAccessOptions);
els.openSceneCreate?.addEventListener("click", openSceneCreateDialog);
els.closeSceneCreate?.addEventListener("click", () => closeSceneCreateDialog());
els.cancelSceneCreate?.addEventListener("click", () => closeSceneCreateDialog());
els.sceneDetailForm?.addEventListener("submit", saveSceneDetail);
els.closeSceneDetail?.addEventListener("click", closeSceneDetailDialog);
els.cancelSceneDetail?.addEventListener("click", closeSceneDetailDialog);
els.sceneDetailDialog?.addEventListener("cancel", (event) => { event.preventDefault(); closeSceneDetailDialog(); });
els.sceneCreateDialog?.addEventListener("cancel", (event) => { event.preventDefault(); closeSceneCreateDialog(); });
els.sceneDetailDialog?.addEventListener("click", (event) => { if (event.target === els.sceneDetailDialog) closeSceneDetailDialog(); });
els.sceneCreateDialog?.addEventListener("click", (event) => { if (event.target === els.sceneCreateDialog) closeSceneCreateDialog(); });
els.sceneOwnerFilter?.addEventListener("change", () => {
  state.sceneLibraryOwner = els.sceneOwnerFilter.value;
  renderPresetManagers();
});
function searchSceneLibrary() {
  state.sceneLibraryQuery = els.sceneLibrarySearch.value.trim();
  renderPresetManagers();
}
els.searchSceneLibrary?.addEventListener("click", searchSceneLibrary);
els.sceneLibrarySearch?.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.isComposing) return;
  event.preventDefault();
  searchSceneLibrary();
});
els.clearSceneLibraryFilters?.addEventListener("click", () => {
  state.sceneLibraryOwner = "all";
  state.sceneLibraryQuery = "";
  if (els.sceneLibrarySearch) els.sceneLibrarySearch.value = "";
  renderPresetManagers();
});
els.auditButton?.addEventListener("click", auditOutputs);
els.exportReviewCsvButton?.addEventListener("click", () => exportReviewCsv().catch(showError));
if (els.downloadApprovedReviewButton) els.downloadApprovedReviewButton.addEventListener("click", () => downloadSelectedReviewImages().catch(showError));
els.openReviewTrashButton?.addEventListener("click", () => openReviewTrashDialog().catch(showError));
els.closeReviewTrashDialog?.addEventListener("click", closeReviewTrashDialog);
els.reviewTrashDialog?.addEventListener("click", (event) => {
  if (event.target === els.reviewTrashDialog) closeReviewTrashDialog();
});
document.addEventListener("keydown", (event) => {
  if (
    event.key === "Escape" &&
    els.reviewTrashDialog &&
    !els.reviewTrashDialog.classList.contains("hidden") &&
    (!els.lightbox || els.lightbox.classList.contains("hidden"))
  ) {
    closeReviewTrashDialog();
  }
});
els.selectAllReviewTrashButton?.addEventListener("click", () => {
  state.reviewTrashItems.forEach((item) => {
    if (item.trash_id) state.selectedReviewTrashIds.add(String(item.trash_id));
  });
  renderReviewTrashList();
});
els.clearReviewTrashSelectionButton?.addEventListener("click", () => {
  state.selectedReviewTrashIds.clear();
  renderReviewTrashList();
});
els.restoreSelectedReviewTrashButton?.addEventListener("click", () => {
  restoreReviewTrashItems([...state.selectedReviewTrashIds]).catch(showError);
});
els.deleteSelectedReviewButton?.addEventListener("click", () => deleteSelectedReviewImages().catch(showError));
els.selectCurrentReviewPageButton?.addEventListener("click", selectCurrentReviewPageItems);
els.selectAllRegenerateButton?.addEventListener("click", selectVisibleRegenerateItems);
els.clearRegenerateSelectionButton?.addEventListener("click", clearRegenerateSelection);
els.batchApproveReviewButton?.addEventListener("click", () => batchApproveReviewItems().catch(showError));
els.regenerateButton.addEventListener("click", regenerateReviewItems);
els.deleteAllReviewButton.addEventListener("click", deleteAllReviewItems);
els.closeLightbox.addEventListener("click", closeLightbox);
els.lightbox.addEventListener("click", (event) => {
  if (event.target === els.lightbox) closeLightbox();
});
els.closeReviewIssueDialog?.addEventListener("click", closeReviewIssueDialog);
els.reviewIssueDialog?.addEventListener("click", (event) => {
  if (event.target === els.reviewIssueDialog) closeReviewIssueDialog();
});
els.reviewDialogApprove?.addEventListener("click", () => approveReviewDialog().catch(showError));
els.reviewDialogRegenerate?.addEventListener("click", () => regenerateReviewDialog().catch(showError));
els.closeTaskDetailDialog?.addEventListener("click", closeTaskDetailDialog);
els.taskDetailDialog?.addEventListener("click", (event) => {
  if (event.target === els.taskDetailDialog) closeTaskDetailDialog();
});

boot().catch((error) => {
  els.configSummary.textContent = "启动异常";
  els.configSummary.title = error.message;
});

function showError(error) {
  els.summary.textContent = error.message;
  els.summary.classList.add("visible");
}
