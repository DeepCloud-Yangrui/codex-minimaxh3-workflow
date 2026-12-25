# 从空目录开始

在仓库根目录执行以下命令。demo 要选尚未存在的目录。默认只画一个合成方块放在桌面的本地样例，演练动作、机位、状态记录和报告。示范复核标记不能用于生产。

```powershell
python -B scripts/studio.py workflow init demo
python -B scripts/studio.py workflow check demo
python -B scripts/studio.py workflow next demo
python -B scripts/studio.py workflow resume demo
python -B scripts/studio.py workflow report demo
```

可以在另一个测试目录里移开 S001/support.json，重新检查，看到具体镜号、字段和补正建议。恢复原文件即可继续。report.json 可随时从原始记录重建。人工计时用 h3labor，未记录工时的项目不会给出估算值。对照实验仍从 h3pair 单独进入。

## 实际试制

1. 核准 [研究范围](study.md)，生成冻结 study。以镜号为键提供 [动作](action.md) 的编译输出 actions。packets 用同一批镜号提供 space 机位、support 支撑面及二维点、review 的 actor、status=ready 和 reason。可额外记录预演摘要。三项收在一个本地 JSON 中。画面、动机与试制预算分别审核。
2. 使用 workflow enroll 项目目录 --package 计划包路径，只创建新项目。登记后以 h3trial.inventory 返回的有效计划生成 h3runplan.binding，写入每个任务的 _runplan，禁止使用加入动作表之前的草案版本。
3. 运行 workflow check 和 next 核实缺失项。仅在允许推理的项目上使用 workflow send 项目目录 --jobs 任务路径 --stage frames --out 本批编号。新任务沿用同一 quota.sqlite。status 和 fetch 继续使用 studio 原命令与本批实际输出目录。按 [组间规则](group-gate.md) 核对余额、等待中的回执和前置审核。
4. 先看图，再用已有首帧或首尾模式，禁止为了发视频重复出图。任务旁的同名 .review.json 记录 actor、reason、ready、job（h3runplan.digest 的任务摘要）和 images（按 first_frame_image 与 last_frame_image 键写入原图摘要）。输入按 [实际取段](guide-link.md) 核对。发视频用 --stage all。任务内容放本地，工作机只接收需要的参数与指定输入。
5. 意外中断先运行 workflow resume。原批次未知只允许找回，不能另发。核对回执后用 workflow recover 项目目录 --out 原批编号 --actor 复核人 --reason 说明记录处理。该命令不会退款、冲正或补发。查不到任务时仍需保留证据，按[故障说明](recovery221.md)处理。
6. 用 reviews.json、cut.json 和原始回执重建报告，查看主拍、返工、未判和余量。过组须显式使用 h3gate，工作报告没有内容批准效力。旧单镜用 validate 检查，受管项目不能降级到独立入口。

网络较慢时，workflow send 可用 --reuse 指向同一项目已取回的受管批次目录，多批可以逐个添加。先核本地回执，按原图摘要匹配，再在工作机用同项目的原结果包重建输入。不会省略图片核准、账本预留或放行检查。远端原件缺失时先查本批状态，不自动重发。

## 空闲卡和停拍

派发前的显存检查只是当时的读数。受管请求到达工作机后，先按允许的显卡、至少 22500 MiB 可用显存和至多 5% 利用率检查，再尝试加锁，领任务前复查。抢不到卡时在原批次内每三秒重新检查，等待窗口从工作机开始排队算起，共 120 秒。已经开始的生成不会被倒计时中断，也不会自动重试。遇到锁冲突不要删除锁文件或停止他人的任务。

超过窗口仍未领走的任务按失败记录，排队时间单列，未开工的占卡秒为零。旧回执没有排队证据时保留未知。每条已发请求照计，先核对 tasks.json 与账本，再用 workflow report 查看 pilot。冻结的十二镜试制触发首轮或余额停拍后，workflow send 在联网和扣额前拒绝继续。不得另换项目或改首拍记录来消耗余额。
