/* Review-first layout. Existing business controls and handlers remain authoritative. */
(() => {
  const q = (selector, root = document) => root.querySelector(selector);
  const root = els.workspaceShell;
  if (!root) return;
  root.classList.add('review-first');
  const create = (tag, className, html = '') => { const node = document.createElement(tag); node.className = className; node.innerHTML = html; return node; };
  const viewNames = { products: '商品原图', tasks: '今日任务', review: '出图审核' };
  const layout = { view: 'review', draft: null, picker: null, saving: false, returnFocus: null };
  const topbar = q('.topbar', root);
  q('.brand-lockup h1', topbar).textContent = 'PETCIRCLE 智能生图';
  const brand = q('.brand-lockup', topbar);
  brand.setAttribute('role', 'button'); brand.tabIndex = 0; brand.title = '返回出图工作区';
  brand.addEventListener('click', () => { openTab('productionPage'); setView('review'); });
  brand.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); brand.click(); } });
  const work = q('.main-workbench', root);
  const command = create('section', 'review-command', `
    <div class="command-selection" aria-label="当前生图设置快捷入口"></div>
    <button type="button" class="ghost" id="openGenerationSettings">修改生图设置</button>`);
  work.prepend(command);
  const tabs = create('nav', 'work-view-tabs', Object.entries(viewNames).map(([key,name]) => `<button type="button" data-work-view="${key}" aria-controls="${key === 'review' ? 'reviewQueue' : key === 'tasks' ? 'layoutTaskBoard' : 'layoutProductPanel'}">${name} <span data-view-count="${key}">0</span></button>`).join(''));
  tabs.setAttribute('aria-label', '出图工作区'); command.after(tabs);
  const notice = create('div', 'layout-notice'); notice.hidden = true; notice.setAttribute('role', 'status'); tabs.after(notice);
  const products = q('.product-sidebar', root); products.id = 'layoutProductPanel'; work.append(products);
  const tasks = q('.task-board', root); tasks.id = 'layoutTaskBoard';
  const generateButton = els.exportBatchImagegenButton; command.append(generateButton);
  const settings = create('div', 'generation-settings hidden', `
    <section class="settings-card" role="dialog" aria-modal="true" aria-labelledby="generationSettingsTitle">
      <header><h2 id="generationSettingsTitle">生图设置</h2><button type="button" class="ghost" data-settings-cancel>关闭</button></header>
      <div class="settings-account"><span id="settingsAccountLabel"></span><button type="button" class="ghost" id="settingsKeyButton">配置密钥</button></div>
      <div class="settings-body"></div>
      <div id="settingsError" class="form-status error" role="alert" hidden></div>
      <footer><p class="settings-total"></p><div><button type="button" class="ghost" data-settings-cancel>取消</button><button type="button" class="primary" id="completeGenerationSettings">完成设置</button></div></footer>
    </section>`);
  document.body.append(settings);
  q('.settings-body', settings).append(q('.generation-command-bar', root));
  q('.generation-count-field', settings).classList.add('layout-hidden-metrics');
  const ratioSection = create('section','settings-ratios','<h3>图片比例</h3><div role="group" aria-label="出图比例"></div>');
  els.arkAspectRatio.closest('label').replaceWith(ratioSection);
  ratioSection.append(els.arkAspectRatio);els.arkAspectRatio.hidden=true;
  [...els.arkAspectRatio.options].forEach(option=>{
    const button=create('button','ghost',escapeHtml(option.textContent));button.type='button';button.dataset.ratio=option.value;
    button.addEventListener('click',()=>{els.arkAspectRatio.value=option.value;els.arkAspectRatio.dispatchEvent(new Event('change',{bubbles:true}));refreshCompact();});
    q('[role="group"]',ratioSection).append(button);
  });

  q('#settingsKeyButton').addEventListener('click', () => els.openArkKeyConfig.click());
  const more = create('details', 'review-more', '<summary>更多操作</summary><div></div>');
  const actions = q('.review-actions', root); actions.append(more);
  ['regenerateButton', 'deleteSelectedReviewButton', 'deleteAllReviewButton'].forEach(id => q('div', more).append(document.getElementById(id)));
  document.getElementById('deleteSelectedReviewButton')?.classList.add('danger-divider');
  const closeReviewMore = () => { more.open = false; };
  q('div', more).addEventListener('click', (event) => {
    if (event.target.closest('button')) closeReviewMore();
  });
  document.addEventListener('click', (event) => {
    if (more.open && !more.contains(event.target)) closeReviewMore();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && more.open) closeReviewMore();
  });
  const reviewFilters = create('div', 'review-filter-tools');
  reviewFilters.append(q('.review-filter-row', root), q('.review-scope-filters', root));
  q('.review-toolbar', root).after(reviewFilters);
  q('#productUploadTitle').textContent = '商品原图';
  q('.product-upload-panel p', root).id = 'uploadHelpText';
  const help = create('button', 'ghost upload-help', '?'); help.type = 'button'; help.setAttribute('aria-label', '查看原图上传说明'); help.setAttribute('aria-expanded', 'false'); help.setAttribute('aria-controls', 'uploadHelpText');
  q('#productUploadTitle').append(help); q('#uploadHelpText').hidden = true;
  help.addEventListener('click', () => { const text = q('#uploadHelpText'); text.hidden = !text.hidden; help.setAttribute('aria-expanded', String(!text.hidden)); });

  // Keep essential review information visible; expand secondary fields on demand.
  const originalReviewQueue = renderReviewQueue;
  renderReviewQueue = function(...args) {
    const result = originalReviewQueue(...args);
    const byId = new Map((state.review?.items || []).map(item => [String(item.job_id),item]));
    els.reviewItems.querySelectorAll('.review-item').forEach(card => {
      const item = byId.get(card.dataset.jobId); if (!item) return;
      const title = q('.review-main strong',card);
      title.textContent = `${item.product_name || '-'} · ${reviewViewLabel(item.view || '')}`;
      const details = create('details','review-extra','<summary aria-label="图片详情">详情</summary>');
      [q('.review-main>span',card),q('.review-card-meta',card)].filter(Boolean).forEach(node=>details.append(node));
      const foot=q('.review-card-foot',card), stateRow=q('.review-card-state',card);
      const taskTag=q('span[title]',foot); if(taskTag)stateRow.prepend(taskTag);
      details.append(foot);stateRow.append(details);
      details.addEventListener('click',event=>event.stopPropagation());
      details.addEventListener('keydown',event=>event.stopPropagation());
      card.addEventListener('click',event=>{if(!event.target.closest('button,input,label,summary')&&window.getSelection()?.toString())event.stopImmediatePropagation();},true);
    });
    return result;
  };

  function setView(view) {
    if (!Object.hasOwn(viewNames, view)) return;
    closeReviewMore();
    layout.view = view;
    notice.hidden = view === 'tasks' || !els.summary.textContent.trim() || !els.summary.classList.contains('visible');
    [[els.reviewQueue,'review'],[tasks,'tasks'],[products,'products']].forEach(([node,key]) => { node.hidden = key !== view; });
    document.querySelectorAll('[data-work-view]').forEach(button => {
      const selected = button.dataset.workView === view;
      button.classList.toggle('active', selected); button.setAttribute('aria-pressed', String(selected));
    });
  }
  document.querySelectorAll('[data-work-view]').forEach(button => button.addEventListener('click', () => setView(button.dataset.workView)));
  function refreshCompact() {
    const models = selectedModelItems(), scenes = selectedSceneItems(), views = selectedOutputViews();
    const selected = state.products.filter(product => state.selectedProducts.has(productSelectionKey(product)) && product.complete).length;
    const count = selected * models.length * scenes.length * views.length;
    const modelLabel = models.length ? models.map(item => item.label || item.name || modelSelectionKey(item)).join('、') : '未选模特';
    const sceneLabel = scenes.length ? scenes.map(item => item.label || item.name).join('、') : '未选场景';
    const engine = selectedModelSelection().label;
    const promptVer = els.promptVersionSelect?.value === 'v5.1.5' ? 'Prompt v5.1.5' : 'Prompt v6.0';
    q('.command-selection').innerHTML = [
      ['models', modelLabel, '点击选择模特'],
      ['scenes', sceneLabel, '点击选择场景'],
      ['settings', engine, '点击修改生图模型与设置'],
      ['settings', promptVer, '点击切换提示词版本'],
      ['settings', els.arkAspectRatio.value, '点击修改出图比例'],
      ['settings', views.map(view => OUTPUT_VIEW_LABELS[view]).join(' · ') || '未选角度', '点击修改出图角度'],
    ].map(([action, text, hint]) => `<button type="button" class="command-chip" data-command-action="${action}" title="${escapeHtml(`${hint}：${text}`)}">${escapeHtml(text)}</button>`).join('');
    document.querySelectorAll('[data-product-total]').forEach(node => { node.textContent = state.products.length; });
    q('[data-view-count="products"]', tabs).textContent = state.products.length;
    q('[data-view-count="review"]', tabs).textContent = state.review?.summary?.total || 0;
    q('[data-view-count="tasks"]', tabs).textContent = state.imagegenTasks.length;
    q('.settings-total').textContent = `已选商品 ${selected} 款 · 模特 ${models.length} 个 · 场景 ${scenes.length} 个 · 角度 ${views.length} 个 / 共 ${count} 张`;
    q('#settingsAccountLabel').textContent = `当前账号 ${accountDisplayName(state.account) || '未登录'} · ${state.imageProviderConfig?.providers?.[selectedImageProvider()]?.bound ? '密钥已保存' : '需配置密钥'}`;
    generateButton.textContent = count ? `开始出图（${count} 张）` : '开始出图';
    ratioSection.querySelectorAll('[data-ratio]').forEach(button=>{const active=button.dataset.ratio===els.arkAspectRatio.value;button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));});
  }
  function snapshot() { return { models: new Set(state.selectedModels), scenes: new Set(state.selectedScenes), provider: selectedImageProvider(), model: els.arkModelInput.value, promptVersion: els.promptVersionSelect?.value || 'v6.0', ratio: els.arkAspectRatio.value, views: selectedOutputViews() }; }
  function restore(saved) {
    state.selectedModels = new Set(saved.models); state.selectedScenes = new Set(saved.scenes);
    els.imageProviderSelect.value = saved.provider; els.arkModelInput.value = saved.model; if (els.promptVersionSelect) els.promptVersionSelect.value = saved.promptVersion || 'v6.0'; els.arkAspectRatio.value = saved.ratio;
    els.outputViewInputs.forEach(input => { input.checked = saved.views.includes(input.value); }); state.selectedViews = new Set(saved.views);
    renderImageProviderStatus(); renderModels(); renderScenes(); renderProductionMetrics(); renderProductionReadiness(); refreshCompact();
  }
  function focusable(container) { return [...container.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex="0"]')].filter(node => node.getClientRects().length); }
  function modalKey(event, container, cancel) {
    if (event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); cancel(); return; }
    if (event.key !== 'Tab') return;
    const nodes = focusable(container), first = nodes[0], last = nodes.at(-1);
    if (!first) return;
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }
  function openSettings() {
    if (layout.draft || layout.saving) return;
    layout.returnFocus = document.activeElement; layout.draft = snapshot();
    settings.classList.remove('hidden'); root.inert = true; document.body.classList.add('layout-modal-open');
    q('#settingsError').hidden = true; refreshCompact(); q('[data-settings-cancel]', settings).focus();
  }
  function finishSettings(commit = false) {
    if (layout.saving) return;
    if (!commit && layout.draft) restore(layout.draft);
    layout.draft = null; settings.classList.add('hidden'); root.inert = false; document.body.classList.remove('layout-modal-open');
    if (layout.returnFocus?.isConnected) layout.returnFocus.focus({preventScroll:true});
  }
  async function saveSettings() {
    if (!layout.draft || layout.saving) return;
    layout.saving = true;
    const locked = [...settings.querySelectorAll('button,input,select')].map(node => [node,node.disabled]);
    locked.forEach(([node]) => { node.disabled = true; });
    const complete = q('#completeGenerationSettings'); complete.disabled = true; complete.textContent = '正在保存…';
    settings.querySelectorAll('[data-settings-cancel]').forEach(button => { button.disabled = true; });
    try {
      const sel = selectedModelSelection();
      if (sel.provider !== layout.draft.provider || els.arkModelInput.value !== layout.draft.model) {
        const payload = await requestJson('/api/image-provider-selection', {method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({provider:sel.provider,arkModel:sel.arkModel})});
        applyImageProviderConfig(payload.image_provider_config);
      }
      layout.saving = false; finishSettings(true); refreshCompact();
    } catch (error) {
      q('#settingsError').textContent = `设置未保存：${error.message}`; q('#settingsError').hidden = false;
    } finally {
      layout.saving = false; locked.forEach(([node,disabled]) => { node.disabled = disabled; }); complete.disabled = false; complete.textContent = '完成设置';
      settings.querySelectorAll('[data-settings-cancel]').forEach(button => { button.disabled = false; });
    }
  }
  q('.command-selection').addEventListener('click', event => {
    const chip = event.target.closest('[data-command-action]');
    if (!chip) return;
    const action = chip.dataset.commandAction;
    if (action === 'models') openPickerDialog(els.modelPickerDialog);
    else if (action === 'scenes') openPickerDialog(els.scenePickerDialog);
    else openSettings();
  });
  q('#openGenerationSettings').addEventListener('click', openSettings);
  q('#completeGenerationSettings').addEventListener('click', saveSettings);
  settings.querySelectorAll('[data-settings-cancel]').forEach(button => button.addEventListener('click', () => finishSettings()));
  settings.addEventListener('click', event => { if (event.target === settings) finishSettings(); });
  settings.addEventListener('keydown', event => { if (!layout.picker) modalKey(event, q('.settings-card'), finishSettings); });
  settings.addEventListener('change', event => {
    if (![els.imageProviderSelect,els.arkModelInput].includes(event.target)) { refreshCompact(); return; }
    event.stopImmediatePropagation();
    const sel = selectedModelSelection();
    if (els.imageProviderSelect) els.imageProviderSelect.value = sel.provider;
    refreshCompact();
  }, true);

  // Picker changes are drafts; cancelling restores selections without losing filters or page state.
  const originalOpenPicker = openPickerDialog, originalClosePicker = closePickerDialog;
  const pickerOptions = new Map();
  [els.modelPickerDialog,els.scenePickerDialog].forEach(dialog => {
    const isScene = dialog === els.scenePickerDialog, kind = isScene ? 'scene' : 'model';
    const toolbar = create('div', 'layout-picker-tools', `<input type="search" aria-label="搜索${isScene ? '场景名称或编号' : '模特名称'}" placeholder="搜索${isScene ? '场景名称 / 编号' : '模特名称'}" /><span class="layout-picker-count"></span>`);
    if (isScene) {
      const owner = create('select', 'layout-scene-owner admin-only'); owner.setAttribute('aria-label','场景所属'); toolbar.insertBefore(owner,q('span',toolbar));
    }
    q('.picker-card', dialog).insertBefore(toolbar, isScene ? els.scenes : els.models);
    const footer = create('footer','layout-picker-footer','<div class="layout-selected-chips"></div><div class="layout-picker-footer-actions"><button type="button" class="ghost" data-picker-cancel>取消</button></div>');
    const done = isScene ? els.closeScenePicker : els.closeModelPicker; q('.layout-picker-footer-actions',footer).append(done); done.textContent = '完成选择'; done.classList.add('primary');
    const close = create('button','ghost','关闭'); close.type='button'; close.addEventListener('click',() => closePickerDialog(dialog)); q('.picker-actions',dialog).append(close);
    q('.picker-card',dialog).append(footer);
    const entry = {kind,toolbar,footer,query:'',owner:'all'}; pickerOptions.set(dialog,entry);
    q('input',toolbar).addEventListener('input',event => { entry.query=event.target.value; if(isScene)renderScenes(); else renderModels(); });
    q('select',toolbar)?.addEventListener('change',event => { entry.owner=event.target.value; renderScenes(); });
    q('[data-picker-cancel]',footer).addEventListener('click',()=>closePickerDialog(dialog));
    done.addEventListener('click',event => { event.preventDefault(); event.stopImmediatePropagation(); closePickerDialog(dialog,true); },true);
    dialog.addEventListener('keydown',event => modalKey(event,q('.picker-card',dialog),()=>closePickerDialog(dialog)));
    footer.addEventListener('click',event => {
      const button=event.target.closest('[data-remove-selection]'); if(!button)return;
      if(isScene)state.selectedScenes.delete(button.dataset.removeSelection);else state.selectedModels.delete(button.dataset.removeSelection);
      if(isScene)renderScenes();else renderModels(); renderProductionMetrics();
    });
  });
  function refreshPicker(dialog) {
    const entry=pickerOptions.get(dialog); if(!entry)return;
    const items=entry.kind==='scene'? selectedSceneItems(): selectedModelItems();
    q('.layout-selected-chips',entry.footer).innerHTML = `<span>已选 ${items.length} 个</span>`+items.map(item=>`<button type="button" class="ghost" data-remove-selection="${escapeHtml(entry.kind==='scene'?item.name:modelSelectionKey(item))}" aria-label="移除${escapeHtml(item.label||item.name)}">${escapeHtml(item.display_label||item.label||item.name)} ×</button>`).join('');
    const grid=entry.kind==='scene'?els.scenes:els.models;
    q('.layout-picker-count',entry.toolbar).textContent = `显示 ${grid.querySelectorAll('[data-scene], [data-model]').length} 个`;
  }
  openPickerDialog = function(dialog) {
    if(layout.picker)return;
    const entry=pickerOptions.get(dialog); if(!entry) return originalOpenPicker(dialog);
    layout.picker={dialog,models:new Set(state.selectedModels),scenes:new Set(state.selectedScenes),focus:document.activeElement};
    entry.query=''; entry.owner='all'; q('input',entry.toolbar).value='';
    const owner=q('select',entry.toolbar);
    if(owner){owner.innerHTML='<option value="all">全部所属</option><option value="shared">共用场景</option>'+[...new Set(state.scenes.filter(item=>item.access_scope==='exclusive').map(item=>item.owner_username).filter(Boolean))].map(name=>`<option value="owner:${escapeHtml(name)}">${escapeHtml(name)}专属</option>`).join('');owner.value='all';}
    if(entry.kind==='scene')renderScenes();else renderModels();
    originalOpenPicker(dialog); q('.settings-card',settings).inert = true; root.inert = true;
    document.body.classList.add('layout-modal-open'); q('input',entry.toolbar).focus(); refreshPicker(dialog);
  };
  closePickerDialog = function(dialog,commit=false) {
    const active=layout.picker;
    if(active?.dialog===dialog){
      if(!commit){state.selectedModels=new Set(active.models);state.selectedScenes=new Set(active.scenes);}
      layout.picker=null; q('.settings-card',settings).inert=false; root.inert=Boolean(layout.draft);
      if(!layout.draft)document.body.classList.remove('layout-modal-open');
      renderModels();renderScenes();renderProductionMetrics();renderProductionReadiness();
      if(active.focus?.isConnected)active.focus.focus({preventScroll:true});
    }
    originalClosePicker(dialog);
  };
  const originalScenes=renderScenes, originalModels=renderModels;
  renderScenes = function() {
    const entry=pickerOptions.get(els.scenePickerDialog);
    const saved=state.scenes;
    try {if(entry)state.scenes=filteredSceneLibrary(saved,isAdminAccount()?entry.owner:'all',entry.query);originalScenes();}
    finally{state.scenes=saved;}
    els.scenes.querySelectorAll('[data-scene]').forEach(button=>{button.setAttribute('aria-pressed',String(state.selectedScenes.has(button.dataset.scene)));});
    refreshPicker(els.scenePickerDialog);
  };
  renderModels = function() {
    const entry=pickerOptions.get(els.modelPickerDialog), saved=state.models;
    try {if(entry?.query){const key=entry.query.toLocaleLowerCase();state.models=saved.filter(item=>[item.label,item.name,item.id].join(' ').toLocaleLowerCase().includes(key));}originalModels();}
    finally{state.models=saved;}
    els.models.querySelectorAll('[data-model]').forEach(button=>{button.setAttribute('aria-pressed',String(state.selectedModels.has(button.dataset.model)));});
    refreshPicker(els.modelPickerDialog);
  };
  els.selectAllScenes.addEventListener('click',event=>{
    event.preventDefault();event.stopImmediatePropagation();
    const visible=[...els.scenes.querySelectorAll('[data-scene]')].map(button=>button.dataset.scene);
    const all=visible.length&&visible.every(name=>state.selectedScenes.has(name));
    visible.forEach(name=>all?state.selectedScenes.delete(name):state.selectedScenes.add(name));renderScenes();renderProductionMetrics();renderProductionReadiness();
  },true);
  // Hook existing render points, without polling, re-fetching or altering review state.
  for (const name of ['renderProductionMetrics','updateReview','updateImagegenTasks','renderImageProviderStatus','updateImagegenPrimaryButton']) {
    const previous=window[name]; if(typeof previous!=='function')continue;
    window[name]=function(...args){const result=previous.apply(this,args);refreshCompact();return result;};
  }
  const originalHighlight=highlightImagegenTarget;
  highlightImagegenTarget=function(target){if(settings.contains(target))openSettings();else if(products.contains(target))setView('products');originalHighlight(target);};
  const originalOpenTab=openTab;
  openTab=function(...args){if(layout.draft&&!layout.saving)finishSettings();originalOpenTab(...args);};
  new MutationObserver(()=>{
    const text=els.summary.textContent.trim();
    notice.hidden=!text||!els.summary.classList.contains('visible')||layout.view==='tasks';
    notice.textContent=text;
  }).observe(els.summary,{childList:true,subtree:true,attributes:true,attributeFilter:['class']});
  setView('review');refreshCompact();
  window.petcircleReviewLayout={openSettings,cancelSettings:finishSettings,saveSettings,setView,refreshCompact};
})();
