# 只传有变化的输入，按文件续取结果

普通上传、整包下载和已有的 `fetch --resume` 均保留。网络不稳时可按下面的方法操作。拍摄额度和首次派发规则见 [统一派发](production.md)。

```powershell
python -B scripts/studio.py run job.json --ledger quota.sqlite --out batch2 --reuse batch1 --detach
python -B scripts/studio.py status batch2
python -B scripts/studio.py fetch batch2 --parts --wait
```

- `--reuse` 可重复，指定本项目已有回执的批次文件夹。只复用与已收结果中首尾 PNG 的 SHA-256 完全相同的首图、尾图或参考图。不能只凭文件名或缩略图复用。本地仍留完整请求包。服务器从指定旧批次结果包核对项目和原图摘要后补回，原包必须仍在原处。计入派发后失败照常占用次数，先查回执，不能自动重发。实际复用列表与发送包字节数见 transport.json。
- `--parts` 读取同一批次的任务身份、清单，按摘要缓存文件，先核对已有前缀，续取剩余内容。只要文件一致就能复用已传输入，之后仍逐项验收。parts.json 记录核对结果。仅用于有项目身份的批次。单文件缓存与整包 download.part 互斥，已有整包片段请继续使用 `--resume`。前缀不符时保留现场，另建回执副本重取，不能把两次结果拼接。
- 使用同一个已验证回执再次取回不会扣费。缓存含原片，和项目资料一起保管，勿提交。此功能依赖现有 SSH 连接、旧批次目录和服务端 Python，不涉及跨项目公共缓存。
