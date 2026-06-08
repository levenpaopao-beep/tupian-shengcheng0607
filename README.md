# 宠物服装 AI 出图单机工具

这是一个本地规则驱动的宠物服装电商出图工具。程序把规则解析、产品匹配、素材校验、任务编排、本地工作流执行、命名归档和日志记录串成一条固定流水线。

## 当前版本包含

- 规则 Markdown 解析与缓存
- CSV 产品表读取与缓存
- 模特库 / 场景库 / 6 张输入图索引
- 模特风格解析库 / 场景风格解析库 JSON 注入
- 本地资产解析库 JSON 生成 / 补齐
- 合规拦截规则
- 正面 / 背面 / 侧面三视角任务编排与锚定规则注入
- 手动选择模特和场景，支持场景库内任意场景强制生成
- 单产品 / 批量预检报告
- 输出图 QA 扫描与人工审核清单
- 输出图与产品参考图本地相似度检测
- 网页审核队列，支持通过 / 返修 / 重出状态写回
- 重出队列执行，按审核清单中的 `regenerate` 项单独重跑
- 历史审核清单重出时支持场景别名映射到当前场景库资产
- OpenAI Image API 编辑工作流适配器
- 首个 `ComfyUI HTTP` 工作流模板契约
- 正式商用品质出图口径以用户指定的 `$imagegen` 为准，ComfyUI starter 仅用于本地链路冒烟
- 串行执行与单次重试熔断
- SQLite 运行日志
- PySide6 桌面界面骨架
- 本地网页版操作台
- 批量产品文件夹扫描与命令行执行入口
- 一键初始化工作区目录

## 目录约定

- `config/app.yaml`：本地配置文件
- `pet_image_tool/`：核心程序
- `workflows/`：工作流模板
- `outputs/<货品名称>/<模特品种>/`：生成结果
- `logs/`：运行日志

## 启动前准备

1. 先运行一键初始化，自动创建缺失目录
2. 按你的真实路径检查 `config/app.yaml`
3. 准备产品表 CSV
4. 准备模特库目录和场景模板目录
5. 每次任务准备 6 张输入图，命名固定为：
   - `product_front.png`
   - `product_back.png`
   - `product_side.png`
   - `model_front.png`
   - `model_back.png`
   - `model_side.png`

## 依赖

当前环境已验证核心逻辑可用的依赖：

- Pillow

桌面界面启动还需要：

- PySide6

建议使用与你当前桌面线程一致的 Python 运行时安装依赖后再启动界面。

## 测试

```bash
PYTHONPATH=. ./.venv/bin/python -m pytest tests/test_pipeline.py tests/test_web_app.py -q
```

## 启动桌面界面

在安装好 `PySide6` 后运行：

```bash
./.venv/bin/python -m pet_image_tool --ui
```

## 启动网页版界面

网页版界面使用本地 HTTP 服务，不联网、不上传素材，继续读取 `config/app.yaml` 里的模特库、场景库、工作流和输出目录。

```bash
./.venv/bin/python -m pet_image_tool --web --web-port 8765
```

打开：

```text
http://127.0.0.1:8765/
```

网页里可以：

- 填入产品根目录并扫描产品文件夹
- 查看 `product_front / product_back / product_side / model_front / model_back / model_side` 是否齐全
- 从本地模特库单选模特
- 从本地场景库多选场景，所有场景都可手动选择并强制生成
- 点击开始生成，调用现有本地批量出图流程
- 点击生成审核清单，扫描输出图并标记待人工审核或需重出
- 在审核队列中逐图标记通过、返修或重出，状态写回 `review_manifest.json`
- 用细节、版型、视角、模特、场景按钮切换人工质检维度
- 点击导出 CSV，把当前审核清单导出为表格并打开
- 点击执行重出队列，只重新提交被标记为重出的输出项

## 一键初始化

会自动创建这些日常目录（如果缺失）：

- `prepared_inputs/`
- `batch_inputs_raw/`
- `batch_inputs_ready/`
- 日志目录
- 输出目录
- 工作流目录

执行：

```bash
./.venv/bin/python -m pet_image_tool --init-workspace
```

## 生成或补齐资产解析库

低频建库时可扫描当前配置中的模特库和场景库，生成或补齐：

- `模特风格解析库.json`
- `场景风格解析库.json`

已有条目会保留，只给缺失资产追加默认 Prompt 和稳定性约束。

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --build-asset-libraries
```

## 新建 / 删除场景和模特预设

新建场景预设时，传入一张或多张场景参考图。程序会在场景库下创建同名目录，写入 `manifest.json`、背景图副本和 `thumbnail.png`，并生成只描述场景环境的 Prompt。

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --add-scene "新中式客厅" \
  --scene-category "室内" \
  --scene-note "浅木地板、米白墙面、柔和窗光" \
  --scene-image "/path/to/scene.jpg"

./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --delete-scene "新中式客厅"
```

新建模特预设时，传入模特参考图和品种信息。程序会在模特库下创建 `物种/品种/模特名/`，写入 `manifest.json`、`reference.png` 和 `thumbnail.png`，并生成固定身份 Prompt。

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --add-model "奶油贵宾固定模特" \
  --model-species "dog" \
  --model-breed "贵宾" \
  --model-note "奶油色卷毛，正面五官清晰" \
  --model-image "/path/to/model.jpg"

./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --delete-model "奶油贵宾固定模特"
```

桌面界面也提供 `新建场景`、`删除场景`、`新建模特`、`删除模特` 按钮。删除会同步移除对应本地预设目录、manifest 和图片副本。

## 检测 ComfyUI

当前正式出图要求使用 `$imagegen`。以下 ComfyUI 能力只用于本地技术冒烟或备选验证，不作为最终商用品质模型。

当前 `$imagegen` 三视角样张已保存到：

```text
/Users/levenwong/Documents/ai 出图/彩虹流苏小背心/imagegen/
```

正式批量出图前，可以先导出 `$imagegen` 任务包。任务包为 JSONL，一行一个任务，包含产品、模特、场景、`model_view`、`product_anchor_view`、完整 Prompt、产品锚定图 / 模特视角图 / 场景参考图和目标输出路径。注意：`model_view` 表示狗狗朝向；`product_front` 表示服装外侧主展示面，通常在狗狗背面可见；`product_back` 表示服装内侧或胸腹贴身面，通常在狗狗正面可见。二者不能简单同名对应。

```bash
PYTHONPATH=. ./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --export-imagegen-jobs logs/imagegen_jobs.jsonl \
  --product "彩虹流苏小背心" \
  --input-root "sample_inputs/彩虹流苏小背心"
```

批量目录也可以直接导出：

```bash
PYTHONPATH=. ./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --export-imagegen-jobs logs/imagegen_batch_jobs.jsonl \
  --batch-root batch_inputs_demo
```

生成后的 `$imagegen` 图片可以导入审核清单和 CSV：

```bash
PYTHONPATH=. ./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --import-imagegen-output "/Users/levenwong/Documents/ai 出图/彩虹流苏小背心/imagegen/20260607-imagegen-彩虹流苏小背心-秋日街头-front.png" \
  --product "彩虹流苏小背心" \
  --model-breed "比熊" \
  --scene-id "秋日街头" \
  --view front \
  --input-root "sample_inputs/彩虹流苏小背心" \
  --imagegen-prompt-summary '$imagegen product-mockup, 彩虹流苏小背心, 秋日街头, preserve rainbow stripes, heart patch, D-ring and tassel/fringe details as view-appropriate; lock front/back/side view anchors.' \
  --imagegen-reference-image "sample_inputs/彩虹流苏小背心/product_back.png" \
  --imagegen-reference-image "sample_inputs/彩虹流苏小背心/model_front.png" \
  --imagegen-reference-image "/Users/levenwong/Documents/推荐场景/秋日街头.jpg"
```

如果你已经在本机启动了 ComfyUI，可以先检测：

```bash
./.venv/bin/python -m pet_image_tool --check-comfyui "http://127.0.0.1:8188"
```

检查 ComfyUI 是否已经装入 checkpoint：

```bash
./.venv/bin/python -m pet_image_tool --list-comfyui-models "http://127.0.0.1:8188"
```

也可以直接做生产就绪检查。它会同时核对配置、产品输入图、工作流、模特库、场景库、任务数量和当前引擎预检：

```bash
PYTHONPATH=. ./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --readiness-check \
  --product "彩虹流苏小背心" \
  --input-root "sample_inputs/彩虹流苏小背心"
```

当前验证过的 checkpoint 放置位置：

```text
runtime/ComfyUI/models/checkpoints/v1-5-pruned-emaonly-fp16.safetensors
```

下载源可使用 Hugging Face 原站或镜像：

```bash
curl -L --continue-at - \
  --output runtime/ComfyUI/models/checkpoints/v1-5-pruned-emaonly-fp16.safetensors \
  "https://hf-mirror.com/Comfy-Org/stable-diffusion-v1-5-archive/resolve/main/v1-5-pruned-emaonly-fp16.safetensors"
```

## 切到 Starter 工作流

把当前配置切到自带的 starter 模板：

```bash
./.venv/bin/python -m pet_image_tool --use-starter-workflow
```

桌面界面里也可以直接点：

- `检测 ComfyUI`
- `切到 Starter 工作流`

## 切到 OpenAI Image 工作流

如果要使用 OpenAI Image API 编辑接口，而不是 ComfyUI，可以切到内置模板：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --use-openai-image-workflow
```

运行前需要设置：

```bash
export OPENAI_API_KEY="你的 API Key"
```

如果没有设置 API key，预检和批量执行会提前拦截，不会逐任务重复调用。

模板位置：

```text
workflows/openai_image_edit_pet_scene.json
```

该模板会把当前视角产品图、当前视角模特图、场景图和模特参考图作为参考图片发送给 Image API，并复用本地规则、Prompt、正反面锚定、日志、审核和重出队列。

## 命令行单跑

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --product "彩虹流苏小背心" \
  --input-root "sample_inputs/彩虹流苏小背心"
```

真实工作流首次验证时建议先只跑 1 张，确认引擎、输出目录和审核清单都正常：

```bash
PYTHONPATH=. ./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --product "彩虹流苏小背心" \
  --input-root "sample_inputs/彩虹流苏小背心" \
  --max-jobs 1
```

## 先整理原始产品图

如果你的原始目录里还是 `PIC_XXXX.JPG` 这类自然文件名，可以先整理成程序标准输入：

```bash
./.venv/bin/python -m pet_image_tool \
  --prepare-raw "/原始产品目录/彩虹流苏小背心" \
  --prepared-root "/Users/levenwong/Documents/产品图片生成/sample_inputs"
```

程序会先生成 `view_report.json`，把每张图判定成：

1. `subject=product|model`
2. `view=front|side|back`

准备阶段的判定规则：

1. 先以实拍宠物模特图的面部和身体朝向判定 `front / side / back`
2. 再按服装自身实物面绑定产品图：`product_front` 为外侧主展示面，`product_back` 为内侧或胸腹贴身面，`product_side` 为侧面连接关系
3. 如果某个视角重复、缺失或冲突，直接拦截，不进入出图

当前代码保留了中文命名和旧字典序的兜底逻辑，目的是在视觉分类依赖不可用时仍能整理素材；正常生产应以 `view_report.json` 的视觉判定结果为准。

## 命令行批跑

批量目录结构示例：

```text
batch_root/
  产品A/
    product_front.png
    product_back.png
    product_side.png
    model_front.png
    model_back.png
    model_side.png
  产品B/
    ...
```

执行：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --batch-root "/path/to/batch_root"
```

## 输出审核清单

出图后可扫描运行日志中的输出路径，生成 `logs/review_manifest.json`。清单会检查输出文件是否存在、图片是否可读取、尺寸是否达到阈值，并可按当前视角产品参考图计算本地相似度，把结果分成 `pending_review` 和 `needs_regeneration`。
清单同时记录生成引擎、`$imagegen` 提示词摘要、参考图路径和产品语义待检维度：颜色、图案、版型、材质、结构细节。当前这些维度默认标记为 `manual_review_required`，用于人工质检和后续接入视觉模型评分。网页审核卡片会显示生成引擎和语义待检项，方便区分 `$imagegen` 样张与旧 pipeline 记录。
网页操作台会读取同一份清单，并支持把单张图写回为 `approved`、`revision` 或 `regenerate`。
被标记为 `regenerate` 的条目可以单独重跑，系统会根据清单里的产品、模特、场景、视角和输入目录还原任务。历史清单中的场景名如果已经被资产库规范化，重出时会尝试用内置别名映射到当前可用场景；普通手动选场景仍要求资产库中存在同名场景。
如果本机已安装视觉分类依赖，可额外启用正面 / 背面 / 侧面视觉锚定检查。该检查会把生成图识别为 `model front/back/side`，与当前任务视角不一致时标记为需重出。

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --audit-outputs
```

如果需要调整尺寸阈值：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --audit-outputs \
  --min-output-width 1024 \
  --min-output-height 1024 \
  --min-product-similarity 0.45
```

启用视觉锚定检查：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --audit-outputs \
  --audit-view-anchors
```

导出给运营复核的 CSV：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --export-review-csv
```

执行重出队列：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --regenerate-review-items
```

默认只重跑人工标记为 `regenerate` 的条目。如果要把自动审核判定为 `needs_regeneration` 的条目也一起重跑：

先预览将要重出的范围：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --preview-review-regeneration \
  --include-auto-failed-review-items \
  --max-review-regeneration-items 1
```

确认范围后执行：

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --regenerate-review-items \
  --include-auto-failed-review-items \
  --max-review-regeneration-items 1 \
  --audit-view-anchors
```

## 桌面界面批跑

在桌面界面中：

1. 填好规则、ERP、模特库、场景库、输出目录
2. 如有原始产品图目录，先填 `原始产品图目录` 和 `整理后输入根目录`，点击 `整理原图`
3. 单产品可继续点 `预检任务` / `执行出图`
4. 批量时在 `批量产品根目录` 里选择你的批量目录
5. 点击 `批量执行`
6. 状态框会逐条显示每个产品是否成功、成功了多少个场景任务

## 切换到真实 ComfyUI

1. 启动你的 ComfyUI 服务
2. 可以直接从这个自带 starter 开始：
   - [workflows/comfyui_starter_pet_scene.json](/Users/levenwong/Documents/产品图片生成/workflows/comfyui_starter_pet_scene.json)
3. 把 `config/app.yaml` 里的 `workflow_template_path` 改成这个 starter 文件，或者把 starter 内容复制到你自己的工作流模板里
4. 如果要直接切换，把当前模板里的 `engine_mode` 设为 `comfyui_http`
5. 把 `prompt_template` 换成你实际工作流的节点输入结构
6. 保留这些占位符供程序注入：
   - `{{input.product_front}}`
   - `{{input.product_back}}`
   - `{{input.product_side}}`
   - `{{input.product_view}}`
   - `{{input.model_front}}`
   - `{{input.model_back}}`
   - `{{input.model_side}}`
   - `{{input.model_view}}`
   - `{{model.reference}}`
   - `{{model.prompt}}`
   - `{{model.constraints}}`
   - `{{scene.background}}`
   - `{{scene.prompt}}`
   - `{{scene.constraints}}`
   - `{{job.scene_id}}`
   - `{{job.product_name}}`
   - `{{job.view}}`
   - `{{prompt.positive}}`
   - `{{prompt.negative}}`
   - `{{anchor.rules}}`

## 切换到 OpenAI Image API

另一种引擎模式是：

```json
{
  "engine_mode": "openai_image_edit",
  "endpoint": "https://api.openai.com/v1/images/edits",
  "model": "gpt-image-1"
}
```

可参考 [workflows/openai_image_edit_pet_scene.json](/Users/levenwong/Documents/产品图片生成/workflows/openai_image_edit_pet_scene.json)。

### Starter 模板说明

这个 starter 是我为你现有项目自造的第一个 ComfyUI API 工作流骨架，特点是：

- 使用常见节点类型：`CheckpointLoaderSimple`、`CLIPTextEncode`、`LoadImage`、`EmptyLatentImage`、`KSampler`、`VAEDecode`、`SaveImage`
- 先把产品图、模特参考图、场景图三类输入位都固定下来
- 默认图质量不会直接等于最终商用品质，但它已经把“程序如何给 ComfyUI 喂数据”这件事定死了
- 如果你后面安装了 `IPAdapter`、参考图控制、局部重绘之类节点，可以在这个 starter 基础上替换或扩展
```
