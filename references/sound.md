# 有声版逐段听审

静音母版独立验收。有声候选只采用已经获准的本地独立音轨。当前未用真实对白验证听感或口型，缺少授权素材时停在静音交付。不要为填表生成声音，也不要把计划时码填成实测值。此工具不生成音频。

## 准备计划和素材

沿用 [后期制作](post.md) 的 post.json 格式。各轨补齐以下字段，混音时保留音轨文件与原授权凭证。制片人核实用途，不允许以填写 authorized 代替授权。

- 每轨的 file 使用相对路径，source 是来源记录号，license 是授权凭据，rights_scope 是获准用途。authorized 只能在核实后设为 true。建议用 sha256 锁定音频版本。报告里每一项 audio_inputs 都有实际摘要。
- start、end 是最终画面的零起始帧区间，含头不含尾。offset_samples 是原素材重采样到 48 kHz 后的入点。gain_db 是调整量。foley 和 dialogue 的每条轨道至少要有一次实测，长对白按台词分轨。
- 每条 dialogue 记录 speaker、text、mouth_visible。画面有字幕时用 caption 关联从 1 开始的字幕行，核对文字和时间覆盖。一个字幕行对应一条对白，若一句拆成多行请逐段登记。只含对白或动作音的版本也要核实其他两段的实际同步，不能虚构听到的事件。
- 计划 events 每项包含 frame、name、track、event_id。计划帧只用于搜索。轨号从 1 开始。event_id 对应 h3events 的底片动作记录。同一事件可供多轨使用，但同轨不能重复登记同一编号。有声交付只用核实后唯一可见的单帧。尚未核实、已剪掉、被裁去、重复取帧或仅能给出区间的事件，继续保留待核。旧计划缺编号或轨号时可以导出待核表，补齐后再混音听审。目标参考响度由 reference_lufs 指定，默认 −16 LUFS。

计划中的例子如下。若故意让声音晚 240 个样点，先注明创作理由并在混音中实际处理。检查器按核实画面帧 × 每帧样点数 ＋ creative_offset_samples 比对最终波形；该字段只改变比对目标，不移动声音，不得用来抵消听审中发现的偏差。

```json
{"frame": 380, "name": "托杯", "track": 2, "event_id": "support",
 "creative_offset_samples": 240, "offset_reason": "让拟音落在接稳后"}
```

## 先看画面再听最终文件

在 scripts 目录执行。示例中的 post01 是 h3post.py render 生成的后期目录。听审页放在它的新子目录中。缺必需音轨、静音或授权不齐时不得签收有声版。

```
python -B h3events.py map edit/cuts.json records.json --root sources --out mapped
python -B h3sound.py post01 --edit edit --events mapped/events.json --sheet search.json
python -B h3sound.py post01 --edit edit --events mapped/events.json --out post01/listen01
python -B h3post.py affected plan.json --from-frame 90 --delta 6 --fps 24
```

静音时可以执行前两条查看搜索表。picture 列出底片区间、状态和剪入的可见位置，events 列出后期计划的搜索点。缺编号不会就近猜测。例中即便计划写 F380，画面只在 F348 看见已经托住，仍不足以推断初次接触。第三条需要完整有声候选。第四条在 24 fps 下提示受影响后段移动 0.25 秒，即 12,000 样点，跨界项目需手工复查。换剪辑后重新 map，检查被剪掉或重复的事件。

1. 打开 listen01/index.html，听实际 av_candidate.mp4，核对两声道波形、分轨、角色、字幕、测量点和响度。烧字幕时底图应是 subtitled.mp4，否则使用 silent.mp4。波形仅用于粗定位，waveform.json 的 first_sample 含流起点相对画面的偏移。
2. 复制 review-draft.json 为本地听审记录。用音频编辑器查看同一最终文件的 48 kHz 解码波形，每个 events 条目填写实测 measured_sample 和 observation。样点从第一帧画面起始算起，若编辑器从音频零点计，需加 first_sample。首、中、尾各三分之一至少一处实测。缺测量点请补齐画面记录和后期计划，再重新导出。不要把 search_frame 抄到 frame，或在听审表里替换底片记录。
3. 24 fps 允许提前或滞后 2000 个样点，30 fps 允许 1600 个样点。多一个样点即退回。改镜长后按 affected 报告重新核对跨区间的输入、事件、字幕和音效，重新渲染并实测。本工具不推断口型，也不能凭时码证明听感。
4. 填写 actor、evidence、authorization_review、mix_review。逐个 track_reviews 记录 listening。环境层用 transition 说明衔接，拟音用 weight 说明力度与轻重。对白填写 speaker_and_clarity，核实说话人、清晰度和抢话。嘴部可见时填写 lip_sync。若有字幕，caption_review 记录入点、出点、文字、遮挡。响度偏离目标超过 2 LU 时须填写 loudness_review。真峰值达到 0 dBTP 一律退回。只有来源明确且实际获准的作品可将 source_kind 设为 production。测试脉冲、模拟审批和静音封装不能当实片。实际终审通过后才将 listened_to_final_file 设为 true、decision 设为 pass。
5. 若要对某个画面触点提意见，可从 notes-draft.json 选用对应条目，填 severity 与 note，放进已登记审片会话的回执。草稿不自动提交，换剪辑后按底片重新定位。

## 核对和交付

```
python -B h3sound.py post01 --edit edit --verify heard01.json
python -B h3delivery.py inspect edit decisions sources post01 av --audio heard01.json
python -B h3delivery.py approve edit decisions sources post01 av --audio heard01.json --actor 审片人 --evidence 真实确认记录号
python -B h3delivery.py publish edit decisions sources post01 av --audio heard01.json --out final01
```

听审记录绑定批准文件、剪辑取帧表、底图、事件记录、后期计划和音轨版本。渲染时保存经过剪取和移位的分轨非零区间，粒度为 5 毫秒。终检复查实测点附近的分轨和最终解码波形，局部全零时退回。附近有信号无法证明听见的正是该动作，仍需逐一听审。旧有声目录若无此分轨记录，需用原授权素材重新渲染到新目录。更换文件、改计划或修改听审记录后，旧交付批准不再适用。保留本地原始记录及其证据。工具会复核摘要、技术参数、实际测量的覆盖范围和书面审核条件。真实授权、试听结论和签收人身份由制片人与审片人核实。
