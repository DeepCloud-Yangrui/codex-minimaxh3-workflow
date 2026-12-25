# 把动作从原始底片定位到当前剪辑

在 scripts 目录执行。镜内以原始视频 F0 为起点，时间线用全片帧号。所有区间包含起点、不含终点。先备份项目。输出到新目录，命令不改变底片、剪辑或用户审核记录。

## 从计划找到画面

每个动作单独编号，例如首次接触、掌心托稳、手指离开。下面的一条记录仅示范字段。替换五个任务编号和实际视频摘要，框选底片上的像素区域，用这条记录保存为 marker.json。

```json
{
  "project_id":"Example", "sequence_id":"Q01", "shot_id":"S001",
  "take_id":"A", "attempt_id":"V01", "event_id":"support-plan",
  "stage":"planned", "source_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "start":16, "end":17, "box":[30,50,80,60], "evidence":"准备在此处核对掌心托稳"
}
```

```powershell
python -B h3events.py scan D:/film/shot.mp4 D:/film/marker.json --radius 16 --out D:/film/inspect01
```

以 `box` 指定左、上、宽、高。查看局部图和 evidence.json 的 observations。最多三个局部亮度变化峰只用于找帧。镜头移动也会触发，没发现运动不代表未接触。扩大范围或直接看完整底片。计划来源可用 `h3events.plan_record` 接收 h3compile.timing 给出的已映射事件。

## 三种记录分别保留

- planned 为拍摄计划。candidate 为人工或程序观察。看不清时用候选区间，未找到时只保留计划，写明缺证。不能把计划帧复制为实测结论。
- 复核实际帧后复制为独立的 verified 记录，写新 event_id、实际 start 和 end、actor 以及 evidence。区间长于一帧时仍不能直接用于精准同步。把所有记录放入 JSON 数组 records.json。只有计划与观察可跳过 actor。
- 旧剪辑可能没有尝试编号。先对原回执检查来源。缺失时以源片摘要、镜头和候选匹配，不允许在同一清单中把它们同时认作不同尝试。人工填写的身份与结论须自行复核，工具不认证签署人。

```powershell
python -B h3events.py map D:/film/cut/cuts.json D:/film/records.json --root D:/film --out D:/film/map01
python -B h3events.py map D:/film/next/cuts.json D:/film/records.json --root D:/film --previous D:/film/cut/cuts.json --post D:/film/post.json --out D:/film/map02
```

events.json 中 matches 是源帧在取帧表的所有命中，positions 只列局部区域完整可见且不含修复叠层的全片帧。未入选、重复、部分被裁、画外和叠层待核分别保留。不会按帧率推测最近的一帧。

传入旧剪辑和旧后期计划后，impact.json 列变动的动作、接缝、旧字幕及音轨复核位置。直接变长替换时还给出后段平移建议，不改变后期时间。不同剪辑重新映射、重新审核，恢复旧画面也不自动恢复签收。

`h3events.verified_frame(cuts, report, event_id)` 重建整份映射，只返回唯一且已核实的可见单帧。传入的 cuts 须先走底片核对。用 `event_anchor(take, record, name)` 给 [双版对照](pair.md) 的候选副本增加原始帧锚点，两版填相同动作名。不要把全片时间填回底片。
