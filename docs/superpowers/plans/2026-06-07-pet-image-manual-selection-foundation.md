# Pet Image Manual Selection Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the first executable foundation from the final specification: standalone rule templates and rule-validated manual model/scene selection.

**Architecture:** Keep the existing local pipeline shape. Add a small selection override dataclass, thread it from service to planner, validate overrides against existing compliance rules, and keep default behavior unchanged when no override is provided.

**Tech Stack:** Python dataclasses, unittest, PySide6 UI scaffold, Markdown rule documents.

---

### Task 1: Manual Selection Model And Planner Behavior

**Files:**
- Modify: `/Users/levenwong/Documents/产品图片生成/pet_image_tool/models.py`
- Modify: `/Users/levenwong/Documents/产品图片生成/pet_image_tool/planner.py`
- Test: `/Users/levenwong/Documents/产品图片生成/tests/test_pipeline.py`

- [ ] **Step 1: Write failing tests**

Add tests that prove manual model/scene selection is honored and still validated:

```python
def test_job_planner_honors_manual_model_and_scene_selection(self) -> None:
    loader = RuleLoader()
    rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
    catalog = ProductCatalog()
    product = catalog.get(self.product_csv, "SKU-001")
    registry = AssetRegistry()
    assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
    planner = JobPlanner()

    jobs = planner.plan(
        product,
        rules,
        assets,
        self.output_root,
        selection=RenderSelection(model_breed="贵宾", scene_names=["沙滩度假"]),
    )

    self.assertEqual(len(jobs), 1)
    self.assertEqual(jobs[0].model_breed, "贵宾")
    self.assertEqual(jobs[0].scene_id, "沙滩度假")
    self.assertEqual(jobs[0].locked_params["selection_mode"], "manual")


def test_job_planner_rejects_manual_selection_that_violates_rules(self) -> None:
    loader = RuleLoader()
    rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
    catalog = ProductCatalog()
    product = catalog.get(self.product_csv, "SKU-002")
    registry = AssetRegistry()
    assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
    planner = JobPlanner()

    with self.assertRaisesRegex(ValueError, "法斗|No available model"):
        planner.plan(
            product,
            rules,
            assets,
            self.output_root,
            selection=RenderSelection(model_breed="法斗", scene_names=["童趣室内游乐角"]),
        )
```

- [ ] **Step 2: Run tests and verify red**

Run:

```bash
PYTHONPATH=. ./.venv/bin/python -m pytest tests/test_pipeline.py::PipelineTestCase::test_job_planner_honors_manual_model_and_scene_selection tests/test_pipeline.py::PipelineTestCase::test_job_planner_rejects_manual_selection_that_violates_rules -q
```

Expected: fail because `RenderSelection` or `selection` is not defined.

- [ ] **Step 3: Implement selection model and planner support**

Add this dataclass to `models.py`:

```python
@dataclass(slots=True)
class RenderSelection:
    model_breed: str = ""
    scene_names: list[str] = field(default_factory=list)
```

Update `JobPlanner.plan(...)` to accept `selection: RenderSelection | None = None`, choose the selected breed when present, choose selected scenes when present, and write `selection_mode` into `locked_params`.

- [ ] **Step 4: Run focused tests and verify green**

Run the same command from Step 2.

Expected: both tests pass.

### Task 2: Service API Threading

**Files:**
- Modify: `/Users/levenwong/Documents/产品图片生成/pet_image_tool/service.py`
- Test: `/Users/levenwong/Documents/产品图片生成/tests/test_pipeline.py`

- [ ] **Step 1: Write failing service test**

Add:

```python
def test_pipeline_service_passes_manual_selection_to_planner(self) -> None:
    service = PipelineService()

    jobs = service.plan_jobs(
        self.config,
        self.input_root,
        "SKU-001",
        selection=RenderSelection(model_breed="贵宾", scene_names=["沙滩度假"]),
    )

    self.assertEqual(len(jobs), 1)
    self.assertEqual(jobs[0].model_breed, "贵宾")
    self.assertEqual(jobs[0].scene_id, "沙滩度假")
```

- [ ] **Step 2: Run test and verify red**

Run:

```bash
PYTHONPATH=. ./.venv/bin/python -m pytest tests/test_pipeline.py::PipelineTestCase::test_pipeline_service_passes_manual_selection_to_planner -q
```

Expected: fail because `plan_jobs` does not accept `selection`.

- [ ] **Step 3: Implement service threading**

Update `PipelineService.plan_jobs(...)` and `PipelineService.run(...)` to accept `selection: RenderSelection | None = None` and pass it to `JobPlanner.plan(...)`.

- [ ] **Step 4: Run focused test and verify green**

Run the same command from Step 2.

Expected: test passes.

### Task 3: UI Manual Selection Fields

**Files:**
- Modify: `/Users/levenwong/Documents/产品图片生成/pet_image_tool/ui.py`
- Test: `/Users/levenwong/Documents/产品图片生成/tests/test_pipeline.py`

- [ ] **Step 1: Write focused non-Qt helper test**

Add a small helper test for parsing manual fields without launching Qt:

```python
def test_ui_builds_manual_selection_from_plain_values(self) -> None:
    from pet_image_tool.ui import build_render_selection

    selection = build_render_selection("贵宾", "沙滩度假, 阳台绿植")

    self.assertEqual(selection.model_breed, "贵宾")
    self.assertEqual(selection.scene_names, ["沙滩度假", "阳台绿植"])
```

- [ ] **Step 2: Run test and verify red**

Run:

```bash
PYTHONPATH=. ./.venv/bin/python -m pytest tests/test_pipeline.py::PipelineTestCase::test_ui_builds_manual_selection_from_plain_values -q
```

Expected: fail because `build_render_selection` does not exist.

- [ ] **Step 3: Implement UI helper and fields**

Add `build_render_selection(model_breed: str, scene_names: str) -> RenderSelection | None` to `ui.py`. Add two UI fields: `manual_model_breed` and `manual_scene_names`. Pass the parsed selection into preview and run actions.

- [ ] **Step 4: Run focused test and verify green**

Run the same command from Step 2.

Expected: test passes.

### Task 4: Rule Template Documents

**Files:**
- Create: `/Users/levenwong/Documents/产品图片生成/正反面锚定标准.md`
- Create: `/Users/levenwong/Documents/产品图片生成/全局Prompt模板.md`

- [ ] **Step 1: Create front/back anchor template**

Create `正反面锚定标准.md` with sections for front, back, side, hard negative constraints, and prompt insertion rules.

- [ ] **Step 2: Create global prompt template**

Create `全局Prompt模板.md` with positive base template, product consistency rules, model consistency rules, scene rules, and global negative prompt.

- [ ] **Step 3: Verify documents exist and contain required sections**

Run:

```bash
rg -n "正面|背面|侧面|反向|负面|Prompt|产品一致性" 正反面锚定标准.md 全局Prompt模板.md
```

Expected: all key sections are present.

### Task 5: Full Verification

**Files:**
- Verify all changed files.

- [ ] **Step 1: Run full test suite**

Run:

```bash
PYTHONPATH=. ./.venv/bin/python -m pytest tests/test_pipeline.py -q
```

Expected: all tests pass.

- [ ] **Step 2: Inspect worktree status**

Run:

```bash
git status --short
```

Expected: only intended docs and source/test files are changed.

