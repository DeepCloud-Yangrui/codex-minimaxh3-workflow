# 动作阶段和剪入复核

运行 `python scripts/h3action.py shot.json 新目录 --observations 观察表.json`，生成 action-plan.json 和动作复核结果。旧分镜没写 action 时请先不传观察表，补齐输出的待核草案，再放回分镜 action 字段。旧项目不会自动通过新检查。

```json
{"shot_id":"S007","edit_frames":72,"action":{"subject":"取件人","goal":"转向旁桌","phases":[{"id":"turn","start":12,"end":56,"regions":["head","shoulder"],"min_frames":8,"result":"头肩朝桌"},{"id":"settle","start":56,"end":72,"regions":["shoulder"],"min_frames":8,"result":"停稳","after":["turn"]}]}}
```

所有时间区间取镜内局部帧，含起点、不含终点。after 要求前一步完成后再开始，不存在先后约束的阶段允许重叠。latest 是最迟可开始帧。每阶段默认 must_show，只有预先标为 may_omit 才能以 omitted、actor、reason 记录批准的画外省略。导演改戏 mode=reaction 或 rewrite 时，change 必须记录 original、reason、new。修改计划要复核首帧、预演、实际底片、剪辑及前后接缝。

观察表以阶段 id 作键，每项填写 actor、实际 start、end、regions 和 result。若出现无支撑松手，记录 unsupported=true。缺少证据待核，明确冲突拒绝。h3action.assess 分开记录 layer、seam、quality、length 与 action，预演无权批准试剪。注册计划的 targets 可放入编译后的 action，复核单另需 action_digest 及 observations。预演与画面事实不能相互代填。
