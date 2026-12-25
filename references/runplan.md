# 拍摄计划与账本

先用 h3quota init 为项目新建空账本，再用 `python scripts/h3runplan.py quota.sqlite plan.json` 登记具体计划。同一项目场次的全部任务使用同一本账。每组的 after 列出依赖组，min_pass 是包括依赖在内的累计首轮通过数。每镜 targets 写明主拍 take、交付帧数、保底出图数、必要事件。事件为空时仍检查实际剪入长度。

```json
{
  "ledger_id":"DemoBudget","revision":1,"project":"Demo","sequence":"Seq",
  "authorization":"本地离线示例","shots":["S001","S002"],"video":3,"images":4,
  "targets":{
    "S001":{"take":"A","frames":24,"images":1,"events":["hold"]},
    "S002":{"take":"A","frames":24,"images":1,"events":["hold"]}
  },
  "groups":[{"id":"G1","shots":["S001"],"after":[],"min_pass":0},
            {"id":"G2","shots":["S002"],"after":["G1"],"min_pass":1}]
}
```

修改计划时保留账本 ID、项目、场次、镜号、额度，revision 逐次加一，删除旧 digest。计划摘要依赖实际内容。重复登记同一版本不会重建账目。授权说明只记录依据，不额外授予模型权限。

有历史任务时暂停写入，运行 `python scripts/h3runplan.py old.sqlite plan.json --copy new.sqlite`。原账本和原输出均只读。先核对 before、after、conflicts 和余额，再切换。缺身份、状态或文件时只允许核查与取回，补齐原始材料后迁移到新副本。重复检查同一份迁移不会重扣。原账本仅配旧版本供回放，恢复生产前先核清所有真实消耗和未决回执。
