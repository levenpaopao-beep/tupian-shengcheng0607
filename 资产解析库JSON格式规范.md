# 资产解析库 JSON 格式规范

> 用途：定义 `模特风格解析库.json` 和 `场景风格解析库.json` 的本地持久化格式。Codex 只在首次建库或新增资产时生成这些 JSON，量产阶段由本地程序直接读取。

## 1. 模特风格解析库

文件位置：

```text
模特图库/模特风格解析库.json
```

推荐格式：

```json
{
  "models": {
    "dachshund-main": {
      "positive_prompt": "固定腊肠犬模特，长身体短腿，毛色稳定，五官清晰，商业棚拍质感",
      "style_constraints": "保持同一只模特的五官、体型、毛发颜色、腿长比例和面部特征不变"
    },
    "poodle-main": {
      "positive_prompt": "固定贵宾犬模特，卷毛蓬松，体态轻盈，适合裙装和精致服饰",
      "style_constraints": "保持卷毛质感、面部比例、体型和毛色稳定"
    }
  }
}
```

字段说明：

1. `models`：模特解析条目集合。
2. `model_id` 键名：必须与对应 `manifest.json` 的 `model_id` 一致。
3. `positive_prompt`：模特专属正向 Prompt。
4. `style_constraints`：模特一致性约束，强调五官、体型、毛色、姿态稳定。

## 2. 场景风格解析库

文件位置：

```text
场景图库/场景风格解析库.json
```

推荐格式：

```json
{
  "scenes": {
    "阳台绿植": {
      "positive_prompt": "明亮阳台绿植场景，白色花架，多层绿植，米白墙面，清新居家电商摄影",
      "style_constraints": "窗边通透顺光，背景干净，产品主体清晰，不遮挡服装细节"
    },
    "沙滩度假": {
      "positive_prompt": "夏日沙滩度假场景，细黄沙，迷你遮阳伞，小椰树摆件，明亮清爽",
      "style_constraints": "柔化正午亮光，色彩干净，避免杂乱游客和无关道具"
    }
  }
}
```

字段说明：

1. `scenes`：场景解析条目集合。
2. `scene_id` 键名：必须与对应 `manifest.json` 的 `scene_id` 一致。
3. `positive_prompt`：场景专属正向 Prompt。
4. `style_constraints`：场景光线、构图、布景和禁用元素约束。

## 3. 兼容格式

程序也兼容列表格式，便于 Codex 批量输出：

```json
{
  "models": [
    {
      "model_id": "dachshund-main",
      "positive_prompt": "固定腊肠犬模特",
      "style_constraints": "保持毛色和体型稳定"
    }
  ]
}
```

```json
{
  "scenes": [
    {
      "scene_id": "阳台绿植",
      "positive_prompt": "明亮阳台绿植场景",
      "style_constraints": "窗边通透顺光"
    }
  ]
}
```

## 4. Prompt 注入位置

本地程序读取解析库后会注入以下任务参数：

```text
model_prompt
model_style_constraints
scene_prompt
scene_style_constraints
```

ComfyUI / ImageGen 工作流可使用以下占位符：

```text
{{model.prompt}}
{{model.constraints}}
{{scene.prompt}}
{{scene.constraints}}
```

## 5. 强制要求

1. 解析库只描述固定资产风格，不得写入单个产品的临时要求。
2. 模特解析必须强调固定形象复用，不得允许随机变脸、变毛色、变体型。
3. 场景解析必须强调光线、色调、布景和构图稳定，不得允许随机新增无关道具。
4. 新增资产时只追加或更新对应条目，不得重写无关资产。

