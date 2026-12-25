# 出现故障时怎么续做

先暂停新的请求，保全工作目录、SQLite 一致性快照、预留单、打包文件、回执与取回目录。在同一套账底下检查未完成任务。不要把账本复制到另一个路径继续发。恢复后的副本默认只用于核查。

1. 看输出目录的 reservation.json 和 receipt.json。用 h3attempt.inspect(ledger, reservation_id) 查逐项状态。未知状态先读日志和原任务，不能改号再发。
2. reserved 说明还没进入发送步骤。查明没有请求、没有任务回执后，才可以调用 h3attempt.void_unsent(ledger, reservation_id, actor, reason)。冲正会留存原始记录。发送已经开始或不确定时不允许冲正。
3. sent 只允许按原输出目录查状态和取回。用 studio.py fetch 原目录 --wait 取完后核对本地文件，并按需调用 h3attempt.reconcile(原目录, ledger)。缺文件、镜号对不上或摘要变化时先解决差异。
4. failed 仍算一次。需要重试时关联失败的尝试号，保持输入、种子和模式一致。改配方要登记返工原因并保留其他未拍镜的额度。success 可以反复取回，不能反复扣额。
5. 重新运行试剪复核。撤回、变更计划或换底片后，按受影响的组重审。旧版程序只搭配旧版快照读取，不允许借版本回退恢复消费额度。原始成绩和修改记录各自保留。

## 离线检查

在仓库根目录用 python -B scripts/studio.py validate assets/shot.json 检查模板。用 python -B -m unittest discover -s scripts -p "test*.py" -v 跑全套。test_patch_recovery 对两组任务模拟占额后断线、已发未知、撤回和单帧误判。传输使用本地替身，技术验收不产生内容签收。项目侧要另查真实底片、剪辑保护区和浏览器回执。
