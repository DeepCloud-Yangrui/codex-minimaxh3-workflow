# 两条候选怎样比

在工作流根目录执行 `python -B scripts/h3pair.py pair-config.json review01`，输出独立离线页、每条底片的逐帧 PNG 和 pair.json。打开 index.html，先观察 A 和 B 的动作与表演，再揭示拍法、时间和重试。输入只读。单条候选限 24 或 30 fps、最多 345 帧，长片请按镜头比较。

## 输入例子

```json
{
  "project": "sample", "sequence": "Q01", "shot": "S006", "kind": "contact",
  "variable": "是否加入手部姿势图",
  "takes": [
    {"project":"sample","sequence":"Q01","shot":"S006","take":"first","route":"首帧",
     "path":"first/take.mp4","anchors":{"接住":28},"model":"H3","board":"v3",
     "seed":18,"prompt":"递杯后松手","fixed_refs":["start-v1"],"seconds":102,"retries":0,
     "reviewed":false,"blockers":null},
    {"project":"sample","sequence":"Q01","shot":"S006","take":"pose","route":"关键姿势",
     "path":"pose/take.mp4","anchors":{"接住":34},"model":"H3","board":"v3",
     "seed":18,"prompt":"递杯后松手","fixed_refs":["start-v1"],"seconds":110,"retries":0,
     "reviewed":false,"blockers":null}
  ]
}
```

- 路径相对命令执行目录。可添加 sha256 核对已登记底片。可共用的参考注明实际摘要，变化项写清楚。适用类型有 face（表情）、endpoint（落点）、contact（接触）与 identity（身份）。对比不是自动换拍法。多参考保持手动试验。
- 默认按首帧时刻比较。anchors 使用各自实际动作发生的底片帧号，从 0 起算，勿把计划时刻照抄为观察。双侧同名事件可选作时间零点。缺事件时回到首帧并提示。帧率不同时用两条影片真实帧时刻的并集，短片结束后留空。原速回看受解码性能影响，精确判断请逐帧看原图。
- 先填两条观察，再看成本。仅当 reviewed 明确为 true 且 blockers 明确为空数组时可试剪。请用最新审片记录更新这两项，缺证据保持未审。导出支持都不用、撤回建议或试剪一个区间，区间含起点、不含终点。
- `python -B scripts/h3pair.py current.json proposal.json --pair review01/pair.json --choice trial.json` 会重新检查当前清单、阻断和底片摘要。该结果仅是待确认建议。正式变更须经过剪辑和 h3review 审批，撤回正式批准也要使用原来的撤回入口。
- 追加 `--impact context.json` 可预览撤回所影响的任务与统计。输入给出 project、sequence、records（h3stats 的记录）、spec（含 selected 的编译输入）和 tasks（每行 shot_id 与 depends_on）。输出在副本中撤销本镜与传递依赖的旧选择、列等待任务、重算统计。获得确认后再将 refreshed_spec 和 refreshed_records 交给编译和统计，独立镜头不变。

## 拍法经验从哪里来

可在配置里加入 history 数组。每一行只登记同一项目、场次、镜号、种子下已复核的单变量对照。保留落败、失败和无赢家的记录。例子如下。

```json
{"project":"sample","sequence":"Q01","shot":"S001","kind":"contact","seed":12,
 "routes":["首帧","关键姿势"],"controlled":true,"winner":"首帧","failed":[],
 "gpu_seconds":{"首帧":98,"关键姿势":121}}
```

少于三个同类镜头或三个不同种子只展示试拍方向。样本达标后，若一种拍法胜出超过一半且失败数和平均耗时没有增加，可给出下一次试拍建议。安全起见，不同提示、缺资料、冲突历史、有阻断或同一底片都不推荐替换。样本只代表已登记条件。页面不提交重拍，不授予正式批准。

运行 `python -B -m unittest discover -s scripts -p test_h3pair.py` 检查时刻、缺事件、不同片长、成本更低但被阻断、两版皆退、撤回、跨镜错误和历史样本边界。
