# 运镜、动作窗口和拍摄余量

先按 [动作表](action.md) 生成 action-plan.json，再运行 `python scripts/h3camera.py action-plan.json space.json 新目录 --fps 24`。得到 camera.json、拍法说明和成片到源帧的逐帧表。整片分析里也可以把以下内容放在每镜 camera_plan 中。

```json
{
  "axis":[[0,0],[1,0]],"position":[0,1],"previous_position":[1,1],
  "scale":"中景","gaze":"看向桌面","safe":[0.05,0.05,0.95,0.95],
  "points":{"shoulder":[0.5,0.6]},
  "motion":[{"kind":"push","start":60,"end":72,"hide":["shoulder"]}],
  "lead":6,"trail":6
}
```

axis 与 position 使用同一场景平面单位。safe 和 points 使用画面左上角为原点的归一化坐标。previous_position 位于轴线另一侧时，填写已交代方向的 neutral.position 与 neutral.reason。hide 指从运镜开始有风险被挤出画面的部位。若主体动作尚未完成，先推迟运镜，或固定拍完再切手部。分镜报告列举风险和请求增量。所有拍法均需另行审核，不会控制模型的摄影机轨迹，也不会自动发出拍摄请求。

时长按实际插入帧数计算，lead 和 trail 为两端底片余量，keep 指明必须保留的底片帧区间。超出最短合法长度的 gen_frames 需同时说明 length_reason。手工变速提供 source_frames 数组，逐项对齐实际成片帧。跨动作边界共用同一源帧时需复核。
