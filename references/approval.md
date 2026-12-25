# v2.1.0-alpha.3 逐镜审核、整片确认与退回

旧 --film 仍然只做粗剪。h3review.py 读取 h3edit 渲染目录。候选、审批、交付目录分开。审批记录只在本机保存，不能代替联网身份认证。演练另用独立的模拟账本。只在收到真实的用户决定后登记选版和整片确认。

## 先核对单镜，再锁整片

下面的命令在 scripts 目录运行。把示例人名、证据和目录换成真实记录。每个项目用独立的审批目录。同一项目准备并行交付不同剪辑时使用各自的账本。

```
python h3review.py page E01 --other E02 --out compare01
python h3review.py status E02 --ledger review
python h3review.py record E02 --ledger review --targets all --kind technical --value pass --actor QC --evidence "规格复核单 01"
python h3review.py record E02 --ledger review --targets shot/S024 --kind visual --value pass --actor director --evidence "握点复核单 02"
python h3review.py diff E02 --ledger review
```

逐项补齐其余待审镜头、切点和事件。技术检查提示有意停顿或黑场时，先看画面再填写 --reason。视觉记录要看实际画面。技术和视觉通过后，按用户选版用 record 的 --kind selection 登记。决定可选 pass、reject、withdraw。--targets all 只对镜头、切点和事件有效。旧版完全匹配的决定可沿用，旧审批不能直接当作整片决定。

diff 对比当前画面和账本里最后一次明确锁定的整片。它列出新增、缺失、乱序、镜头内容和时码变化，提示消失或新增的切点、事件和帧数差。区间从零计，含起点不含终点。同镜再次出现会有不同的出现号。必要时在相邻同名片段的每个取帧行填不同的 clip_id。可在 cuts.json 填 sequence_id，并用 events 将事件名映射到关联镜号列表。

```
python h3review.py confirm E02 --ledger review --value pass --actor director --evidence "整片签收单 03" --reason "新剪辑增六帧，字幕、动作声及接缝已逐段复核"
python h3review.py release E02 --ledger review --root media --out release01
python h3review.py restore E01 --ledger review --root media --out replay01
```

confirm 在账本新增带时间与唯一编号的 cut-lock.json。这里保存独立的完整镜序、片段号、时码、事件、取帧及无损摘要和本轮决定的依据。改版必须写明原因。审批被撤销或补录后再确认整片。整片撤回用 confirm --value withdraw，镜头撤回用 record --kind selection --value withdraw。仅恢复旧片不授予新的批准。正式导出还会核实源文件，复制后再查记录。没有 release.json 的目录不能交付。

## 时长变化怎样保护外侧画面

```
python h3edit.py replace E01/cuts.json patch.json --range 108 179 --retime --id E02 --root media --out E02
python h3edit.py compare E01/cuts.json E02/cuts.json --allow 108 179 --out proof.json
```

变长补丁必须从 108 开始独立填写。两端均需完整渲染。比较时保留逐帧来源、裁切、图层和无损 RGB 检查，移位区按新旧帧对应表核对。例如加六帧后旧 F184 对应新 F190。E02/comparison.json 记录保护区、帧映射和越界修改。若原片仍是当前锁定版本，确认新剪辑时还会对锁定版再次检查指定修改窗口。多轮未签收变动须逐轮保存比较报告，不能直接假定保护区一致。切点、字幕与音效需复核起止和跨区段事件。


## 必要审片和批注回收

带 --ledger 和 --actor 的 page 命令在生成比较页时登记右侧候选的必要会话。--scope 是供人查看的审阅范围，不限制可记录的帧。只浏览时可省略这两个参数，但这种页面的批注只能手工核查，交付检查无法发现未登记的意见。

```
python h3review.py page E01 --other E02 --out compare02 --ledger review --actor director --scope "整片与交接处"
python h3review.py notes E02 --ledger review
python h3review.py ingest E02 --ledger review --file review-会话号.json
python h3review.py issue E03 --ledger review --issue 问题号 --value fixed --actor editor --evidence "已修复，见新版 F120"
python h3review.py issue E03 --ledger review --issue 问题号 --value verify --actor director --evidence "已查看新版 F114 至 F126"
```

1. 打开 compare02/index.html。左右键逐帧。画面位置以右侧候选为准。填部位、问题和严重程度后点击“记录本帧”。浏览器允许时按会话保存草稿。浏览器存储不可用时，手工导出 JSON 后再关闭。保留原始页面、session.json 和原受审剪辑目录以便核对。
2. 一轮结束时导出完整回执，零意见也要导出。回执针对该轮已登记的右侧版本，导入时使用当时的原剪辑目录。缺件、版本不符、批注号冲突会阻止导入，问题副本保存在账本 quarantine 目录。重复交回同一份不会重复记账。已封存的会话需要补充意见时，另建必要会话，或者用 reopen 重开已有问题。账本由一人按顺序写入。
3. fixed 表示修复待核，仍然阻止交付。verify 由复核者看过实际证据后登记。确认后才能重新签收整片。仅在用户明确接受例外时用 accept-exception，附上 --reason 和用户决定的证据。reopen 后立即恢复阻断。建议项可以留档，不阻断。切换剪辑不会消掉未解决的阻断项。notes 会按底片摘要和源帧列出当前剪辑的可能位置，需要人核实。
4. 老版数组批注用 python h3review.py preview-notes E02 --file review-notes.json 只读预览。逐项核对后在新会话重新登记。缺版本、无摘要的不能当作已收到的正式回执。离线回执靠登记和回收管理，浏览器未知的未提交内容仍须审片人负责核实。

脚本集成可用 h3notes.open_session、evidence、receipt、ingest。单独执行 session 只登记会话，适合有配套导出逻辑的审片工具。普通用户用 page 一步生成会话和页面。

### 恢复旧剪辑后如何复核

每条阻断意见按最后一次决定的剪辑编号和整片摘要生效。换版或恢复旧剪辑时，即使两份文件画面一样，编号不同也会显示 recheck。若上一轮已经核实修复，复看当前剪辑后可用 verify 登记新的证据。若上一轮只做了修复或接受了例外，须在当前剪辑重新登记 fixed 再 verify，或按用户明确决定重新登记 accept-exception。重新切回另一版仍需核对该版。意见复核完成后还需确认整片。
