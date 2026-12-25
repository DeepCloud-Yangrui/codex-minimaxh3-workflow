# 组间放行与重新检查

对[已登记的计划](runplan.md)，在生成任务的顶层写入 `_runplan`。值用 `h3runplan.binding(plan)` 取得，含 ledger_id、revision 和 digest。由 h3compile 生成任务时，在 spec 顶层填写同一内容的 runplan。重新编译和确认后，使用 h3quota 的 run 子命令或 studio run 加 --ledger 发出。受管任务不能靠自定义回调占额，未带计划标识的任务也不能从登记账本扣额。旧版无组序的独立任务不能据此获得组间放行证明。

每个批次只能来自同一组。前置组通过前，出图与视频都不能占额。有未取回的请求时先查状态和取回。各组分别保存评审材料与实际剪辑取帧表，包含本组和全部前置组。先确认所有镜头当前都有可用段，并核对累计首轮门槛，再授权下一组。例如前组编号为 G1 时，运行以下命令。

```text
python scripts/h3gate.py quota.sqlite G1 --reviews g1-reviews.json --cut g1-cut.json --actor reviewer --reason "已核对实际取段和事件"
python scripts/h3gate.py quota.sqlite G1 --revoke --actor reviewer --reason "重开交接问题"
```

程序入口 `grant(ledger, group, evidence, cut, actor, reason)` 可传 JSON 路径或已复核字典。路径方式会在派发前重新读取并比较内容。字典方式保存传入快照，主动更正须调用 revoke 后再放行。上游放行重开、相关拍摄计划改变、底片变化或新增受影响的执行，后续放行失效。不自动批准内容或最终交付。

`explain_gate(plan, ledger, group)` 只预检前置组与余额。next_group 为假时没有可进入的待拍主镜。最终决定在占额事务内及实际发送前各做一次，后一处被拒则保留未发预留，核实后按[恢复步骤](attempts.md)冲正。更换拍法时使用新的 take_id、repair 或 comparison 用途，并在任务顶层或编译选项填写 reason。每镜可设置计划级 max_video_per_shot 限制主拍与返工合计次数。图片和视频分别为尚未完成的主拍预留额度。
