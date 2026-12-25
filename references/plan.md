# 用分镜做开拍前预演

需要同目录的 h3assets.py、Python 3.10 以上、Pillow、FFmpeg（libx264）和 FFprobe。中文注释优先找微软雅黑、黑体或 Noto Sans CJK。没有中文字库时视频里的中文字可能缺字，审片网页仍可查看全文。

```powershell
python -B scripts/h3plan.py preview D:\work\tea board.json --out D:\review\tea02
```

打开新目录的 index.html。先看无注释片能否看懂因果，再看注释片的帧区间、焦点和前后画面。检查 scene-000.svg 俯视图，按 schedule.json 确定哪些输入已锁定、哪些高风险镜头先试。plan.json 保存导演阐述、分镜、镜内计划、片段起止、画面依据、图像摘要、试拍清单及两版预演的实测规格。预演和调度表都只供计划使用，不排队、不调用模型、不批准素材。

## 新项目

先读剧本，提炼人物目标、阻力、转折、结果，再按可见动作写镜头。镜头里写观众能看懂的结果，原因和反应可跨镜。以下是一个最小的无道具镜头。将三张草图放在项目根目录，保存下列内容为 board.json。无需角色、坐骑或阵营字段。

```json
{
  "width":1280, "height":720, "fps":30,
  "director":{
    "goal":"确认谁回来了","obstacle":"背对门口","turn":"听见脚步","result":"看清来人",
    "emotion":"紧张转松弛","focus":"眼睛先转，肩膀跟上","color":"暖黄侧光","rhythm":"快转慢停"
  },
  "initial_facts":["脚步靠近"],
  "scenes":[{
    "scene_id":"room","unit":"normalized","axis":[[0.2,0.5],[0.7,0.5]],
    "light":[0.1,0.2],"camera":[0.46,0.9],"target":[0.55,0.5],
    "fixed":{"窗":[0.24,0.07]},"entry":{"门":[0.86,0.22]},
    "positions":{"甲":[0.54,0.53]},"occlusion":["肩膀","门框"]
  }],
  "shots":[{
    "shot_id":"S001","title":"回头","purpose":"她终于认出来人",
    "scene_id":"room","axis_side":"A","no_props":true,
    "scale":"近景","camera":"左前方固定","gaze":"望向右侧","motion":"向右转",
    "margin":"右侧留三成","cause":"听到脚步","reaction":"放松眉头",
    "requires":["脚步靠近"],"establishes":["认出来人"],
    "action_beats":{"prepare":"停步","drive":"眼神向右","contact":"视线落到来人身上","recover":"肩膀放松"},
    "edit_frames":28,"gen_frames":56,"image_prompt":"室内暖光，人物侧身背对房门。",
    "views":{"start":"start.png","peak":"turn.png","end":"end.png"},
    "crop":[0,0,1,1],"must_show_points":{"眼睛":[0.53,0.35]},
    "risk":"转头幅度大，检查侧脸","priority":1
  }]
}
```

## 旧项目与修订

- 可从 project.json 读取画幅、帧率和镜头清单。只预演选择的镜头时，board.json 内列出有序的 shots，单项写 shot_id 与 path（例如 sequences/Q01/shots/S024/v002/shot.json），再补充导演要求与图像引用。内联字段优先。旧镜头没有 edit_frames 时按 end 减 start 取值。片段从 0 重新计时，完全保留各镜长度。若只检查片段，开头已成立的事实写进 initial_facts。
- 场景、资产、事件规则见 [连续性检查](assets.md)。画面按整镜平均分配给 start、peak、end，使用可用的姿势，按比例缩放并补边。缺姿势会提示待补，完全缺图处显示空底。镜内动作时刻应在下一轮实拍另验。成片帧率为 1 到 120 的整数，宽高为 64 到 4096 内的偶数。预演不按生成长度拉长。gen_frames 是可选的本地 FL 底片帧数，按 24 fps、17k+5 且介于 39 到 345 校验。
- 核对 requires 是否在前镜的 establishes 或 initial_facts 中。连续三镜同景别会提醒。done_at_start 为 true 会标记起势太晚。crop 为归一化左、上、右、下边界，仅核对 must_show_points 坐标，不对草图重复裁切。用 checks 记录人工看图结果，例 `[{"name":"入场","observed":"已经到近处","expected":"先从门后露头","basis":"上一镜门框在右","before":"old.png","after":"candidate.png"}]`。有成对图片时会生成左右图。修改后新开目录，更换证据并重新核对。
- 俯视图使用 0 到 1 的平面坐标，红色虚线为轴线，主光和相机箭头指向 target，省略时取轴线中点。遮挡按 occlusion 从近到远登记。图为平面示意，实际遮挡、是否越轴和起落姿势仍需看图。请勿将带字图或标记线直接送入模型。
- 输入方式与审片用的 views 分开。只填 image_prompt 时计划新画，inputs.reference 配合 image_prompt 时为千问参考改图。inputs.first 复用已有首帧，增加 inputs.last 直接复用双端。仅缺尾图时写 last_image_prompt。图片填项目相对路径或含 path 和 sha256 的对象。locked 列出锁定的槽名，例如 `["first","last"]`，锁定项必须用带摘要的对象。禁止同时指定 first 和 reference。
- 续拍填 `"continue_from":"S001"`。必须紧接该镜，上一镜 views.end 需登记为 actual 并带 source、index、sha256 和 selected 为 true。脚本会校验摘要并将实际末帧锁为首图。selected 表示本次清单登记的选择，发布时另查正式审批记录。
- depends_on 列出依赖镜号，batches 每组内的镜头可独立安排，组间按序。遇到循环、缺依赖、错误或待补信息，相关镜头列入 blocked。pilot 只按 priority 从小到大列出注明 risk 的试拍建议，实际试拍仍要满足依赖并复核阻断项。
- 退出码与连续性工具一致。完整的预演仍可包含需修订的镜头。先看 issues，再按原图与参考证据人工判断。脚本只核对结构化记录，不能直接理解自由文本、识别影像中的人物或自动评定表演。

在 scripts 目录运行 `python -B -m unittest test_h3plan -v`。媒体工具缺失时渲染测试会标为跳过，不能作为渲染通过的依据。

## 从分镜生成可校验的单镜任务

先按上文预演并核对原始 board.json。旧 schedule.json 只有路线，缺少动作提示、取帧关系和可执行输入。新步骤读取原分镜。它只做本地编译，不连接服务器、不生成内容、不授权影片发布。所有输入文件都放在项目目录下。以下拍摄单 shoot.json 对应上文的 S001 样例。

```json
{
  "project_id":"Tea",
  "sequence_id":"Q01",
  "shots":{
    "S001":{"take_id":"T01","attempt_id":"V01","purpose":"primary",
            "width":896,"height":384,"video_seed":219,"constraints":"保持杯子颜色不变"}
  }
}
```

```powershell
$root = "D:\work\tea"
python -B scripts/h3compile.py $root board.json --spec shoot.json --out "$root\draft01"
# 审阅 draft01/schedule.json。手动把 review.json 内实际确认的镜号和指纹复制到项目下 decisions.json。
python -B scripts/h3compile.py $root board.json --spec shoot.json --confirm decisions.json --out "$root\ready01"
python -B scripts/studio.py validate "$root\ready01\S001.json"
```

- 第一次运行有待确认项时返回 2。schedule.json 中 confirm 表示待确认，missing 表示缺料或校验错误，waiting 表示等上游，ready 表示可单独校验。只有 ready 写出独立镜头 JSON。全部就绪时返回 0。先看 draft、video_prompt、compiled_prompt 以及 references 中的用途和实际输入摘要。分镜叙事有缺项时先补全，拍摄单可用 video_prompt 显式替换自动草稿。review.json 是供核对的指纹清单，不是批准记录。人工确认文件的内容形如 `{"S001":"核对后的完整指纹"}`。只保留确认过的镜头，旧任务开拍前会再读取原项目复核。
- 拍摄单每镜指定独立的 take_id 和 attempt_id。编号、purpose、retry_of 规则见[复盘说明](stats.md)。项目成片按 24 或 30 fps，H3 底片为 24 fps，gen_frames 应符合 39 到 345 内的 17k+5。默认按时间从底片第一帧往下取，编辑帧 i 对应 `floor(i * 24 / fps)`。可指定 source_in 偏移或 map 完整源帧数组。映射越界须调整，不能偷偷补帧。timing.events 带对应底片帧号。
- 原有 image_prompt、inputs、locked 规则沿用。分镜 refs 里的每项需在拍摄单 bindings 中明确用途，单纯场记对照可在原分镜引用上写 audit_only 为 true。每条绑定填写 asset_id、version、parts、slot，例如 `{"asset_id":"cup","version":"v1","parts":["杯身"],"slot":"ref2va","rule":"保持蓝色，忽略背景"}`。slot 可用 first、last、reference、guide 或 ref2va。guide 需加 frame_idx，ref2va 需写 rule，角色用途来自资产 role。资产需注明来源，status 为 usable，parts 属于 allowed，exclude 中不得禁止送入模型。可在资产记录加 allowed_uses 限定 slot。只有显式绑定的素材才允许使用已登记资产。多参考与首尾帧互斥，引用编号按传入顺序重建。视频参考 events 是从零算的底片索引，截断需 allow_truncate 为 true，超出有效段的事件始终拒绝。
- requires 和 establishes 只描述叙事，单独列出的 depends_on 才代表硬依赖。continue_from 只能接紧邻上一镜，由已选底片的实际末帧充当首图。本镜不能同时要求新画首图。先核对上游，执行、取回并选版后，在拍摄单顶层 selected 下按镜号登记，再编译。每条必须写已确认的 fingerprint、take_id、approved 为 true、evidence、movie、movie_sha256。续拍另加 path、sha256，指向真实 QA 输出的 end.png。保持路径相对项目根目录。程序会解码已选底片，逐像素核对最后一帧。普通生产依赖只需已选底片，不要求上游末帧。
- 确认过的下游任务绑定上游指纹、底片和选版证据。上游更换或撤销后，下游旧 JSON 即使还在也不能直接通过 studio.py validate。请重新编译并核对变更项。独立镜头不因无关候选调整而失效。所有输出另开目录，旧分镜、素材、决定和底片继续保留。
