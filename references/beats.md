# 先排动作，再决定拍不拍

在项目副本修改分镜。旧的起、峰、止仍可原样打开。没有声明动作类型的镜头只看构图，旧版重复三次的同一帧会在覆盖表中标出。静止镜明确写 `still` 后允许一幅图。

```powershell
python -B scripts/h3plan.py preview D:\片子 预演.json --out D:\片子\比较一
```

先打开新目录的 `index.html` 看干净版，回答观众是否看懂。再看注释版，核对触发、视线、每步起止和反应。最后打开 `coverage.json` 对照每幅图的路径、摘要、是否重复及新增切点。页面时间用整片帧号，从 0 开始。JSON 的 end 不含在本段内。

## 每个镜头可添加 performance

沿用原来的 `purpose`、`cause`、`gaze` 与 `reaction`。下面是 72 帧镜头中增加一幅插镜的写法，直接放在镜头的 `performance` 下。三幅图路径均相对项目根。

```json
{
  "kind": "action",
  "understand": "她看见杯沿挂着水滴，所以停了一下",
  "poses": [
    {"phase":"start", "frames":24, "image":"看向对方.png"},
    {"phase":"peak", "frames":24, "image":"杯沿.png", "insert":true, "label":"找水滴"},
    {"phase":"end", "frames":24, "image":"低头.png"}
  ]
}
```

- 插镜带来的两处新切点需要重审。片长仍为 72 帧。没有杯沿图时去掉 image，改填 `"source_kind":"placeholder"`。干净版留空，注释版显示缺图，报告降为构图预演。误写 73 帧会停下，不能挤占下一镜。
- 静止用 `still` 的 start。动作或表情用 `action` 或 `expression` 的 start、peak、end。交接用 `handoff` 的 prepare、contact、hold、release、end。托稳排在松手之后会被拒绝。
- 点头用 `nod` 的 start、dip、return。缺少回正只保留构图预演。微笑用 `smile` 的 start、smile、end。这两类要把 `intent` 写成该镜最新的 purpose。改选微笑时同步修改动作、反应和镜头意图，在 `replaces` 写旧意图，在 `choice.reason` 解释为什么改。
- 可添加 `"choice":{"status":"adopt","reviewer":"导演","reason":"前后关系清楚"}`。pending 表示待审，reject 表示退回。选择只对本轮预演有效。正式采纳仍要按成片复核，预演不会产生选版、放行或模型任务。

## 来源与局限

`image` 可为文件名或原有带 path、sha256 的图像记录。实片记录要保留 kind 为 actual、source 和 index。需要追溯实际事件时另用[实片事件核对](events.md)。预演中的实帧来自用户登记，预演程序未逐帧回查底片。

默认来源为 image。草图写 `source_kind` 为 sketch，人工核对后才可写 checked 为 true。说明图写 marked，干净版会隐藏。已声明的标注图与未核草图禁止直接用作模型输入。程序比较已登记图片的解码像素，能识别改名和无损重编码。未经声明的文字、手绘标记、裁过或有损重压的副本仍需人看。尺寸与 RGB 像素完全相同算重复，64 像素缩略图逐通道平均绝对差不超过 3 只提示相近，原图和时长保留。画面变化也可能仅来自噪点。

空间示意使用 h3pose 导出的检查表。将单幅姿势写成 `{"phase":"peak","frames":24,"source_kind":"pose","checks":"排位/checks.json","camera":"side","image":"排位/clean/side-20.png"}`。程序核对机位、路径和图片摘要。二维降级仅可预演，其他机位未核。空间示意不能代替真实视角验证。

```powershell
python -B -m unittest discover -s scripts -p test_h3beats.py -v
```
