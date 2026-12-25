# 按实际取段复核动作

在 scripts 中使用 h3edit 的完整帧表、h3action.compile_actions 输出的列表和逐镜人工记录。

```powershell
python -B h3actionreview.py cuts.json actions.json observations.json review01
```

observations.json 以镜号为键。每个阶段写局部的起止帧、画面区域名、原片上的矩形、可见结果、复核人、原因。局部帧从本镜第一个实际剪入的画面算起，区间左闭右开。矩形依次为横坐标、纵坐标、宽、高。例中的数值仅供说明。

```json
{"S001":{"turn":{"start":18,"end":26,"regions":["head","shoulder"],"box":[22,28,240,168],"result":"toward table","actor":"reviewer","reason":"头肩都可见"},"_checks":{"seam":"pass","quality":"pass","space":"pending","story":"pass","actor":"reviewer","reason":"转身完成，桌面支撑还要核对"}}}
```

报告在 review.json 和 review.html。动作、接缝、画质、空间、叙事与取段长度分列。观察者明确记录冲突时阻断，丢失、裁出、被覆盖、重复或跨底片的过程须补证。不能只看提示语就把预演当作实拍。每阶段保留前、中、后画面地址。明确允许的省略还须记录操作者和理由。整镜通过不代表用户签收。

受管试制的 target 设置 `requires_action_review` 为 true 时，同时提供冻结的 action，复核记录沿用 action_digest 和 observations，并带上实际帧表 action_cut 与 review.json 对应镜的 evidence_digest，写入 action_evidence。重新核查选段、底片和观察摘要，旧版本项目可维持已有流程。

## 独立风险盲测

旧图卡只检查退步。h3evidence.compare_marks 分开保留机器原表和人工补标表。h3watch 的历史模式只用于回顾。启用下列路径须有独立、可使用的真实样本。按源底片族分组，裁切、改名和转码须继续使用原 origin。excluded.json 同时列出开发集、看过答案的历轮素材、复用素材的来源族和摘要。程序能检查声明的来源与内容摘要，无法自动判定隐瞒或伪造的来源。

1. 两位复核者独立标注后裁决。由保管答案的人在离线环境对完整 labels 数组调用 h3watch.digest，只给执行者摘要。答案与扫描文件分开保管。samples.json 沿用 h3watch 每段的 sample、origin、movie、config、held_out_real，禁止加入答案字段或点标。
2. 使用同一条冻结规则先扫描，再交给保管答案的人评分。示例中的变量用真实摘要和两位复核者代号代入。命令在不同权限与人员下分别执行，本地摘要仅用于一致性校验。
3. 所有原始记录、预测和配置不做覆盖。盲评后调参需更换样本。未经核验的合成分数仅测试边界。

```powershell
python -B h3holdout.py scan samples.json excluded.json frozen --answer-digest $answerDigest --reviewers $first $second
python -B h3holdout.py grade frozen labels.json score.json
```

四类各五个异常和五个正常，每段一次。异常只计同窗口、类别和部位的首次有效命中。未判异常记漏报，未判正常禁止通过。全部至少命中 16/20，每类至少 3/5，正常误报最多 2/20 才有资格另行评审。无论结果如何都不自动打开默认提醒、重拍、计费或签收。
