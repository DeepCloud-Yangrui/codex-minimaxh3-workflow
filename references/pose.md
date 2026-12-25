# 可选三维占位与姿势对照

仅用于讨论机位和遮挡。简化模型以圆头杆件和球体表示物体，采用正交投影和逐像素深度判断，空间关系以输入假设为准。它无法推断真实尺寸、接触力、人物身份或动作是否自然。

## 画出动作

以下是可运行的 pose.json。坐标按 X、Y、Z 排列，初始机位从负 Y 朝正 Y 看，Z 向上。angle 两个数分别是方位角和仰角，单位为度。scale 表示每个示意单位对应的像素数。所有时刻均用底片帧号。

```json
{
  "size": [768, 448],
  "frames": 73,
  "views": [
    {"id":"side","angle":[0,0],"center":[0,0,0],"scale":80},
    {"id":"oblique","angle":[-28,28],"center":[0,0,0],"scale":80},
    {"id":"top","angle":[0,90],"center":[0,0,0],"scale":80}
  ],
  "poses": [{
    "frame": 20,
    "objects": [
      {"id":"post","radius":0.5,"points":[[1,0,-3],[1,0,3]],"color":"#a46939"},
      {"id":"bar","radius":0.1,"points":[[-3,-1,0],[2,-1,0]],"color":"#399eca"},
      {"id":"grip","radius":0.2,"points":[[-1,-1,0]],"color":"#e8c892"}
    ],
    "probes":{"cross":[1,0,0]}
  }]
}
```

在工作流根目录运行 `python -B scripts/h3pose.py render pose.json plan01`。需要 Pillow，三维模式还需要 NumPy。一个点表示球体，多点依次连接为圆头杆。增加 poses 时保持帧号递增，每个时刻填完整的对象位置。检查以下文件。

- review.png 显示帧号、三个机位和标记点，仅供讨论。
- checks.json 记录每一帧每个机位下各对象的可见像素数和标记点前方物体。0 个像素可能代表遮挡或出画，需要结合其他机位判断。
- clean 下只放无文字、无批注的干净图。scene.json 保存输入，方便复算。

缺 NumPy 或指定 `--fallback` 时退到二维侧面示意，不输出虚假遮挡结论。二维示意不能直接用于 trials。可以继续用原有手工关键帧流程。

## 输出本地对照任务

先看干净图。若画风、机位、姿势和用途都已核对，从 checks.json 复制对应条目的 frame、image 和 sha256 到选择记录。不要把带批注的图当成引导素材。选择记录格式如下。

```json
{
  "confirmed": true, "actor":"复核人", "purpose":"对比前后遮挡",
  "camera":"side", "size":[768,448], "timing":"stretch",
  "selected":[{"frame":20,"image":"clean/side-20.png","sha256":"填入所看干净图的实际摘要"}]
}
```

```powershell
python -B scripts/h3pose.py trials plan01 shot.json choice.json compare01
```

- shot.json 采用 existing_first_frame 或 existing_first_last_frame，先锁定相同首帧、尾帧和种子。原任务不带 guides。独立单镜输入生成 Plain.json 和 Guided.json，分别使用相同条件和额外的姿势图，调用 studio.normalize 逐条校验。任务文件不继承原有试拍编号，执行前分别分配独立候选号。不会自动提交。
- 传入阶段 5 带 _compiled 的任务时，保留已核对的原任务作为无引导对照。先把干净图放在工程内并按资产流程登记用途、部位、版本和摘要。选择记录补充 take_id 和 attempt_id，新候选号必须不同。各 selected 项另填 asset_id、version、parts，例如 `{"asset_id":"pose","version":"v1","parts":["hands"]}`。输出目录也位于工程内。
- 编译任务重验原有依赖后，输出 guided-spec.json 和待核实的 trial.json，不直接输出执行任务。核对选定的图、时间和指纹后，在新的确认文件中更新该镜指纹。用 h3compile 的原分镜、trial.json 所列 spec 和新的确认文件重新编译。素材更改或过期时仍会被正常拦住。
- stretch 用首尾对齐并四舍五入。73 帧映射到 39 帧时，0、20、72 分别落在 0、11、38。首尾帧由首尾图控制，只有中间帧能作为 guides。变速或局部裁切改用 `"timing":"map","mapping":[[20,14]]` 指定每个姿势的源帧与目标帧。事件缺失、重合、乱序、越界或摘要变化时重新选择。
- 在 h3pair 中比较两条实拍，分别看握点、接触先后、遮挡、画风和可剪长度。记录工时和额外成本。若无法确认收益，仍只把投影当作排练工具。

运行 `python -B -m unittest discover -s scripts -p test_h3pose.py` 检查六个时刻共十八个投影、重映射、二维降级、审核图误用、图像替换及两份对照任务的差异。
