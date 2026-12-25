# 从剪入段绑定参考与引导帧

在分镜的拍法选项中设置 `guide_link` 指向项目内 UTF-8 JSON 清单。旧单镜、既有审批和未启用新绑定的工程保持原入口。用 `python -B scripts/h3guidelink.py input.json review` 生成绑定表、原帧核对 CSV 与外观差异网页。以下展示清单字段，路径、摘要和批准信息须来自实际文件。先用 `python -B -m unittest discover -s scripts -p test_guide_link.py -v` 运行离线样例。

```json
{
  "shot":{"shot_id":"S007","width":768,"height":448,"gen_frames":90},
  "frame_map":"camera.json",
  "mode":"existing_first_frame",
  "assets":[
    {"slot":"first","path":"face.png","sha256":"实际原件摘要","role":"取件人","phase":"准备","approved":false},
    {"slot":"guide","local":36,"path":"turn.png","sha256":"实际原件摘要","role":"取件人","phase":"转身","approved":false,
     "expected":{"glasses":true,"screen":"right","seal":"left"},"observed":{"glasses":false,"screen":"left","seal":"left"}}
  ]
}
```

- frame_map 可填 h3camera 的相机文件或整数数组。若从源片 F9 起剪入 72 帧，局部 0、36、71 对应原片 9、45、80。真正首尾在 0、89，不能混用。仅内部引导需要 local。重复、逆序、碰撞、端点和超过 16 个点均退回设计。
- 输入槽 first、last、guide、reference 对应已有首图、已有尾图、原生中间引导、生成首图的参考。ref2va 只能使用 ref 槽，保留原有数量和时长限制。所有实际文件均须逐一列出。绑定清单登记审批与来源，任务本身仍按原入口填写模式与真实文件。
- 外观 expected 与 observed 可比较人物、左右手、衣色、镜片、封条、光向等命名字段。仅 screen 可用注明根据的 reverse_angle 说明反向。其他例外逐项保留 exceptions 里的 actor、reason、from、to。任何未说明差异都要复核。
- 图上文字、箭头、拼图、身份核实等仍需人看。标注 flags、预演 PNG 标记与登记摘要由程序查。批准派生图需单独保存，填写 derived_from、parent_sha256、derived_approved、reviewer。不得将标注图直送。文件、镜号、时长、模式、尺寸、取帧或复核变化后重新绑定。
- 调用 `pin(spec_path)` 返回可放入本地任务的 _guide_link。该标记只留在本地。工作流在校验、封包后预留前、受管派发前重读清单并核验真实文件。占额后发生变动时，停止发出并查原预留。复核报告不代表签收作品。