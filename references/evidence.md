# 看实际画面，定位容易出错的帧

只想检查握点、重现、起幅空间或交接顺序时，可另做[局部动作辅助实验](watch.md)。这个功能默认关闭。

从工作流根目录运行 Python、FFmpeg 与 Pillow。每次写入一个新目录。全部推断在本机完成。先看全片，再看取证图。技术提醒不会替代选片、解决问题或批准交付。

## 单条底片

```powershell
python -B scripts/h3evidence.py candidate/take.mp4 proof01 --config risk.json
```

`risk.json` 示例。原始底片以首帧为 0。参考路径相对执行目录，区域按实际画面左上角起算，单位为像素，时间段含起点不含终点。可加 `sha256` 对照已知底片摘要。

```json
{
  "project": "sample",
  "shot": "S002",
  "take": "A",
  "events": [
    {"frame": 21, "label": "握住"},
    {"frame": 37, "label": "遮挡后重现"}
  ],
  "boxes": [{"name": "左手", "xywh": [180, 80, 140, 120], "from": 8, "to": 55}],
  "references": ["props/cup.png"]
}
```

## 已渲染的剪辑

```powershell
python -B scripts/h3evidence.py edit01 proof02 --root media --config risk.json --session round.json
```

这里使用剪辑的全片帧号和项目身份。可在事件上指定 `shot`，镜号不符会停止。画面从核对过的无损母版提取，再按取帧表关联实际底片。底片缺失或变动时只保留能验证的成片帧，页首会指出缺口。失效框不做裁切。留空参考和框选仍可看整帧。对比不同候选时应分别取证。

正式记录使用 h3notes.open_session 对该剪辑打开的必要会话 JSON。打开 index.html，点击提醒、曲线或左右键定位，在对应帧填部位、问题和严重程度。导出回执后用 h3notes.ingest 导入同一轮会话。若没有 session，页面只能下载草稿。未导出的意见不会写入账本，必要会话仍处于未回收状态。取证页只展示抽取帧，确认零意见前仍需完整检查影片。

## 怎样理解结果

- evidence.json 中每帧都保留帧号、来源、候选、画面摘要、黑像素比例、整画面与局部亮度差。每镜抽首中尾，切点两侧和已知事件展开前后 6 帧，按本镜边界裁切。局部固定框不会自动跟随手部移动。
- 亮度不超过 20 的像素占 98% 及以上提示黑帧。连续 2 次与上一帧相同提示重复。沿用 FFmpeg freezedetect 的 −50 dB、0.4 秒阈值检测近静止。局部亮度平均帧差不超过 0.8 且持续至少 0.4 秒时单独提醒。
- 用 `--labels labels.json` 在计算之后评分。每条记录格式为 `{"from":12,"to":24,"problem":true}`，文件最外层使用数组。metrics.json 分开记录是否抽到画面、是否主动提醒、问题漏报和正常误报。标注不参与检测。应把无提示的静止、错手和穿帮也计入漏报。
- 对身份、握点、遮挡关系只做取证。意图停顿可能误报，换手、变脸或道具变形可能没有任何数值异常。需要审片者看过画面后逐项处理。

运行 `python -B -m unittest discover -s scripts -p test_h3evidence.py`，合成图卡覆盖 6 个问题区间和 6 个正常区间，另测跨切点、缺底片、错误框选、错会话和画面变化。
