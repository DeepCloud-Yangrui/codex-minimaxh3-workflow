# 按文件验收交付

旧 h3review release 交付的是锁定剪辑的参考母版、预览片和取帧数据。需要调色、字幕或混音时，从已锁定剪辑的 preview.mp4 或 reference.mkv 用 h3post render 重建一个新的后期目录，每项输出及其计划、报告均留有摘要。要求烧字与声音时，混音复制烧字后的视频流。已批准的文件不能同名覆盖。旧后期文件须重新生成清单并核对。

在 scripts 目录中依次填入剪辑目录、审批账本、底片根、后期目录、所需项目。以一份烧字片及一份外挂字幕为例。

```
python -B h3delivery.py inspect edit decisions sources post subtitled srt
python -B h3delivery.py approve edit decisions sources post subtitled srt --actor 审片人 --evidence 实际复核记录编号
python -B h3delivery.py publish edit decisions sources post subtitled srt --out delivery-v01
```

另可选 silent、graded、ass 和 av。逐项核对纸面交付要求，所有必交项目一次列全。复核通过才能 approve。用 withdraw 同样登记人和依据撤回。每项文件独立批准，少一件则该批整体返回失败。发布前重新确认当前整片、问题单、来源、字幕、音画和文件摘要，临时目录复制完成后再次检查。只有新目录与 release.json 同时存在且文件摘要相符才算交付。发生变化重新渲染并只重审受影响文件。字幕改动不会替换其他版本。无音画复核或真实声音依据时 av 保持禁用。

每个项目使用独立账本，并让审片人与交付人在同一台机器上串行写入。副本、预演、测试图卡和模拟决定不得混入正式记录。
