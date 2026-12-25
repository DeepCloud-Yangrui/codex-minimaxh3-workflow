# 复盘和算力统计

统计程序只读任务记录与取帧表，不改历史、不访问服务器，不参与生成或选版。输出目录必须是新的。报表失败时先检查输入，已有剪辑不受影响。

## 三种用法

在 Skill 目录执行。按实际提交顺序传入每一批任务，包含失败批次和重试。第一种用法可以直接读取 worker 返回的 tasks.json。

```powershell
python -B scripts/h3stats.py .\run01\tasks.json .\run02\tasks.json --out .\report01
python -B scripts/h3stats.py .\records.json --cuts .\edit\cuts.json --out .\report02
python -B scripts/h3stats.py --cuts .\old\cuts.json --out .\history01
```

第一种汇总执行情况。第二种将复盘副本的记录与剪辑的实际选段关联。第三种把历史取帧表视为旧素材复用，仅统计可证实的长度和来源。不能从已有成片倒推出失败数、首次通过率或占卡时间。

## 任务记录

复盘时另建 records.json，保留原任务文件。每条记录对应一次尝试。同一个镜头重试要沿用 shot_id，更换 take_id。若生成时按前缀编号，剪辑时改过编号，先用实际取帧证据对齐两个编号。下面是一组虚构的计时样本，数值只用于演示。

```json
{
  "project_id": "demo",
  "target_shots": ["S001"],
  "delivery_frames": 24,
  "delivery_fps": 24,
  "evidence": {"任务统计":"offline", "有声素材同步":"optional"},
  "tasks": [
    {"shot_id":"S001", "take_id":"T001", "attempt":1, "category":"object",
     "status":"failed", "reason":"machine", "gpu":0, "model":"demo",
     "queued":100, "started":101, "ended":105, "gpu_seconds":4},
    {"shot_id":"S001", "take_id":"T002", "attempt":2, "category":"object",
     "status":"success", "review":"approved", "gpu":0, "model":"demo",
     "queued":104, "started":105, "ended":111, "gpu_seconds":6,
     "frames":39, "fps":24,
     "selected_frames":[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,22]}
  ]
}
```

- shot_id 与 take_id 必填且组合唯一。可登记 input_sha256 与 source_sha256，后者用于跨镜识别相同底片。多个批次的项目编号、成片长度和帧率必须一致。attempt 从 1 开始，缺省时按传入顺序逐镜编号。只有第 2 次尝试记录时应明确填 2，避免误认首轮。
- status 使用 success、failed 或 pending。review 使用 approved、rejected 或 pending。缺失视为待核实，不能凭技术成功记录内容批准。stage 为 frames 时单列到任务耗时，不作为视频候选。旧素材设置 reused 为 true。
- 分类为 combat、object、expression 或 unknown。问题依次使用 keyframe、motion、space、crop、version、machine、other。失败返回的异常类型先归机器故障，人工检查后在副本更正。报告不会将任意报错文本写入通用检查清单。
- 时间戳可填 Unix 秒或带时区的 ISO 时间。seconds 为执行秒数，缺省可用结束减启动。gpu_seconds 只填有依据的实际占卡时长，不用任务时长替代。排队按 started 减 queued 计算。能力验证标记使用 offline、material、server、optional、disabled 或 pending。
- 未带 --cuts 时，成功候选的 selected_frames 逐项列出采用的源帧号，空数组表示没有采用，省略表示不知道。带 --cuts 时优先按逐帧映射重新取值。出现摘要冲突或越界直接报错。未匹配的镜头和候选列到 usage.unmapped，采用率暂不下结论。

## 阅读结果

- 首次通过率只统计已有明确首轮结论的镜头。首轮执行失败算未通过。待审、缺失和旧素材不计入分母。
- 素材采用率按实际底片帧率换算。相同摘要的重复源帧只采用一次，分母为所有成功生成底片的总时长。缺少摘要时按镜号和候选号区分，不能自动判断不同候选是否来自相同文件。
- 每秒成片投入为全部新增任务的实际占卡秒数之和除以成片秒数，含失败、重试和只出图的任务。记录不齐就标明已知时长与覆盖数。制作等待是首条启动到最后结束的时间，不能用总和代替。零分母输出暂无数据。
- report.md 是一页复盘。report.json 可逐条追踪候选、模型、输入摘要和选帧。前两份只留项目内。checks.md 只包含固定检查语句，不复制角色名、文件路径或私人笔记。复盘中缺少某类镜头或只用少量样本时，不据此改变默认参数。
- test_h3stats.py 的手算样例涵盖武打、持物和表情三种分类，含 1 次失败、1 次重试、1 镜待审及并发重叠。首轮通过为 1/2，选用为 1.5/4 秒，占卡为 15/2 秒，整段实际等待为 10 秒。这是口径测试，不是模型质量实测。
