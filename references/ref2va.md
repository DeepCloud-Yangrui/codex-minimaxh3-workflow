# v2.0.0-beta.1 多参考试拍

原五种模式继续使用 FL2VA。人物眼神或小表情从首帧起拍，明确起止用双端，接触或遮挡有要求时保留同条件的中间姿势对照。若需要分别指定造型、场景和动作参考，再显式选 ref2va。它是独立试验入口，不能自动接收千问的改图参考，也不会自动替代任何已批准镜头。

## 试拍任务

在本地的素材目录中保存任务 JSON，路径相对于任务。先写明每份素材的作用和排除内容，video_prompt 只写动作、节奏和摄影要求，不手写图片编号。示例要求 motion.mp4 为 24 fps、73 帧单路静音视频。

```json
{
  "prefix":"Lift", "mode":"ref2va", "width":896, "height":384, "frames":73,
  "video_steps":20, "video_seed":219,
  "refs":[
    {"path":"coat.png","role":"服装","rule":"保留袖口与衣料，忽略人物身份"},
    {"path":"motion.mp4","role":"运动","rule":"只参考手腕动作和停顿","events":[5,32,65]}
  ],
  "video_prompt":"中近景固定机位。人物先看杯子，右手握紧杯柄，抬到胸前停住。"
}
```

在 scripts 目录中先验证、检查服务器，再用原命令提交。只在空闲且获准使用的 GPU 上试拍。

```
python studio.py validate path/to/shot.json
python studio.py doctor
python studio.py run path/to/shot.json --parallel 1 --detach --out trial01
python studio.py status trial01
python studio.py fetch trial01 --wait
```

- doctor 先检查基础环境。运行时另查 Ref2VA 剪枝权重、音频 VAE 与原生参考节点。音频 VAE 仅为节点依赖。工作流不送入、不生成声音。只用已有环境，不下载模型。缺少条件会返回错误并停在候选。
- 图片最多 9 张，视频最多 3 条，每条 48–360 帧，总计不超过 360 帧。视频只接受经核验的静音 MP4，不下载网络素材。图片与视频的编号分别从一开始，按数组次序产生，角色和规则随素材移动。不能混用首尾帧、guides 或 Turbo。
- 参考视频保留原文件。节点先截到生成长度以内，再向下取合法 17k+5 帧。72 帧参考实际只能用前 56 帧。events 从零计，事件在有效区间外一律退回。即使事件未丢，出现截短时也须明确设置 allow_truncate 为 true 才提交。原片有声时请先在项目内准备获准使用的静音副本。
- 任务回执写在本机 receipt.json。断线时用 status 看本批正在运行的队列或历史，随后用 fetch 继续取回。私有服务结束后以任务日志与 results.zip 为准。未获得回执先检查原输出目录，不能靠另取名字盲目重发。
- 每次任务保留图、参考、完整视频、执行图和文件摘要。原始任务和来源备注只留本地。tasks.json 记录独占工作进程的占卡时间段，含加载及退出，GPU 显存峰值是每两秒采集的整卡数值，可能漏掉瞬时峰值。
- 回退时改用原首帧、双端或姿势任务。独立保留参考试拍文件和真实失败记录。对照组不能混入正式剪辑。
