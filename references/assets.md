# 角色、场景和道具的连续性

在本地把镜头与证据放在一起。要求 Python 3.10 以上及 Pillow。脚本仅读取项目清单和图，写到新的审片目录。不会改项目、启动推理或批准选版。

```powershell
python -B scripts/h3assets.py check D:\work\tea continuity.json --out D:\review\tea01
```

打开输出的 `index.html`。每一行对照上一镜落幅、起势、顶点、落幅、下镜起幅。点图看缩略图，原件路径与摘要见 `continuity.json`。五联图可下载到本地，缺失位置留空。页面注明草图或实帧，实帧来源按登记值显示。核对视频必须另看原片。

## 最小清单

所有输入路径相对项目根。示例用一张杯子草图演示结构，实作时换成各自的图和真实 SHA-256。用 PowerShell 的 `(Get-FileHash .\cup.png).Hash.ToLowerInvariant()` 查图的摘要。

```json
{
  "assets":[{"asset_id":"Cup1","version":"v001","path":"cup.png","sha256":"替换为64位摘要","role":"prop","source":"道具设计原稿","status":"usable","allowed":["杯身"],"exclude":["手"]}],
  "scenes":[{"scene_id":"Tea","unit":"normalized","axis":[[0.2,0.4],[0.7,0.4]],"camera":[0.5,0.9],"light":[0.1,0.2],"fixed":{"窗":[0.7,0.1]},"positions":{"甲":[0.5,0.4]}}],
  "shots":[{"shot_id":"S001","scene_id":"Tea","axis_side":"A","edit_frames":48,
    "refs":[{"asset_id":"Cup1","version":"v001","parts":["杯身"]}],
    "views":{"start":"cup.png","peak":"cup.png","end":"cup.png"}}],
  "events":[
    {"shot_id":"S001","frame":0,"asset_id":"Cup1","action":"land","location":"桌面","source":"首图"},
    {"shot_id":"S001","frame":5,"asset_id":"Cup1","action":"touch","owner":"甲","hand":"右","source":"接触草图"},
    {"shot_id":"S001","frame":9,"asset_id":"Cup1","action":"grip","owner":"甲","hand":"右","point":[0.42,0.61],"source":"握点草图"},
    {"shot_id":"S001","frame":16,"asset_id":"Cup1","action":"take","owner":"甲","hand":"右","location":"桌面","source":"杯底离桌草图"},
    {"shot_id":"S001","frame":42,"asset_id":"Cup1","action":"put_down","location":"桌面","source":"末图"}
  ]
}
```

也可将四个数组分别改为项目内的 JSON 或 JSONL 路径，如 `"events":"sequences/Q01/continuity.jsonl"`，或写成单条记录文件名的数组。省略 shots 会读取根目录 project.json 的 shots。每条镜头可用 `{"shot_id":"S001","path":"sequences/Q01/shots/S001/v001/shot.json"}` 并在同一行补充字段，同名字段整项替换。只列局部时按清单顺序比较，缺少邻镜应补给前后各一镜。图可换成 `{"path":"input/end.png","kind":"actual","source":"E001","index":64,"sha256":"…"}`。标 actual 必须注明来源和零基帧号。

## 登记约定

- 每件道具有独立的 asset_id。版本用字符串。人物同样按 ID 和版本登记，按需增记 identity、angle、look、costume、expression、mount。角色多角度图可各自分配资产号，用相同 identity 归组。每个版本填写可信部位 allowed 和排除项 exclude。只允许 refs 请求 usable 状态、来源明确且全部可信的部位。引用同一资产的不同版本会列为冲突。原始资产可留作反例。资产表按实际图片校验摘要。
- 场景按 scene_id 登记。使用归一化平面坐标，原点左上，横轴向右，纵轴向下。记录固定物、出入口、主光、两点轴线、人物站位和相机。镜头的 axis_side 或 scene_id 变化应附 transition，如 `{"kind":"cross","reason":"上一镜跟拍绕到门后"}`。scene 用于换景，time 用于时间跳转。只有明确写明原因的 time 会在此镜之前重置物件状态，需重新建立归属。
- 每镜事件帧从 0 起，使用成片镜内时基。填 edit_frames 时自动核对上限。时间相同按录入顺序处理。source 写清画面、场记或计划依据。无道具镜显式填 no_props 为 true。可用 `"expected":{"Cup1":{"owner":"甲","hand":"右"}}` 约束本镜各时刻的已知持有关系。握点 point 用归一化画面坐标。
- hold、carry 记录握持和携行。embed 固定到 location，允许仍握住。release 放手，throw 抛出，land 落地。touch 仅接触，grip 握紧但保留锚点，take 从已知位置取出或接住，put_down 放回。handoff 交接，regrip 换手。握持动作填 owner 和 hand，沿用项目内的部位名称。occluded 遮挡，offscreen 出画，reappear 重现，observe 可见观察。隐藏时保留原归属和上次可见帧。重现时给出复审提示，矛盾事件不覆盖最后可信记录。
- 退出码 0 表示没有规则冲突或缺项，仍可有 review 复查提醒。1 为输入、路径、摘要或运行错误，2 为已记录的冲突，3 为信息待补。报告中的 visual_review 始终为 pending。规则仅核对登记的状态；不会从图像推断人物、换手或是否符合站位。

## 离线复测

在 scripts 目录运行 `python -B -m unittest test_h3assets -v`。使用合成记录测试重复占用、缺少取回、换手、遮挡、拒用部位、越界路径、错图及日常道具握放。修订时保存新的输入清单和输出目录，保留原核对依据。
