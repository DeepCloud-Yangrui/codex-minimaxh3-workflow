# 执行链与恢复

镜号、拍法、出图或视频阶段共同决定一次首发。换 attempt_id 不能重复首发。已查实失败时可在 identity 中填 retry_of 指向同一拍法的失败编号，沿用相同输入与参数，且仅能重试一次。另换拍法请使用新 take_id 和 repair 或 comparison 用途，不会覆盖原次结果。每次已发请求照计。

studio 在输出目录保存本地 reservation.json。request.zip 中实际图片、视频、参数按 worker.py 的顺序计算配方摘要，只有输出前缀不参与。另将阶段与工作脚本版本绑定。下载后通过批次、任务身份与回执核销，不确定时查 status 和 fetch。已移走账本时用 `python scripts/h3attempt.py quota.sqlite output_folder` 重新核销，重复取回不新增额度。

预留与发出之间若程序中断，先用 h3attempt.inspect 查询预留号。reserved 表示尚未交给传输过程，确认未发出后用 void_unsent 留下操作者和理由冲正。sent 包括可能已经发送的请求，不能自动退款。重复导入同一成功或失败记录无额外扣费。没有回执或内容冲突时保留原记录，禁止根据网络异常盲目重发。
