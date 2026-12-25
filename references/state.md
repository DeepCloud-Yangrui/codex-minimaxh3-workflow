# 人物、道具与空间的跨镜复核

运行 `python scripts/h3state.py state.json 新目录` 导出 state-log.json、seams.csv 和 timeline.html。镜号和起止帧须对应同一条成片时间线，区间包含起点不含终点。例子中的 source 须替换为实际底片标识，frame 使用全片帧号。

```json
{
 "scene":{"revision":"r1","rules":{"grip":"must_show","drop":"same_point"}},
 "cuts":[{"shot_id":"08","start":0,"end":24,"source":"A"},{"shot_id":"09","start":24,"end":48,"source":"B"},{"shot_id":"10","start":48,"end":72,"source":"C"}],
 "observations":[
   {"shot_id":"08","frame":18,"entity":"cup","field":"grip","value":"托底","visibility":"visible","actor":"审片员"},
   {"shot_id":"10","frame":51,"entity":"cup","field":"grip","value":"侧握","visibility":"visible","actor":"审片员"}
 ]
}
```

人物本体左右记录在 hand，画面左右用 screen，世界方位用 world，三者分开观察。变机位后 screen 可以附 camera_change 说明。可见变化的 transition 需含 from、to、frame、actor、reason。may_omit 允许带 actor 和 reason 的 omission。must_show 缺少变化证据会阻断。same_point 要求前后 point 指向同一物理位置。需要验证擦干时，在 scene.requires 列明目标 shot_id、entity、field、value。

遮挡或画外用 partial、hidden、offscreen。不能看到的字段不会继承上个值形成新证据。通过独立来源复核的状态标记 independent=true，限制上游撤回的范围。变更仅生成重审提示。分镜可将上述对象放到 state_tracking，额外附 thumbnail 及 thumbnail_sha256 绑定项目内缩略图。
