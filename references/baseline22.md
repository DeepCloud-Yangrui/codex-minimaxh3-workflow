# V2.2 制作前的对照清单

先在隔离目录复装 v2.1.0。核对旧版 98 项、单镜 JSON 和本地工具，再复制项目清单。底片可以只读引用。真实作品的清单、原图和回放证据留在项目内。

```powershell
python -B scripts/h3baseline.py D:/work/film inputs.json cuts.json
python -B -m unittest discover -s scripts -p test_h3baseline.py
```

inputs.json 的 sources 数组每项有 project_id、sequence_id、shot_id、take_id、attempt_id、batch_id、purpose、kind、file、sha256。每条尝试在这个清单中只登记一个输出。kind 为 image 或 video，后者还要有整数 fps 和 frames。file 是相对于素材根目录的文件名。此入口供单场次逐镜对照，使用带 sequence_id 的逐帧表。多输出的任务请先单独整理主输出，不虚构新尝试。observations 可附带人工观察，不参与模型判定。

脚本只读文件、核对选用来源与时长，按源文件和源帧去重主画面。generated 是所有成功视频的帧数合计，primary 只算首轮主方案，edit 是剪辑长度，cuts 是换镜次数。不同帧率请另用 h3stats 换算，不能拿帧数相除。清单不为内容好坏或正式批准背书。

旧例包含四类风险。分镜和起幅互相矛盾、动机不明显、道具换握缺过程、下落空间不足。另保留成功交接、主动停顿和稳定尾镜用于检查误报。验收时对比同一清单重复输入、同名换文件、删除源引用和越界帧。缺件应明确报出文件，不能自动找同名候选补位。
