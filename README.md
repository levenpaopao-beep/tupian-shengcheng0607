# 宠物服装 AI 出图单机工具

## PETCIRCLE 工作台整合配置

正式服务使用以下环境变量接入统一账号；密钥只放服务器环境，不提交仓库：

```text
PET_IMAGE_TOOL_ACCOUNT_MODE=required
PET_IMAGE_TOOL_WORKBENCH_ONLY=1
PET_IMAGE_TOOL_OPERATOR_ACCOUNTS_PATH=/opt/petcircle/current/基础数据库/operator_accounts.json
PETCIRCLE_AI_HANDOFF_SECRET=<与工作台相同的随机密钥>
PETCIRCLE_WORKBENCH_URL=<正式工作台地址>
```

统一模式下只按账号的 `ai` 模块权限进入。历史用户按同名账号复用原用户编号；余额和收支表仅归档保留，不参与生成，费用只按参考单价预估。

这是一个本地人工选配驱动的宠物服装电商出图工具。程序把人工选择的模特和场景、产品素材校验、真狗穿着锚定、Prompt 拼接、本地工作流执行、命名归档和日志记录串成一条固定流水线。

## 2026-06-17 / 2026-06-18 更新标注

- 正式版固定使用 `8765` 端口；开发版通过 `scripts/dev_app.command` 使用 `8766` 端口，避免影响正在工作的成品版。
- 正式出图入口统一为网页内AI 生图 直连任务，旧清单批量入口已从网页操作流移除。
- 出图比例支持 `1:1`、`3:4`、`4:3`、`9:16`、`16:9` 预设，并自动同步AI绘图接口尺寸参数。
- 产品目录和输出目录支持 macOS 原生文件夹选择弹窗，不再只能手动输入路径。
- 模特/场景管理按钮会自动关闭顶层选择浮窗，再进入管理页面。
- 模特预设已补充品种级毛发、五官和身形约束提示词，用于稳定猫狗模特身份和体型。
- 商品归类已补强：商品名或 `subcategory` 中包含“圆领衫”时统一归一化为规则表里的 `圆领衫`；`咖条爱心圆领衫-粉` 不再作为完整 subcategory 直接匹配规则。
- Web UI 旧错误提示已补充：如果页面仍报旧规则错误，可双击项目根目录的 `重启 Web UI.command` 重启服务后继续。
- 产品前后锚定已改为真狗穿着图优先：先看 `model_front/back/side` 判断狗狗朝向和装饰位置，再用同视角架子图 / 平铺图补细节；真狗当前视角没有的大蝴蝶结、D 环、牵引孔等背面装饰不得挪到狗狗胸前。
- 模特和场景选择已改为完全人工选配：选哪个模特、哪个场景，就按该组合生成；旧的品类适配、品种禁用和场景推荐规则只作为人工参考，不再自动拦截。

## 当前版本包含

- 规则 Markdown 解析与缓存
- CSV 产品表读取与缓存
- 模特库 / 场景库 / 6 张输入图索引
- 模特风格解析库 / 场景风格解析库 JSON 注入
- 本地资产解析库 JSON 生成 / 补齐
- 素材存在性、视角冲突、产品一致性和库外资产拦截
- 正面 / 背面 / 侧面三视角任务编排与锚定规则注入
- 手动多选模特和场景，支持多个模特匹配多个场景并线生成
- 单产品 / 批量预检报告
- 输出图 QA 扫描与人工审核清单
- 输出图与产品参考图本地相似度检测
- 网页审核队列，支持通过 / 返修 / 重出状态写回
- 重出队列执行，按审核清单中的 `regenerate` 项单独重跑
- 历史审核清单重出时支持场景别名映射到当前场景库资产
- AI 生图 网页直接出图主入口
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

## 日常开发模式

日常改界面、改交互、改功能时，默认运行源码开发版，不重新生成 Mac App。

双击运行：

```text
scripts/dev_app.command
```

开发版固定使用测试端口：

```text
http://127.0.0.1:8766/
```

或在终端运行：

```bash
PET_IMAGE_TOOL_APP_PORT=8766 PYTHONPATH=. ./.venv/bin/python -m pet_image_tool --ui
```

只有在要交付给别人双击使用、留正式版本、或做最终验收时，才重新打包 `.app`。正式版固定使用端口：

```text
http://127.0.0.1:8765/
```

`build/`、`dist/`、`*.app/`、虚拟环境、日志、输出图片、素材图片和整理出来的图片目录都属于本地产物，不作为代码上传到 git。

## 启动桌面界面

在安装好 `PySide6` 后运行：

```bash
./.venv/bin/python -m pet_image_tool --ui
```

## 启动网页版界面

网页版界面使用本地 HTTP 服务，不联网、不上传素材，继续读取 `config/app.yaml` 里的模特库、场景库、工作流和输出目录。

```bash
./.venv/bin/python -m pet_image_tool --web --web-port 8766
```

打开：

```text
http://127.0.0.1:8766/
```

网页里可以：

- 填入产品根目录并扫描产品文件夹
- 查看 `product_front / product_back / product_side / model_front / model_back / model_side` 是否齐全
- 从弹出选择页多选模特
- 从弹出选择页多选场景，所有场景都可手动选择并强制生成
- 点击AI 生图，按多个模特 × 多个场景 × 三视角生成
- 点击生成审核清单，扫描输出图并标记待人工审核或需重出
- 在审核队列中逐图标记通过、返修或重出，状态写回 `review_manifest.json`
- 用细节、版型、视角、模特、场景按钮切换人工质检维度
- 点击导出 CSV，把当前审核清单导出为表格并打开
- 点击执行重出队列，只重新提交被标记为重出的输出项

## 公网部署

网络带计费模式推荐使用阿里云 ECS + 阿里云域名/DNS + HTTPS + PostgreSQL/RDS。部署模板和操作清单见：

```text
deploy/alicloud/README.md
```

上传仓库前只提交必要代码和部署模板；不要提交图片产物、打包产物、虚拟环境、`.env`、本地数据库、`outputs/`、`logs/`、`build/`、`dist/` 等运行产物。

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

## AI 生图 直连出图

当前版本已移除 ComfyUI 出图入口，网页正式出图主流程为AI 生图 直连任务。任务仍会在本地记录产品、模特、场景、`model_view`、`product_anchor_view`、完整 Prompt、产品锚定图 / 模特视角图 / 场景参考图和目标输出路径，方便刷新落图、补图和导入审核。

注意：`model_view` 表示狗狗朝向；狗狗正面就是有脸的部分，使用 `product_front`；狗狗背面就是看不到脸、只看到后脑勺和背部的部分，使用 `product_back`，D 环、牵引孔、大蝴蝶结和背部装饰必须归到背面。任务会先引用真狗穿着图，再引用同视角产品架子/平铺图补充细节。

生成后的图片在网页任务列表栏点击“导入到审核”，系统会同步写入审核清单和 CSV 所需字段。

也可以直接做生产就绪检查。它会同时核对配置、产品输入图、工作流、模特库、场景库、任务数量和当前引擎预检：

```bash
PYTHONPATH=. ./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --readiness-check \
  --product "彩虹流苏小背心" \
  --input-root "sample_inputs/彩虹流苏小背心"
```

## 切到 OpenAI Image 工作流

如果要使用 OpenAI Image API 编辑接口，可以切到内置模板：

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
清单同时记录生成引擎、出图任务提示词摘要、参考图路径和产品语义待检维度：颜色、图案、版型、材质、结构细节。当前这些维度默认标记为 `manual_review_required`，用于人工质检和后续接入视觉模型评分。网页审核卡片会显示生成引擎和语义待检项，方便区分AI直连任务与历史记录。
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

```
