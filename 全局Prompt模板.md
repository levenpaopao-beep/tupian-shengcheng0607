# 全局 Prompt 模板

> 用途：统一宠物服饰电商场景图的基础 Prompt、产品一致性约束、模特一致性约束、场景约束和全局负面词。量产阶段由本地程序拼接，不允许逐图自由改写。

## 1. 正向基础模板

```text
Create a high-quality commercial ecommerce product photo of a pet wearing the referenced pet clothing.
The pet clothing must keep the same silhouette, color, fabric texture, print, cut, collar, sleeves, hem, pockets, zipper, buttons, straps, skirt layers, hood and all visible product details from the reference images.
The pet model must look natural, stable and consistent with the selected fixed model reference.
The clothing must fit naturally on the pet body, with realistic fabric tension, clean product visibility and professional ecommerce lighting.
Use the selected scene style, lighting, props and composition only.
No extra clothing design, no random accessories, no changed product structure.
```

## 2. 产品一致性规则

1. 服装颜色必须与产品原图一致。
2. 印花、图案、纹理、拼接线、扣件和装饰不得被替换。
3. 正面、背面、侧面结构必须遵守 `正反面锚定标准.md`。
4. 产品穿在模特身上时可以自然贴合，但不得改变版型和核心结构。
5. 节日款必须保留节日元素，不得弱化为普通日常款。

## 3. 模特一致性规则

1. 模特必须来自本地模特库。
2. 同一模特不得随机改变五官、毛色、体型和品种特征。
3. 猫咪只允许德文猫和无毛猫固定形象。
4. 法斗和猫咪只允许规则许可的半身或短款服饰。
5. 四脚连体或背带裤不得使用腊肠、法斗或猫咪。

## 4. 场景与构图规则

1. 场景必须来自本地场景库或规则文档指定场景。
2. 场景光线、道具、色调和构图必须遵守品类规则。
3. 节日款必须使用节日场景和节日道具。
4. 居家场景不得生成运动场效果。
5. 户外场景不得生成卧室或室内棚拍效果。
6. 产品主体必须清晰可见，不能被道具、毛发或阴影大面积遮挡。

## 5. Prompt 拼接顺序

```text
全局正向基础模板
+ 产品属性描述
+ 正反面 / 侧面锚定规则
+ 模特专属 Prompt
+ 场景专属 Prompt
+ 品类专项约束
+ 光线、布景、构图、画面风格
+ 全局负面 Prompt
```

## 6. 全局负面 Prompt

```text
low quality, blurry, watermark, text, logo, wrong product, changed clothing,
different print, missing print, wrong color, wrong fabric, wrong silhouette,
front back reversed, mirrored clothing, inside out clothing, distorted garment,
misplaced zipper, missing pocket, wrong collar, wrong sleeve opening,
twisted pet body, deformed pet face, extra legs, missing legs, wrong breed,
changed fur color, changed body shape, random model, cluttered background,
unrelated props, invalid holiday background, overexposed, underexposed
```

中文负面约束：

```text
低质量，模糊，水印，文字，乱码，错误产品，服装被改款，
印花不同，印花缺失，颜色错误，材质错误，版型错误，
正反面颠倒，镜像服装，衣服翻面，服装变形，
拉链错位，口袋缺失，领口错误，袖口方向错误，
宠物身体扭曲，脸部变形，多腿，缺腿，品种错误，
毛色变化，体型变化，随机模特，背景杂乱，
无关道具，节日背景错误，过曝，欠曝
```

