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

## 新任务使用六个编号

每个单镜 JSON 可以增加下面的 identity。前缀仅用于输出目录。项目、场次、镜头三者确定拍摄目标，take_id 区分候选，attempt_id 区分执行尝试。batch_id 由客户端按实际回执号补上。整个批次都要带 identity 或全部沿用旧格式，不得跨项目或场次混跑。

```json
{"identity":{"project_id":"P01","sequence_id":"Q01","shot_id":"S024","take_id":"T01","attempt_id":"V01","purpose":"primary"}}
```

首轮主方案用 primary。另一个种子、拍法或参考组合用新的 take_id 并指定 comparison 或 repair。同一候选执行失败后重试，保留拍法和种子，换到 V02 并在 identity 内加 "retry_of":"V01"。相同执行记录再次取回只计一次。编号相同、内容不同会报冲突。帧图尝试可另用 I01，它的成本计入总账，不能成为视频首轮。执行侧在任务日志保存六个编号与素材输入摘要，客户端取回时逐项核对。若批次状态不明，先通过 status 或 fetch 查回执。

使用上面的 h3stats.py 命令汇总。每次只汇总一个项目和场次。剪辑表对齐项目、镜号和候选，建议附 sequence_id。可额外输入一份复盘副本，设置 tasks 为空数组、target_shots 为计划镜号列表。已定版时再写 delivery_confirmed 为 true 并提供 --cuts。如果不用 --cuts，复盘副本中要有 delivery_frames、delivery_fps，并为每条成功底片填写 selected_frames。全部入选帧出现次数须等于交付长度。未定版时不报正式采用率和每秒成片成本。单条记录可加入 manual_minutes 与 technical，后者取 pending、passed 或 failed。技术、内容、选帧、交付分列。相同内容实际拍两次，两次费用都算。选帧按候选内的不同源帧去重。首轮通过率按计划镜数计算，首轮结论未齐时只列已知量。旧素材复用另按历史模式统计，勿冒充新执行。

### 怎样整理旧任务

把映射写成数组，每个旧批次和前缀对应一行。批号取旧 take_id，前缀取旧 shot_id。示例只展示一行。缺依据或一对多会写入 conflicts，须核实后再导入。旧片未找到确认的首轮方案时按对照样本登记。全程另存副本。

```json
[{"batch_id":"run_demo","prefix":"Left","project_id":"P01","sequence_id":"Q01","shot_id":"S024","take_id":"T01","attempt_id":"V01","purpose":"comparison","evidence":"依据试拍清单的左侧机位和任务摘要"}]
```

```powershell
python -B scripts/h3ids.py old/tasks.json --map map.json --out preview01
# 核对 preview01/preview.json，将已确认的 preview_id 替换下方占位值
python -B scripts/h3ids.py old/tasks.json --map map.json --out import01 --approve REVIEWED_ID
```

第二步重算摘要，变化后须重新核对。新目录内有 tasks.json、reverse.json、report.json 及预览。保留原始任务日志，回退只需重新引用原记录。

## 旧格式任务记录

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

## 阅读旧格式结果

- 首次通过率只统计已有明确首轮结论的镜头。首轮执行失败算未通过。待审、缺失和旧素材不计入分母。
- 素材采用率按实际底片帧率换算。相同摘要的重复源帧只采用一次，分母为所有成功生成底片的总时长。缺少摘要时按镜号和候选号区分，不能自动判断不同候选是否来自相同文件。
- 每秒成片投入为全部新增任务的实际占卡秒数之和除以成片秒数，含失败、重试和只出图的任务。记录不齐就标明已知时长与覆盖数。制作等待是首条启动到最后结束的时间，不能用总和代替。零分母输出暂无数据。
- report.md 是一页复盘。report.json 可逐条追踪候选、模型、输入摘要和选帧。前两份只留项目内。checks.md 只包含固定检查语句，不复制角色名、文件路径或私人笔记。复盘中缺少某类镜头或只用少量样本时，不据此改变默认参数。
- test_h3stats.py 的手算样例涵盖武打、持物和表情三种分类，含 1 次失败、1 次重试、1 镜待审及并发重叠。首轮通过为 1/2，选用为 1.5/4 秒，占卡为 15/2 秒，整段实际等待为 10 秒。这是口径测试，不是模型质量实测。

## 人工计时

开始前指定本地人工计时库、操作人代号、取回的单批 tasks.json、任务前缀和环节。环节可选筛图、修图、审片、剪辑、返工。每段只记到一个明确的任务，跨镜改动请按镜拆分，不要重复登记整段时间。未分配到执行任务的前期工作不会计入。示例均在 scripts 运行。

```powershell
python -B h3labor.py D:/work/time.sqlite --actor editor start D:/work/pilot/tasks.json S001 审片
python -B h3labor.py D:/work/time.sqlite --actor editor stop 1
python -B h3labor.py D:/work/time.sqlite --actor editor correct 1 4.5 --reason "扣去离开座位的两分钟"
python -B h3stats.py D:/work/pilot/tasks.json --labor D:/work/time.sqlite --out D:/work/check01
```

把示例 1 换成 start 返回的编号。同一操作人先停止当前计时再开启下一段。更正填该段应计的总分钟，保留每次修改前后的值及原因。按本机时钟记时，跨人并行的工作分别累计。报表复核完整任务编号和批次，须提供该工时库涉及的所有批次。已有 manual_minutes 总数的任务不能重复叠加计时库记录。

逐镜表只列已结束的已知分钟，未记的环节显示暂无数据。任务覆盖数表示至少登记过一段或已填总数的任务，不保证整段制作时间都已计入。未停止计时另列。占卡累计、首末跨度、排队加总和人工时间各自独立。受管记录未登记定版或未能对应所有选帧时，正式每秒投入保留未知。项目回执、操作人和修改理由均应留在本地。

## V2.2.1　跨场次的旧底片

只把核过的旧场次加到本地 archive.json。字段 catalogs 是数组，每项保留原始 project_id、sequence_id 和全量 tasks。项目不同还须在该项附上 permit，记录获准借用方 target、确认者 actor 和真实依据 evidence。绝不从文件名倒推来源，也不把旧审批自动沿用到新剪辑。

```powershell
python -B h3stats.py current.json --cuts cuts.json --archive archive.json --root media --out audit
python -B h3sources.py cuts.json --root media --registry registry.json --out mapped
python -B h3edit.py validate mapped/bound-cuts.json --root media
```

current.json 是本项目本场次的完整执行清单。registry.json 放在媒体根目录，形如 `{"current":当前执行清单对象,"archive":旧场次清单对象}`，把占位文字换成对象。只保留项目内所需的标识、原始执行记录和许可，不能提交到仓库。h3stats 不传 archive 时保留原有统计行为。未传 root 的统计只核元数据。正式混剪前使用 h3sources 先生成带登记表摘要的 bound-cuts.json，以它作为新版剪辑输入，重走画面与审批检查。历史普通剪辑仍可在原模式打开。

按镜号、候选和原件摘要找到执行，再检查帧率与逐帧边界。执行引用写为 `项目/场次/镜号/候选/尝试/批次`。同一结果来自多次执行时，在 archive 的 bindings 对象中以媒体相对路径为键，明确指定执行引用。撤销复用时把引用加入 revoked 列表并更新本地登记表。已绑定版本渲染、审片导出和正式交付均会重新核对该表及媒体，变化时停止，重新核查和审批。lineage.json 的 affected 按左闭右开区间列出涉及的画面与两侧接缝，未解决则不生成绑定剪辑。lineage.csv 列出每一个输出帧，重复显示同一帧不增加费用。

新增用量分列所有新底片长度 generated、入剪新底片的总长度 entered 和去重后选用的新源帧 selected。相同源帧变速或重复后可有多个成片帧。旧底片保留原执行时间，复用的新增扣额为零。跨帧率总时长按每条底片自己的帧率折算，不能把不同帧率直接相加当成秒数。

## V2.2.1　按实际执行对账

在 scripts 下运行。先为旧版每个场次各生成一份 costs.json，需要对比时用 --prior 指向同项目旧场次。新场次传入齐全的任务和同一次剪辑的 lineage.json、逐条复核表。独立场次不借旧片时，archive 使用 `{"catalogs":[]}`。素材、登记表、工时和输出仅保存在项目侧。

```powershell
python -B h3cost.py current.json --ledger quota.sqlite --sources mapped/lineage.json --prior old/costs.json --reviews reviews.json --labor hours.sqlite --out comparison
python -B h3stats.py pilot/tasks.json rest/tasks.json --cuts cuts.json --archive archive.json --root media --ledger quota.sqlite --out audit
```

第一条读单份汇总任务，第二条可按顺序读取多批记录并在 audit/cost 下另存账本复算。可省略 --sources、--prior、--reviews 或 --labor，未提供的证据保持缺失。报告中逐镜、批次、出图与视频分别汇总。出图任务可以出多张图，占卡按任务记一次。按项目、场次、镜号、候选、尝试和批次对照回执，重复下载不加次数。失败与重试均记，已扣但缺回执的任务保留在分母和 unresolved。元数据冲突先回查原证据，不改旧账。

- costs.json 保存逐次明细。timing 下 known_sum 只加已知记录，缺项见 missing.json。gpu_seconds 表示任务占用卡的时段合计，包含准备与收尾，不能解释为计算核心使用率。elapsed_seconds 是首末跨度。排队、下载与主动工时分别取证，多任务并发时不可简单相加估算等待。
- costs.csv 的差额只比较本轮实际涉及的相同镜号，旧轮缺同镜则合计差额留空。balance.json 用于核对扣额、返工与重复下载。
- usage.json 分列按全部新底片和入剪新底片计算的内部试剪取用率。确认项仅在剪辑、交付长度和帧率相符、来源已核、选段和交付已批准时列出。明确登记 edit_id、delivery_frames、delivery_fps、delivery_confirmed 和实际 review，不得自动代填。未通过的原因见 withheld。
- labor.json 保存计时修订记录。原有环节增加试拍和修订。可用 `pause 1`、`resume 1` 暂停和恢复同一段，用 `cancel 1 --reason "误启动"` 撤销一段。暂停或未关闭列为待核，撤销记录仍保留。时间统一为 Unix 秒。相同操作人不能有重叠活动区间，时钟回退必须先核实。人工分钟是实际记录的已知和，不能外推到全片。
