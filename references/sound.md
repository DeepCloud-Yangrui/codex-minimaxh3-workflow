# 有声版逐段听审

静音母版独立验收。有声候选只采用已经获准的本地独立音轨。当前未用真实对白验证听感或口型，缺少授权素材时停在静音交付。不要为填表生成声音，也不要把计划时码填成实测值。此工具不生成音频。

## 准备计划和素材

沿用 [后期制作](post.md) 的 post.json 格式。各轨补齐以下字段，混音时保留音轨文件与原授权凭证。制片人核实用途，不允许以填写 authorized 代替授权。

- 每轨的 file 使用相对路径，source 是来源记录号，license 是授权凭据，rights_scope 是获准用途。authorized 只能在核实后设为 true。建议用 sha256 锁定音频版本。报告里每一项 audio_inputs 都有实际摘要。
- start、end 是最终画面的零起始帧区间，含头不含尾。offset_samples 是原素材重采样到 48 kHz 后的入点。gain_db 是调整量。foley 和 dialogue 的每条轨道至少要有一次实测，长对白按台词分轨。
- 每条 dialogue 记录 speaker、text、mouth_visible。画面有字幕时用 caption 关联从 1 开始的字幕行，核对文字和时间覆盖。一个字幕行对应一条对白，若一句拆成多行请逐段登记。只含对白或动作音的版本也要核实其他两段的实际同步，不能虚构听到的事件。
- 计划 events 每项包含 frame、name、track。轨号从 1 开始。登记画面能辨认的实际事件，例如手指碰杯、可见的发音或杯子落桌。实测事件必须同时匹配计划的帧号、事件名和轨号。旧计划省略轨号时，只能在该帧恰好一轨有效时沿用。目标参考响度由 reference_lufs 指定，默认 −16 LUFS。

## 先看画面再听最终文件

在 scripts 目录执行。示例中的 post01 是 h3post.py render 生成的后期目录。听审页放在它的新子目录中。缺必需音轨、静音或授权不齐时不得签收有声版。

```
python -B h3sound.py post01 --out post01/listen01
python -B h3post.py affected plan.json --from-frame 90 --delta 6
```

1. 打开 listen01/index.html，听实际 av_candidate.mp4，核对两声道波形、分轨、角色、字幕、测量点和响度。烧字幕时底图应是 subtitled.mp4，否则使用 silent.mp4。波形仅用于粗定位，waveform.json 的 first_sample 含流起点相对画面的偏移。
2. 复制 review-draft.json 为本地听审记录。用音频编辑器查看同一最终文件的 48 kHz 解码波形，每个 events 条目填写实测 measured_sample 和 observation。样点从第一帧画面起始算起，若编辑器从音频零点计，需加 first_sample。首、中、尾各三分之一至少一处实测。缺测量点就在 events 加入 frame、name、track 以及实际结果。
3. 24 fps 允许提前或滞后 2000 个样点，30 fps 允许 1600 个样点。多一个样点即退回。改镜长后按 affected 报告重新核对跨区间的输入、事件、字幕和音效，重新渲染并实测。本工具不推断口型，也不能凭时码证明听感。
4. 填写 actor、evidence、authorization_review、mix_review。逐个 track_reviews 记录 listening。对白填写 speaker_and_clarity，核实说话人、清晰度和抢话。嘴部可见时填写 lip_sync。若有字幕，caption_review 记录入点、出点、文字、遮挡。响度偏离目标超过 2 LU 时须填写 loudness_review。真峰值达到 0 dBTP 一律退回。实际终审通过后才将 listened_to_final_file 设为 true、decision 设为 pass。

## 核对和交付

```
python -B h3sound.py post01 --verify heard01.json
python -B h3delivery.py inspect edit decisions sources post01 av --audio heard01.json
python -B h3delivery.py approve edit decisions sources post01 av --audio heard01.json --actor 审片人 --evidence 真实确认记录号
python -B h3delivery.py publish edit decisions sources post01 av --audio heard01.json --out final01
```

听审记录绑定批准文件、底图、后期计划和音轨版本。更换文件、改计划或修改听审记录后，旧交付批准不再适用。保留本地原始记录及其证据。工具会复核摘要、技术参数、实际测量的覆盖范围和书面审核条件。真实授权、试听结论和签收人身份由制片人与审片人核实。
