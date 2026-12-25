# 逐帧剪辑与局部替换

沿用 `studio.py run --film` 可快速预览。精剪从现有项目的手选帧导出新候选，独立使用 `scripts/h3edit.py`。不修改原始素材、旧取帧表或任何选版记录。使用 Python、Pillow、FFmpeg、FFprobe 及现有 HyperFrames 配套的 GSAP。命令在本技能目录中执行。

## 从项目生成取帧表

`project` 是 h3project 导出的目录，`media` 是对应底片根目录。下例选 A 组，并用可选的 `picks.json` 为个别镜头指定其他组，如 `{"S024":"B"}`。不混剪时省略 `--picks`。把 B 组也导出供换镜。

```powershell
python -B scripts/h3edit.py build project --root media --id E001 --take A --picks picks.json --out first.json
python -B scripts/h3edit.py build project --root media --id E002 --take B --out patch.json
python -B scripts/h3edit.py validate first.json --root media
python -B scripts/h3edit.py render first.json --root media --out E001
```

构建时核对项目及索引。单独 validate 不带根目录只校验结构，指定根目录会解析实际文件路径、校验摘要、尺寸、帧率、源帧范围和取景范围。单个项目可复用同一底片，逐行切换片源。输出路径必须是新路径。

## 如何读写 cuts.json

清单头为 `schema_version=1`、`project_id`、`edit_id`、`fps`、`width`、`height`、`start` 和有序的 `frames` 数组。每行写以下值。

| 项目 | 约定 |
| --- | --- |
| frame、shot、take | 全片帧号、镜头号及候选编号。frame 必须从 start 连续递增，不允许重复或跳号 |
| source、source_sha256 | 底片相对路径和完整文件 SHA-256。必须位于素材根目录内 |
| source_fps、source_frame | 底片整数帧率及实际解码序号，从零开始。可重复、跳取、逆序 |
| crop、scale | 原图像素坐标 [左,上,宽,高]，再用 Lanczos 缩放到 [成片宽,成片高]。完整缩放可能改变比例，需要时先改裁切 |
| layers、order | 使用完整画幅的 RGBA 图，按数组顺序叠加。每层只写 source、source_sha256。无修复时用空数组。处理顺序固定为 [“crop”,“scale”,“layers”] |

成片支持 24 或 30 fps，宽高为正偶数，帧号和时间窗都左闭右开。保留底片索引，禁止用帧率乘除自动改写手选帧。允许非零 start，例如从全片第 708 帧开始的片段。重复和倒序会暂存仍需使用的帧，长段倒放应分段，避免内存不足。修订取景或层时另存新表，换新剪辑号。

## 换镜、对照与恢复

```powershell
python -B scripts/h3edit.py replace E001/cuts.json patch.json --id E003 --range 108 179 --root media --out E003
python -B scripts/h3edit.py compare E001/cuts.json E003/cuts.json --allow 108 179 --out changes.json
python -B scripts/h3edit.py restore E001/cuts.json --id E004 --root media --out E004
python -B scripts/h3edit.py compare E001/cuts.json E004/cuts.json --out restored.json
```

固定长度替换只读补片指定范围。补片须与原时间线等长同起点，或恰好覆盖指定区间。replace 与 restore 使用已经渲染的 cuts.json 作基准，自动写 comparison.json。比较校验取帧表、无损片及帧摘要的文件摘要，并逐帧比对来源、取景、图层、像素摘要。保护区有变化时返回失败并列出帧号。compare 的 `--mapping-only` 只比映射，checked_pixels 为 false，不代表画面已验收。

改变长度时提供 start 等于区间起点的独立补片并用 `replace --retime`，生成另一个版本。change 段列出变化量、后续切点及字幕偏移建议，跨越替换区的字幕单独复核。此操作不自动移动字幕，也不作等长保护区判断。

## 输出及验收边界

* cuts.json 是重建依据，map.csv 便于查看。reference.mkv 使用 FFV1 无损编码，frames.json 是按显示顺序排列的 RGB24 像素 SHA-256 数组，下标等于全片帧号减 start。渲染后重新解码核对全部像素。跨机器复核应使用同版本 FFmpeg 与 Pillow。
* preview.mp4 为有损、静音、全帧内编码预览。每个连续镜头导出独立片段，index.html 和 assets 组成可编辑的 HyperFrames 工程。Studio 中的修改不会反写原取帧表。需重放的修改要先记入新表。
* report.json 记录帧数、帧率、时长、摘要及核查状态。generated_unverified 表示工程已生成，仍需另跑 HyperFrames lint、check 与同帧率渲染核对切点。生成失败时保留无损参照，标记 needs_repair，命令退出码为 2。项目偏帧时以参考片定位，修好后重新核对。
* 审片默认 pending。技术对照不能批准作品。渲染失败或保护区异常的目录仅供排错，保留旧剪辑。正式交付需另走审片和选版流程。

运行 `python -B scripts/test_h3edit.py -v` 检查取帧、换镜、撤回、裁切、修复、项目导入和分辨率。测试使用临时合成片，不访问服务器。
