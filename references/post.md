# 画面后期、字幕与独立音轨

画面先选版。使用已通过剪辑复查的本地静音文件，把输出写进新的候选目录。后期工具不会替换原片、批准作品、下载素材、从参考影片提取音频或自动生成声音。所需依赖为 Python 3.10+、Pillow、FFmpeg（含 libass、libx264、ebur128 等）和 ffprobe。

## 先确认画面

在 Skill 目录执行下列命令。输入只能有一路画面，支持 24 或 30 fps。将打印的 sha256 写入计划，防止拿旧字幕配新剪辑。

```powershell
python -B scripts/h3post.py check .\preview.mp4
python -B scripts/h3post.py render .\preview.mp4 .\plan.json --out .\post01
python -B scripts/h3post.py check .\post01\silent.mp4
```

下例按 24 fps 至少 96 帧的短片设计。改成实际画面摘要和镜长。未用的数组可省略。所有帧号从 0 开始，含开始帧，不含结束帧。native_size 代表已知的原生生成宽高，不能用后期放大尺寸替代，未知时省略。

```json
{
  "picture_sha256": "这里填上一步输出的摘要",
  "native_size": [896, 384],
  "cuts": [24, 60],
  "grades": [{"shot": "S002", "start": 24, "end": 60, "exposure": 0.1, "kelvin": 6400, "saturation": 0.97}],
  "font": "msyh.ttc",
  "font_size": 24,
  "burn": true,
  "captions": [
    {"start": 3, "end": 26, "text": "准备好了吗？"},
    {"start": 38, "end": 72, "text": "出发。"}
  ],
  "face_boxes": [{"start": 3, "end": 26, "xyxy": [240, 40, 500, 228]}],
  "tracks": [{"kind": "dialogue", "start": 3, "end": 26}, {"kind": "foley", "start": 38, "end": 54}],
  "events": [{"frame": 38, "name": "落脚", "event_id": "step", "track": 2}]
}
```

## 如何复查

- 未调色的 MP4 直接复制为 silent.mp4。按需生成无损调色版 graded.mkv、独立的静音交付编码、外挂 captions.srt / captions.ass 和烧录的 subtitled.mp4。调色镜段需顺序排列、不能重叠。曝光范围 ±3，色温 1000–40000 K，饱和度 0–3。按帧校验无损层未调色范围，若受影响就中止。最终有损编码不要求逐像素相等。
- 根据 cuts、调色边界与字幕区间抽取帧图。看 before、after、subtitles 中帧号相同的画面，对比肤色、亮度、风格及有意设置的闪白。报告中亮度均值包含缩略图黑边，只供定位。检查原尺寸画面时以成片为准。
- 字幕输入只接受已确认的纯文本。两行以内，用 JSON 换行符手动断句。越界、重叠、乱序或超出保守的 8% 留边会指出行号并阻止输出。请指定已安装的字体文件名。自动回退、缺字或阅读速度过快会告警。人脸矩形使用成片像素位置，按左、上、右、下排列。这里只对登记的区域估算遮挡，未做自动人脸检测。抽查首、中、尾和遮挡风险帧。
- post-report.json 记录实际尺寸、帧率、流数量、来源摘要及待复查项目。缺授权或文件时，missing.json 标出轨号，不封装音画版。post.json 是原计划快照，引用的音频路径仍以原计划所在目录为基准。保留该目录与合法授权凭证。报告不代表用户批准。

## 可选的已有音轨

只有在用户提供或已授权访问、确认可用的本地独立音频上使用。授权记录由制片人核实。kind 可填 dialogue、ambience、foley、music。每项须有工程内的相对路径 file、明确的 authorized 及非空 license。source、event 可用于记录来源和同步动作。可加 sha256 防同名替换。素材不足时先列入清单，不自动补齐。下例是未授权的占位项，不能仅通过修改布尔值取得授权。

```json
{"kind":"foley","file":"audio/footstep.wav","source":"素材登记号","event":"落脚","authorized":false,"license":"","start":38,"end":54,"offset_samples":0,"gain_db":-6,"fade_in":1,"fade_out":3}
```

音轨统一转 48 kHz 立体声，offset_samples 从重采样后的素材起点计算。淡入淡出按成片帧计。按登记区间裁切和混合，画面直接复制 silent.mp4 的视频流。封装失败时先检查候选和输入素材。禁止将未通过检查的 av_candidate.mp4 当成交付版。

```powershell
python -B scripts/h3post.py check .\post01\av_candidate.mp4 --av --reference .\post01\silent.mp4 --target -16
python -B scripts/h3post.py check .\post01\av_candidate.mp4 --av --reference .\post01\silent.mp4 --events .\observed.json
python -B scripts/h3post.py affected .\plan.json --from-frame 38 --delta 6 --fps 24
```

音画检查要求一路画面、一路双声道音频，时长和起点差异各不超过一帧，真峰值达到 0 dBTP 即阻止通过。参考响度默认 −16 LUFS，偏差超过 2 LU 提醒人工复核。观察记录 observed.json 应包含本次音画候选的 sha256 和 events 数组。每项填写画面的 frame 与人工实测的 measured_sample，后者相对于首帧、以 48 kHz 采样计。偏差超过一帧拒收，开头、中段、结尾三个区间均有观察值才记录 checked。该状态仅说明数值检查通过，听审仍按[有声版逐段听审](sound.md)核对画面事件、轨号和最终文件。静音传输测试不能证明有声事件同步，真实可听素材缺失时继续标记未验证。

affected 列出长度变化影响的字幕、音轨、同步点、调色和人脸框，不自动挪动素材。正数在指定帧之前插入，负数移除该帧之前的若干帧。前段不列出，后段给出新位置，跨界或移除的项目保留待核。指定帧率后同时列出秒数和样点差。恢复旧版时使用旧计划和对应摘要的母版，选择新输出目录。
