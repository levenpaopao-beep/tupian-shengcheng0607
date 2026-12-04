# 全局 Prompt 模板

> 用途：统一宠物服饰电商场景图的基础 Prompt、产品一致性约束、模特一致性约束、场景约束和全局负面词。量产阶段由本地程序拼接，不允许逐图自由改写。

## 1. 正向基础模板

```text
Generate a real ecommerce pet apparel photo.
Use only current task references: true-dog worn front, true-dog worn side, true-dog worn back, target model, target scene.
The current-view target model image controls pet identity, anatomy, body proportions, pose, joints, camera distance, subject scale and framing.
The current-view true-pet worn image controls garment only: color, print, cut, material, seams, D-rings, patches, hood, hem, sleeves, fit and wrinkles.
The target scene image controls only background, props, light and atmosphere.
Keep the dressed pet centered with four-side breathing room. Do not crop ears, paws, tail, hood, hem or key clothing details.
No border, frame, watermark, logo, signature, text overlay, cartoon, CG, plastic pet, flat fabric, invented garment graphics or scene props printed on clothing.
```

## 2. 产品一致性规则

1. 服装只以真狗正面、侧面、背面三张穿着图为产品锚点。
2. 颜色、图案、材质、裁剪、领口、袖口、下摆、帽子、扣件、口袋、缝线和穿着比例不得被新增、替换、镜像或错位。
3. 当前视角优先使用同视角真狗穿着图：正面看 `model_front`，侧面看 `model_side`，背面看 `model_back`。
4. 侧面或 45 度视角以 `model_side` 为第一锚点；只有侧向可见的背部区域可参考 `model_back` 补充背部图案、D 环、牵引孔和帽子后侧。
5. 背部图案、D 环、牵引孔、背部贴布和帽子后侧只能出现在背部或侧向可见的背部区域；正面任务如果这些元素只在背/侧背参考里出现，必须完全省略。
6. 服装必须保留实拍布料质感：自然褶皱、接缝阴影、针脚细节、面料纹理、受力压痕、厚薄和重力垂坠。

## 3. 模特一致性规则

1. 模特由人工选择；选择哪个固定模特，就按哪个模特生成。
2. 同一模特不得随机改变五官、毛色、体型和品种特征。
3. 系统不再根据产品品类自动判断“适合什么模特”，也不再用旧规则强制禁用某个品种；人工选择即为本次出图依据。
4. 模特库负责提供固定身份、同视角姿势、身体比例和画面比例参考，但不负责替用户做选品判断。

## 4. 场景与构图规则

1. 场景由人工选择；选择哪个场景，就按哪个场景生成。
2. 系统不再根据产品品类自动判断“适合什么场景”，也不再强制查询旧场景匹配规则。
3. 场景 Prompt 只用于保持已选场景的光线、道具、色调、背景布置和氛围稳定，不得改变宠物姿势、镜头距离、主体比例或画面占比。
4. 节日款是否使用节日场景，以人工选择为准；系统不得自动替换为“更适合”的场景。
5. 产品主体必须清晰可见，不能被道具、毛发或阴影大面积遮挡。

## 5. Prompt 拼接顺序

```text
任务目标
+ 当前视角目标模特的宠物与构图权限
+ 当前视角穿着图的服装权限
+ 目标场景权限
+ 当前材质/品种专项规则
+ 人工整改问题点
+ 精简负面 Prompt
```

## 6. 全局负面 Prompt

```text
low quality, blurry, watermark, text, logo, wrong product, changed clothing,
different print, missing print, wrong color, wrong fabric, wrong silhouette,
front back reversed, mirrored clothing, inside out clothing, distorted garment,
misplaced zipper, missing pocket, wrong collar, wrong sleeve opening,
twisted pet body, deformed pet face, extra legs, missing legs, wrong breed,
changed fur color, changed body shape, random model, cluttered background,
unrelated props, invalid holiday background, overexposed, underexposed,
plastic-looking fabric, flat fabric, painted fabric, 3D render look, waxy texture,
over-smoothed clothing, plastic-smooth clothing, rubbery texture, flat AI-rendered surface,
wrinkle-free unnatural cloth, missing seams, missing seam shadows, missing natural folds, missing fabric folds
```

中文负面约束：

```text
低质量，模糊，水印，文字，乱码，错误产品，服装被改款，
印花不同，印花缺失，颜色错误，材质错误，版型错误，
正反面颠倒，镜像服装，衣服翻面，服装变形，
拉链错位，口袋缺失，领口错误，袖口方向错误，
宠物身体扭曲，脸部变形，多腿，缺腿，品种错误，
毛色变化，体型变化，随机模特，背景杂乱，
无关道具，节日背景错误，过曝，欠曝，
塑料感面料，布料过平，绘画感面料，3D渲染感，蜡质质感，
橡胶质感，AI 渲染平面感，衣服过度磨皮，完全无褶皱，缺少缝线，缺少接缝阴影，缺少自然褶皱，缺少布料折痕
```
