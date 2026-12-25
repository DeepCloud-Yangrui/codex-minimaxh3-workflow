---
name: codex-minimaxh3
description: 用 Qwen-Image 2.1 与 MiniMax H3 完成分镜预演、连续镜头生成、逐帧剪辑、审片与可编辑 HyperFrames 交付。用户提到 codex-minimaxh3工作流、千问生图接 H3、董平武打、八卡自动成片、Ref2VA 试拍、换镜或恢复选版时使用。也可独立做角色道具连续性核对、字幕调色与制作复盘。
---

# codex-minimaxh3工作流

V2 由 Codex 读剧本、写分镜、看实际画面、提出返工建议并执行脚本。保留已有选版，用户决定是否采用新候选。默认制作静音画面。升级、退回、测试和证据范围见[版本记录](references/versions.md)。

## V2.3.0 从动作预演到试制复核

1. 新人先按[快速上手](references/quickstart.md)跑通离线样例。正式试制先[冻结片单与范围](references/study.md)，记下每镜动作、可见区域、时长、前后依赖和通过标准。开始拍摄前明确谁做决定、可以调用什么、用多少。
2. 在[动作表](references/action.md)里写清动作从哪开始、最后应该看到什么。对照[连续状态](references/state.md)记录跨镜的握法、接触点、遮挡和重现。用[镜头设计](references/camera.md)和[剪辑余量](references/handles.md)检查终点是否还在画内。必要时先做[二维动作预演](references/animatic.md)和[透视空间预演](references/space.md)，再核准[真实引导输入](references/guide-link.md)。
3. 原片取回后按[逐段复核](references/action-review.md)分别判断接缝和动作。没看见的支撑点保留待核。改剪从[重剪影响](references/recut.md)追查受影响的声音、时点和复核项。保留原片与原有审批，不代替用户签收。
4. 用[分组试制与发布核对](references/pilot230.md)查首轮、可用、待判和冻结余额。工作机在原受管请求内限时等卡，已开始的任务不自动重试。中断先查原批次。触发停拍就保留旧成绩、失败原因和额度，不能换号重发。

## V2.2.1 先登记拍摄计划，再按组执行

- 新的受管项目先按[计划和账本](references/runplan.md)登记主拍、目标帧数、前置组和上限。将登记返回的版本和摘要带到每个任务。旧账本先迁移副本，核查未匹配项。未登记的历史项目没有分组放行证明。
- 按[任务尝试与恢复](references/attempts.md)区分预留、已发、失败重试和改拍。未知请求只查原回执。[故障恢复](references/recovery221.md)说明如何查账、何时可以冲正和怎样安全回读旧工程。
- 组内审完真实素材，用[组间放行](references/group-gate.md)登记复核。旧审核被撤回或底片变更后停止推进。按[实际剪入帧](references/trial.md)查首轮，按[旧来源与耗时](references/stats.md)另计返工与复用。所有技术判断均不替代内容审批。

## V2.2.0 先确认要拍什么，再查实际画面

1. 旧项目先留[素材和审批对照清单](references/baseline22.md)，用副本演练。新建整片时使用 managed 分镜。把观众要看懂的变化写入[导演意图](references/intent.md)，用[节拍预演](references/beats.md)判断起势、关键动作和收势分别有什么画面依据。静态复用须明说。
2. 追踪[跨镜接触和遮挡](references/continuity.md)。谁接、谁松手、手或道具何时再出现都留证。用[拍法与余量](references/handles.md)选择镜头长度，先保留手头可用的底片和重剪空间。先发 frames 阶段，再看[实际首尾图](references/first.md)并核实指纹。图不合格不要用视频额度试运气。
3. 受管任务用同一账本。发出后不明先查回执，网络不稳可[复用同项目输入和分件续取](references/transfer.md)。按本次批准的上限和先后顺序做[定向试制](references/trial.md)。首轮、返工、待拍和未审分列，不代替用户定版。
4. 按[底片事件和剪辑帧表](references/events.md)对照计划与实片。裁切、重复、删帧、换版都要跟进。缺独立实片证据时保持[实验提醒](references/watch.md)关闭。真实声音有授权才按[实际画面听审](references/sound.md)。无声项目不要生成占位声音、模拟听审或声称已核实对白。

## 生产与交付的通用步骤

1. 沿用旧单镜 JSON 时直接 validate。整片从[分镜和任务编译](references/plan.md)开始。先检查角色道具、首尾图来源与上游依赖，逐镜核对任务再提交。按[试制额度与续传](references/production.md)给全片建一份账本。受管任务用 h3quota run 或 studio run --ledger。独立单镜不提供账本时会提醒未计入。取回中断先找原回执，避免重复开拍。
2. 按项目已定顺序试拍。没有指定时先选表情、接触和遮挡等最难的三镜。需要时手动使用[空间示意和姿势对照](references/pose.md)。在[原帧证据](references/evidence.md)里看风险位置，按[候选比较](references/pair.md)同步看同一动作。自动提醒有漏报，人物身份、握点和接戏仍需看原片。对照收益不稳定，默认不加姿势图。
3. 取片后按[批注与整片确认](references/approval.md)收回所有必要会话，修复后重看受影响区间、两侧接缝和整片。改镜长要按帧偏移核对保护区，再检查字幕和声音。收到明确的选版和交付决定后才登记批准。
4. 默认保留静音母版。需要声音时按[音画复核](references/sound.md)确认素材可用、同步点和实听证据，缺项时关闭有声交付。按[文件交付](references/delivery.md)逐项核对本次确实要交的版本。仍有阻断或缺回执时只交工作候选与问题清单。
5. [制作复盘](references/stats.md)分别统计尝试、技术通过、内容通过、剪入和交付。只有已定版且数据完整时才报最终采用率和每秒成本。旧作品恢复和兼容范围见[版本记录](references/versions.md)。

## 按目标选择入口

- 单镜创作直接沿用下方原命令。只想查看、剪辑或复盘本地片段时不联系服务器。正式动工前先看项目约定、原始素材和已有审批。
- 新作品先给出人物目标、阻力、转折、结果、情绪与视线方向。按[资产与场记](references/assets.md)分别记录人物、道具、场景和动作事件，再按[分镜预演](references/plan.md)输出双版预演与试拍顺序。清单有冲突时先修图。不能从没有核对过的草图继承选版。
- 原有项目先读[项目导入](references/project.md)，区分底片索引与全片帧号。现有逐帧表优先，原件只读。导入新项目时指定交付帧率，H3 本身仍按 24 fps 生成。
- 表情先选首帧，落点固定选双端，精确中段另做姿势引导对照。明确需要同时参考身份、场景或动作时才使用[实验性全参考](references/ref2va.md)。它与千问改图是两种输入。保留不加动作视频的对照，核对参考事件是否被截断。
- 精剪读[逐帧取片](references/edit.md)。改动前列出允许变化的帧段，先核对底片、裁切和选帧，再决定是否重拍。随后按[审片与选版](references/approval.md)建立双画面对比、批注和决定记录，旧 --film 输出只作粗剪。待审内容不进入正式版。
- 只对选定画面做[调色、字幕与分轨](references/post.md)，保留静音母版。另用[制作复盘](references/stats.md)核算失败、重试和素材采用率。旧任务缺失的数据标为未知。

## 确定任务边界

1. 读当前项目 AGENTS.md、选版时间线和已审批记录。优先复用锁定的造型、底片、轨迹与取帧表。已有项目只在新建的候选目录做实验，保留用户选版。只测生图时停在图片阶段。
2. 按用户的服务器约定先读 个人服务器资产清单，再运行 doctor 核验身份、模型路径、显存和空间。配置、模式及报错处理见 [运行手册](references/operations.md)。
3. 按因果动作列出每镜编号、源素材、长度、景别、镜头侧、主体朝向、两手和道具的起止位置、运动节奏和衔接点。先保动作再考虑运镜。写入项目下的分镜表和逐镜 JSON。相互依赖的镜头按顺序拍，只有独立镜头与对照组并发。

## 执行

在镜头工作目录用 PowerShell 执行。将 $s 设为本 SKILL.md 所在的实际目录。模板 [shot.json](assets/shot.json) 是可运行的虚构宋代骑将例子，先复制到项目中并按本镜改写。

```powershell
$env:PYTHONUTF8='1'
$cli = Join-Path $s 'scripts\studio.py'
$fin = Join-Path $s 'scripts\finish.py'
python -B $cli doctor
python -B $cli validate .\S001.json
python -B $cli run .\S001.json --out .\候选01 --film
```

- 开放动作选 first_frame。已有定妆图时用 reference_image 让千问改图。已有确切起幅时用 existing_first_frame，避免再次重画。
- 落点要精确时选 first_last_frame，千问先生成起幅再以其为参考改出落幅。起幅已有而落幅待画用 existing_first_generate_last_frame。两端均锁定用 existing_first_last_frame。
- 复杂动作先用 `--stage frames` 单独出图，实际打开首尾帧检查脸、发饰、马匹、持械和遮挡。通过后用已有帧模式引用输出 PNG。续拍取上一镜质检目录的 end.png，不能拿预设尾帧冒充真实末帧。
- 多镜使用 `run S001.json S002.json --out 候选02 --parallel 2 --film`。顺序按命令行，不能按完成时间拼接。做 A/B 时去掉 --film 并分开审片。长任务用 --detach，断线后执行 `fetch 候选02 --wait`，避免重复提交。
- 复杂武打必须阅读 [动作与审片](references/review.md)。武器位置不清或手未握住，优先改首帧。保留无引导的同条件对照，实看分帧图后再定夺。

## 验收和交付

自动成片读取每镜 qa/qa.json、edit/check.log 和 edit/review/qa.json。人工打开逐帧图与视频，检查起落幅、速度、连续性、黑帧、换脸、文字和持械。技术通过只代表格式与检测项通过。记录缺陷发生的帧号、判断与证据。每个失败镜头默认只自动返工一次，再失败则并列保留并说明原因。不要用转场掩盖问题。

交付成片、可编辑工程、取帧依据、提示词及种子。区分已实跑与仅配置功能、候选与已批准镜头。需要进一步编辑时读取 hyperframes 和 hyperframes-cli。默认不生成音频，不混入原片音轨。

基于 [JiaYang-BUAA 的原版](https://github.com/JiaYang-BUAA/codex-minimax-h3-video-skill/tree/d806993578399277108d0bb2fe36285292d42235) 的四种约束模式、续拍和验收流程开发，保留 [MIT 许可](LICENSE)。本版使用 SSH、离线 Diffusers 和原生 H3 图，无需 Director 自定义节点。
