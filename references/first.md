# 在开拍前核对实际首尾图

沿用 [导演意图](intent.md) 和 [任务编译](plan.md)。在分镜根对象写 managed 为 true，或先在单镜使用 intent。分清新图与已有图。

1. 新图任务编译后只允许通过带账本的 run 命令加 `--stage frames` 出图。拿到图后登记资产，把首尾图改为拍摄单的 first 和 last 绑定，原图提示从 image_prompt 和 last_image_prompt 移到 intent.first_text 与 intent.last_text。删除已不需要的改图参考绑定。视频与出图用不同的 attempt_id。
2. 直接使用已有首图或首尾图时，从下面的离线预览开始。原件须同生成尺寸、方向一致。需要多参考对照时另开实验，不能用无首图的任务冒充首图已经核过。
3. 必要的局部条件由导演给出并在原图标框。下例预期杯底与桌面至少保留 25 个像素的可见间隙，不能套用到所有镜头。放到 intent.visual 数组，只在相应的镜头写适用项目。

```json
[
 {"slot":"first","kind":"gap","name":"下落空间","object":[163,110,401,300],"surface":[230,375,368,400],"min_px":25},
 {"kind":"detail","name":"水珠","object":[565,374,570,380],"min_phone_px":6},
 {"kind":"occlusion","name":"杯与柜框","object":[38,171,262,362],"cover":[307,0,418,448],"mode":"partial"}
]
```

框按原图左、上、右、下像素位置填写。crop 仍按原分镜的 0 至 1 比例。slot 默认 first。遮挡用 full 或 partial，假设相同尺度横移。手机预览按裁后画面宽 360 折算。几何规则只判断已标的框，不能自动识别物体、实际握持或物理高度。缺少依据时停止并要求补录。没有标框的项目须由复核人看原图判断，不允许靠空确认跳过。

```powershell
python -B scripts/h3first.py D:/work/tea board.json --spec shoot.json --out D:/work/tea/first01.html
```

- 打开本地网页比对原件、裁切和手机大小的画面。若涉及上游真实末帧，补充 --confirm 参数和选版证据。网页含有原图，请只在项目内保存。
- blocked 表示实际条件不符，不能用签字解除。pending 表示等待人工复核。逐项核实发型、人物、方向、手、道具及所有必要动作空间后，将网页中的记录复制到该镜 first_review。填写 actor 和 reason，逐个把已核的 checks 条目改为 pass。全部满足才将 decision 改成 pass。任何未核项都保留 pending。
- 重新编译并核对整份任务指纹。通过后用 [额度账本](production.md) 发送。换图、改裁切、改原始意图或撤回结论会让旧确认失效。调种子或增加对照引导需要重核任务，但不要求为未变的首图重复签署同样的意见。
- 受管任务需要使用 studio run --ledger 或 h3quota run，无账本时会拒绝派发。旧版独立单镜按原方式使用。此检查只管理保留项目标记的任务，不能替代服务器端的权限管理，也不能阻止手工新建无关单镜。首图核验不代表成片签收。
