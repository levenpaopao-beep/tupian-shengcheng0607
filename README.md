# 宠物服装 AI 出图单机工具

这是一个本地规则驱动的宠物服装电商出图工具。程序把规则解析、产品匹配、素材校验、任务编排、本地工作流执行、命名归档和日志记录串成一条固定流水线。

## 当前版本包含

- 规则 Markdown 解析与缓存
- CSV 产品表读取与缓存
- 模特库 / 场景库 / 6 张输入图索引
- 合规拦截规则
- 首个 `ComfyUI HTTP` 工作流模板契约
- 串行执行与单次重试熔断
- SQLite 运行日志
- PySide6 桌面界面骨架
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
PYTHONPATH=. /Users/levenwong/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 -m unittest tests.test_pipeline -v
```

## 启动桌面界面

在安装好 `PySide6` 后运行：

```bash
./.venv/bin/python -m pet_image_tool --ui
```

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

## 检测 ComfyUI

如果你已经在本机启动了 ComfyUI，可以先检测：

```bash
./.venv/bin/python -m pet_image_tool --check-comfyui "http://127.0.0.1:8188"
```

检查 ComfyUI 是否已经装入 checkpoint：

```bash
./.venv/bin/python -m pet_image_tool --list-comfyui-models "http://127.0.0.1:8188"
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

## 命令行单跑

```bash
./.venv/bin/python -m pet_image_tool \
  --config config/app.yaml \
  --product "彩虹流苏小背心" \
  --input-root "sample_inputs/彩虹流苏小背心"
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
2. 再把同视角的人形架产品图绑定到 `product_front / product_side / product_back`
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
   - `{{model.reference}}`
   - `{{scene.background}}`
   - `{{job.scene_id}}`
   - `{{job.product_name}}`

### Starter 模板说明

这个 starter 是我为你现有项目自造的第一个 ComfyUI API 工作流骨架，特点是：

- 使用常见节点类型：`CheckpointLoaderSimple`、`CLIPTextEncode`、`LoadImage`、`EmptyLatentImage`、`KSampler`、`VAEDecode`、`SaveImage`
- 先把产品图、模特参考图、场景图三类输入位都固定下来
- 默认图质量不会直接等于最终商用品质，但它已经把“程序如何给 ComfyUI 喂数据”这件事定死了
- 如果你后面安装了 `IPAdapter`、参考图控制、局部重绘之类节点，可以在这个 starter 基础上替换或扩展
```
