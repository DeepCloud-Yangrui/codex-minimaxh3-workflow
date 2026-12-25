# 换剪后重新核对画面与声音

在 scripts 中运行，输出目录必须是新目录。旧剪辑、旧音轨和旧审批不改动。

```powershell
python -B h3recut.py original/cuts.json candidate/cuts.json events.json tracks.json review02
```

- events.json 为 h3events 的底片事件数组，每个事件有项目、场次、镜号、候选、执行、原片摘要、局部框、起止帧与证据。范围使用左闭右开。用 role 区分 contact 接触、settled 落稳、release 撤指等，声音清单上的 role 也要一致。计划点仅作搜索。非唯一、裁出、覆盖、缺失、变速和跨段位置都要重看。区间可以标出检查范围，不能冒充精确声点。
- tracks.json 可直接使用旧 h3post 计划作预估。完整对照请提供 old 和 new 两个对象，各自含 plan、实际母版 master_sha256、分轨摘要数组 stems 以及版本 revision。有变化时重新核对。notes 为原有批注数组，每条含 id 和 frame。extra_requests 表示拟议新任务数，不填则待核，程序不启动生成。
- 对应首中末的真实听感在 new.heard 登记，每项写 part、heard、actor、note 和 master_sha256。new.dialogue 的两条台词分别保留授权范围、台词、分轨和成片摘要、口型、清晰度、音量变化及实际听审记录。listening_gaps 只提示缺项。最终交付还要通过原有的文件、分轨授权、信号、实际试听和人工签收流程。
- impact.json 将计划搜索点、实际事件候选、听审记录分开，列出剪辑变动、消失的事件和批注、字幕与声轨复查单。options.html 对比时长、画面损失、切点和附加任务。未批准时选版保持原剪。需要验证底片文件时，另以 h3edit validate 和项目根目录逐项核对来源摘要。

例如在 24 fps 下，F671–676 对应 48 kHz 下的采样窗口 [1342000,1354000)。画面落稳的候选范围不代表唯一接触声点。F704 若只看见指尖离开，就只标记撤指。技术测试信号最多允许偏差一帧，24 fps 为 2000 个采样，30 fps 为 1600 个采样。授权声音不齐时继续保留静音交付路径。
