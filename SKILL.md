---
name: codex-minimaxh3
description: 用 Qwen-Image 2.1 生成或修正关键帧，在八卡 4090 上用 MiniMax H3 生成镜头，逐帧检查并交付可编辑的 HyperFrames 短片。适用于从剧本、分镜、定妆图开始制作视频，以及续拍、武打动作控制、同条件对照和单镜返工。用户提到 codex-minimaxh3工作流、千问生图接 H3、董平武打、八卡自动成片时使用。
---

# codex-minimaxh3工作流

由 Codex 负责读剧本、写分镜、审片和决定返工。脚本负责模型推理、取回素材、技术检测和导出。默认制作静音画面。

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
