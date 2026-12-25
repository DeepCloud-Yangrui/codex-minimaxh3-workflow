# 如何看清同一只杯子经过了谁的手

保留原有资产版本、场景轴线和时间线。从某个道具的第一条事件开始填 `support`。此后同一实体每次出现都要填，原项目不填仍按旧规则检查。使用镜头内部从零开始的帧号，写下接触、共同托住、原持有者离开以及每个切点两侧实际看得见的状态。画面不足时保留待核，程序不识别像素中的左右手，也不替审片人批准动作。

## 记录一次交接

示例假设蓝杯已登记在项目的 `assets`，S006 在 `shots`，取段覆盖以下帧。把三条放进原分镜的 `events`。这是演示用观察点，实际生产应填写选用版本的取帧来源。

```json
[
  {
    "asset_id":"蓝杯","shot_id":"S006","frame":0,"action":"grip",
    "source":"T01 F0","owner":"甲","hand":"右",
    "support":{"visibility":"visible","facing":"左","looks":{"甲":{"costume":"米白袖口"}},
      "contacts":[{"owner":"甲","hand":"右","pad":"杯把","role":"primary"}]}
  },
  {
    "asset_id":"蓝杯","shot_id":"S006","frame":12,"action":"touch","source":"T01 F12",
    "support":{"visibility":"visible","facing":"左","contacts":[
      {"owner":"甲","hand":"右","pad":"杯把","role":"primary"},
      {"owner":"乙","hand":"左","pad":"杯底","role":"assist","point":[0.52,0.65]}]}
  },
  {
    "asset_id":"蓝杯","shot_id":"S006","frame":72,"action":"handoff",
    "source":"T01 F72","owner":"乙","hand":"左",
    "support":{"visibility":"visible","facing":"左","contacts":[
      {"owner":"乙","hand":"左","pad":"杯底","role":"primary"}]}
  }
]
```

每次写完整的可见接触列表。一帧一条，同帧共同持物放一起。主要承托手是 `primary`，分担重量用 `assist`，仅碰到用 `touch`。每手填一个主要部位，可另写归一化坐标。主手必须与既有事件推导出的 owner 和 hand 一致。换人用 `handoff`，同人换握用 `regrip`。仅轻碰不足以证明已接住。先松手又没有桌面等支撑会报错。放到桌上用 `put_down` 和 `location`，可填同名 `support.surface`。有意抛掷继续使用 `throw` 和 `take`。

## 遇到看不见或朝向变化

- `hand` 始终按人物自身的左右填写，`facing` 按屏幕中可辨认的杯把方向填写。若新机位能说明画面翻向，给当次 support 加 `"basis":{"kind":"camera","reason":"反打，窗户从左变右，左右手未换"}`。有转杯动作则填 rotate 并指明证据帧。跨轴仍要在镜头的 transition 填 cross 和理由。机位说明不能解释人物换手。
- 按人物在 `looks` 中填写看得清的 `hair` 和 `costume`。剧情换装用 `"basis":{"kind":"costume","owner":"乙","reason":"次日穿工作服"}`。确实决定省略过渡才用 `"basis":{"kind":"omit","confirmed":true,"reviewer":"审核人姓名","reason":"注明批准省略的动作和依据"}`。这只是具名场记，最终签收仍按原审片流程执行。
- 局部遮挡写 `observe` 和 `visibility:"partial"`，主手不明就保留待核，不要猜测。完全遮挡写 `action:"occluded"` 及 `support:{"visibility":"occluded"}`。出画则两处都填 offscreen。后两者保持未知并留存上次记录，回来必须 `reappear`。若接触点不一致，程序会要求核对。
- 镜头需拍清杯子时设 `"verify_visible":["蓝杯"]`。只裁出脸或只剩局部遮挡不能通过。这项检查只要求至少一条有效的清楚可见记录，无法证明动作全过程。继续按动作要求核对开始、过程与结束。

## 检查、看接缝和改版

```powershell
python scripts/h3assets.py check ./film board.json --out ./review-01
python scripts/h3compile.py ./film board.json --spec shoot.json --confirm decisions.json --out ./draft-02
```

将每镜 `views.start/peak/end` 指向实际选用帧。实帧填写 path、kind=actual、source 和 index，建议同时填 sha256。不要把底片最后一帧和本次选用的末帧混用。打开 index.html 并排看前镜末帧、本镜首中尾和下镜首帧。continuity.json 的 periods 按左闭右开列出观察区间，未采纳记录只用于定位。最后一个区间截止到 edit_frames，未知镜长时保留空值。joins 展示相邻观察，即使某侧记录被拒，也保留两侧差异。画面审查始终由人完成。

h3plan 自动沿用同一检查。h3compile 会把本镜接触记录与上次已接受状态纳入确认指纹。需要依赖上游版本的镜头仍应声明 depends_on 或 continue_from，保留原确认表重新编译。schedule.json 的 review_changes 列出失效镜、需回看的两侧切点和保留的确认。只需回看相邻切点，不必重拍独立镜头。若撤回整片或改动选版，仍须按新版时间线完成整片核对。

向 h3notes 回传问题前，用 `h3continuity.note_draft(issue, cuts, hashes, timeline_frame, uid)` 绑定实际审片帧。传入经审片包校验的 cuts 和 hashes 以及人工选定的全片帧号。它核对镜号并生成待处理草稿，不写账本。审片人确认位置及内容后，照旧用已登记会话和完整回执执行 receipt、ingest。镜头内帧号不可直接当全片帧号。
