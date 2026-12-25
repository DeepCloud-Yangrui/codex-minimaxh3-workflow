# v2.0.0-alpha.3 候选、批准与撤回

旧 --film 仍然只做粗剪。新入口 h3review.py 读取 h3edit 渲染的目录，旧版、新版和审批目录必须分开。审片用的浏览器预览是近似定位，证据用帧号与无损片复核。

```
python h3review.py page E01 --other E02 --out compare01
python h3review.py status E02 --ledger review
python h3review.py record E02 --ledger review --targets all --kind technical --value pass --actor QC --evidence "解码及规格复核单 01"
python h3review.py record E02 --ledger review --targets shot/S024 --kind visual --value pass --actor director --evidence "握点复核单 02"
python h3review.py release E02 --ledger review --root media --out release01
python h3review.py restore E01 --ledger review --root media --out replay01
```

打开 compare01/index.html。批注导出 JSON 后手动存入该项目，批注不等于通过。技术检查发现有意黑场或停顿时，先看画面再填写 --reason。视觉记录由审片者对照实际画面填写。只有用户明确选定才录入 selection，actor 和 evidence 必须能追溯原决定。它是本地决定记录，不含联网身份认证。演练必须单用隔离的 ledger。

status 提示未满足的各项。--targets 可按其列出的 shot、cut、event 键选择。--value 可用 pass、reject 或 withdraw。登记新决定会新增文件并保留旧记录。撤销选择用 selection withdraw。改裁切、换帧、换底片要重渲染并重审受影响的镜头、两侧接缝和相关事件。可在 cuts.json 的 events 写入事件到镜号列表的映射。恢复原镜头用 restore 另建工程，校验原取帧与无损画面，原有选版不被覆盖。

release 只接受所有记录通过且源文件、取帧、无损与预览摘要未变化的版本。未登记的试片不能从此入口正式交付。旧版工程仍可单独使用。
