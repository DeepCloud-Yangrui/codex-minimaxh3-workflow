# 首图先演哪一步

在分镜根对象指定 `"managed": true` 时每镜都要有 intent。也可以逐镜给 shot 加 intent 先试用。旧分镜不填时按原规则编译。先用下列离线命令列出需补录的镜头，返回 2 表示有缺口。输出为新文件，不更改原片，不产生选片决定。

```powershell
python -B scripts/h3intent.py D:/work/tea board.json --spec shoot.json --out D:/work/tea/intents01.json
```

沿用 [拍摄单](plan.md) 的 action_beats 和视频提示词。给一个要求「先低头，听见招呼才抬眼」的镜头加下面的字段。image_prompt 写「乙尚未抬头」，视频提示写「乙听到招呼后抬头」。若改用既有图，把原生图指令放入 intent.first_text。尾图同理用 last_text。真实生成提示优先于这些补录的文字。

```json
{
  "intent": {
    "goal": "认出同事",
    "audience": "被叫住后才抬眼",
    "props": ["杯"],
    "allowed": ["眨眼"],
    "states": [
      {"subject":"乙","key":"视线","start":"低头","end":"抬头","first":"低头"}
    ],
    "cues": [
      {"slot":"first","any":["尚未抬头","低头"],"avoid":["抬头"],"why":"先低头"},
      {"slot":"video","any":["抬头"],"why":"听到后反应"}
    ]
  }
}
```

- states 的 start、end 是分镜要求，first 和可选 last 是给实际首尾图指令标出的状态。若有尾图文字须填 last。按主体和属性逐条比对。不许把落点写成起点。
- cues 中 slot 选 first、video、last。any 组内至少出现一个词，avoid 列出明确冲突。留意不同语言、否定、多个角色与否定范围。这里只做局部文字核对，不能判断自然语言的全部含义。提示有歧义时按主体细分，重写起始条件后再编译。图像仍须看原件。
- 改戏时给 intent 加 revision，填写 actor、before、reason，同时更新动作、首尾状态、镜头要求和相邻接缝。修改后原任务的确认指纹失效，需重新确认。未提供依据不可用一句「已经通过」绕过检查。
- 缺少必要信息和明确冲突均不产生可发任务，具体镜号及字段见 schedule.json。意图记录保留在本地，不发送给生成模型。
