# 局部动作实验与独立复测

普通取证仍用 [原有入口](evidence.md)。新提醒默认关闭。仅在能区分色块且画幅固定的镜头上手工框选，不需要安装新依赖。下面的图片坐标来自虚构输入，实际使用先看原图，再更换坐标。框为检查画面原分辨率的左上角 x、y、宽、高，时间段含起不含止，底片从 0 开始，剪辑用全片帧号。

```json
{
  "project":"Tea","shot":"S010","take":"Take1",
  "watch":[{
    "kind":"space","part":"杯与桌","start":0,"end":4,"minimum":16,
    "targets":{
      "prop":{"xywh":[220,140,170,220],"rgb":[22,56,115],"tolerance":50},
      "table":{"xywh":[230,370,130,50],"search":8}
    }
  }]
}
```

从 scripts 目录运行。只有显式加 --trial 才做这组实验检查，不能同时提供已知事件。

```powershell
python -B h3evidence.py take.mp4 report01 --config watch.json --trial
python -B h3watch.py review report01 0 dismiss --actor 复核人 --reason "这镜只拍手离开"
python -B h3watch.py review report01 0 reopen --actor 复核人 --reason "分镜要求从悬空开始"
python -B h3watch.py review report01 0 accept --actor 复核人 --reason "确认需要换首图"
```

打开 report01/index.html，点带编号的按钮看原帧和前后画面。提醒和跟丢按顺序进入 evidence.json 的 watch.alerts 与 watch.pending，编号从 0 开始。triage 下逐条保存采纳、驳回和重开。采纳表示认可提示，若要成为正式问题，需在关联会话的取证页核对部位、严重程度并记录，导出后按[批注回收](approval.md)处理。提示、处理记录和实验评分均不授予审批，不自动重拍。

## 如何选框

- 每个目标在 start 重新标记。默认用框内中值颜色，可指定 RGB。每通道误差 tolerance 默认 36，逐帧在旧框周围 search 像素内搜索，默认 12。尺寸或面积越过首帧的 65% 至 145%、颜色区域消失或遇切点即停止。画外不能推断换手，重新出现后需新框。
- grip 需要 prop 道具和 hand 握点。边缘距离超过 gap 像素时提示，默认 2。可加 handle 与 side（left 或 right）核对把手的画面方向。没有 handle 时按握点方向。新机位另设依据。
- reappear 用重现时的新框，目标与 grip 相同。side 要按前镜和机位依据给出。不会在完全遮挡期间猜测身份。
- space 对 prop 与 table 检查起幅间隙 minimum（默认 8 像素）。若要求完整遮挡，改用 prop 与 screen 比投影宽度。局部遮挡不使用全遮挡规则。
- order 对 prop、giver、receiver 检查交接。框选手实际接触的局部，检查是否在共同支撑出现之前脱手。二维框靠近不证明物理接触。
- 同色背景、运动模糊、相似轮廓或快速变焦可能误跟。请核实 traces 内各帧的 xyxy 边框和实际画面。没报错不能当作通过。

## 如何隔离开发样本与评分

先把实拍样本按原场次分组。不得用已调试的作品、同一底片的裁切或转码版凑样本。每个样本可包含几个不相交窗口。封存者单独保存答案，再把不带答案的配置、样本和 lock.json 给执行人。当前只有带框辅助模式可以做下面的独立评分，无提示数值扫描与指定事件取证明细另见原入口。

```powershell
python -B h3watch.py seal samples.json answers.json excluded.json lock.json --actor 封存人
python -B h3watch.py scan lock.json samples.json out
python -B h3watch.py grade lock.json out answers.json result.json
```

- samples.json 为数组。每行如 `{"sample":"clip1","origin":"room08","movie":"take.mp4","config":"watch.json","held_out_real":true}`。路径相对命令目录。真实独立样本身份由封存人核实，程序只核对声明和摘要。excluded.json 列出调试时见过的场次编号，如 `["room02","room03"]`。
- answers.json 为数组，如 `[{"sample":"clip1","kind":"space","part":"杯与桌","start":0,"end":4,"problem":true}]`。时间窗须覆盖预定容差。同一样本不同问题不能共用重叠的评分窗口。开测前固定框、任务、规则和答案摘要。scan 不加载答案。grade 不读人工反馈，只核原检测输出。该流程是本地实验记录，不验证参与者身份。
- 命中要求同样本、类别、部位和窗口，正常窗口出现任意提醒算一次误报。重复提醒另记 extra。已知异常跟丢且无命中计漏报。正常窗口未判也单列，并阻止提醒启用建议。
- 每类至少 5 个真异常、5 个正常，分类召回至少 60%，合计召回至少 80%，正常误报率不超过 10%。eligible_for_review 只表示可提交人工复核。素材不够或质量不达标继续保持试验关闭。
