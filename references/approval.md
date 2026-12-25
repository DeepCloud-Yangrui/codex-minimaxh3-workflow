# v2.1.0-alpha.2 逐镜审核、整片确认与退回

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
