# 新片试制时怎样控制次数

先准备项目号、场次号、全部目标镜号、允许尝试的视频总数和图片总张数。所有候选及返工共用同一个本地 SQLite 文件，重复初始化会报错。任务编号与开拍参数取自同一次读取。同批输出名重复或同一镜头的同一候选出现两次，先拒绝整批再让你修正，额度保持原值。把它和回执一起备份，放在受控的项目目录里。从 studio.py run 加 --ledger 或从 h3quota.py run 启动，都用同一个本地账本检查。受管拍摄单缺账本或缺编译凭据会停下。兼容的非受管任务省略账本时会明确提示未计入项目。两台电脑若各用一份拷贝不能防止超拍。

在 scripts 中执行。以下为虚构三镜计划。

```powershell
python -B h3quota.py D:/work/plan.sqlite init --project Demo --sequence Q01 --video 5 --images 6 S001 S002 S003
python -B h3quota.py D:/work/plan.sqlite status
python -B h3quota.py D:/work/plan.sqlite run D:/work/S001.json --stage frames --out D:/work/pictures --detach
python -B studio.py fetch D:/work/pictures --wait
```

先看完静态分镜的干净版与说明版，再挑表情、接触和遮挡三个风险点试拍。出图和视频分别使用不同的 attempt_id。原始方案用 primary，同条件比较用 comparison 与不同的 take_id。重拍改变种子或动作时使用 repair 和新 take_id。原条件执行失败才使用同 take_id 和明确的 retry_of。由 h3compile 出的任务要在拍摄单修改，再核对新指纹。

```powershell
python -B h3quota.py D:/work/plan.sqlite run D:/work/ready/S001.json --out D:/work/pilot --parallel 1 --detach
python -B studio.py status D:/work/pilot
python -B studio.py fetch D:/work/pilot --wait
```

也可以使用下面这条命令替代前面的 run。两种写法二选一，同一个 attempt_id 不能再次提交。

```powershell
python -B studio.py run D:/work/ready/S001.json --ledger D:/work/plan.sqlite --out D:/work/pilot --parallel 1 --detach
```

受管出图任务只能用 frames。要拍视频，先给已选原图做首图核对，用新编号编译，再以 all 派发。任务在本地校验、转图和打包后才进入整批占额，包含首图的项目还会复核编译凭据。回执的 budgeted 标记是否走额度检查。遇到断线先查 status 并补取 tasks.json，只有与原回执、镜头、候选和阶段对应的明确失败才允许带 retry_of 重试。重试要用新编号，一个失败只接一个后继。账本不自动恢复额度。

一次 all 给每条任务记一次视频。另按需要新绘制的首尾图加 0、1 或 2 张图。frames 只计图片。先在同一事务里给整批占位，拒绝跨项目、重复尝试和超过剩余次数的请求。每个还没开拍的镜头保留一次视频额度。拒绝的整批不会扣减。占位成功后传输中断、实机失败及重拍均保守计入，不能用删除记录恢复次数。

若连接中断，先查输出目录的 receipt.json 和远端状态。上传未完时不能把没有 run.log 理解为任务失败。只用原输出目录 fetch，不再次 run。大包取回中断，保留原目录和 download.part，使用下方命令。先核对远端任务号、文件大小和已下载部分的 SHA-256，再用 SFTP 续传，最后核整包和工作机清单。已有部分不符时停止，保留现场。把同一回执复制到空目录重新取回，不能混入另一批的文件。需有 OpenSSH 的 sftp 和工作机上的 head、wc 与 sha256sum。

```powershell
python -B studio.py fetch D:/work/pilot --wait --resume
```

不要把实验计数当作机器实耗，用各批 tasks.json 和 h3stats 对照。需要按镜登记时间，见[人工计时与复盘](stats.md#人工计时)。时间不全或选版没定就保留未知。

## 扩拍与交付

- 三镜分别核对人物、持物、交接顺序、可用时长和接缝。如果动作失败，先找可剪区间、其他候选或更简单的构图，只有缺少必要画面时才重拍。没有足够额度就保留缺口、底片和回执。
- 在工作副本演练一镜等长替换、加长、恢复。维护变更区间，逐帧对照未改位置，再看受影响字幕、音效与两侧接缝。模拟意见放单独的模拟账本。不能将模拟通过记录转为真实签收。
- 一份新片至少保留计划、引用、回执、候选、取帧表、母版、待复核项及时间记录。分别统计首次尝试与补拍。工作样片明确标注候选，正式包再按[逐文件交付](delivery.md)核对。

## 一次十二镜试制的实测

- 先拍表情、交接、遮挡，交接多拍一条姿势对照。三镜有可用区间才继续九镜。图片共 17 张，其中首图修订 5 张。视频共 13 条，全部能解码。剪入 12 条共 864 帧，24 fps。仅作内部试制。
- 同一交接动作在增加一张姿势图后，手和背景出现风格变化。普通版足以交代先托住再松手。该组暂不推荐自动加姿势图。另一镜出现杯把方向变化，收紧到人物反应可以避开矛盾，但仍缺少连续持物的证据。
- 实机用同一张回执从 4096 字节开始续传，解包后的图片与原件一致。另在副本换一镜、增加 6 帧，均复核其余 768 帧，恢复后 864 帧全部一致。
- 字幕版能检查画面和入点，真实声音、内容选定和最终成本仍待确认。不要把一部小样的结果推广到其他题材。

新项目先[登记拍摄计划](runplan.md)，将主拍、动作、组序和预算绑定。有历史任务的账本只在副本迁移。按[执行链](attempts.md)恢复中断，按[组间放行](group-gate.md)冻结前组审片材料。
