# 项目清单与兼容性

v1.0.0 保存在仓库内的原版支持五种单镜模式，默认 24 fps，39 到 345 帧，帧数满足 17k+5。配置仍读取用户主目录下的 server.json，连接资料不进项目库。

## v2.0.0-alpha.1

旧镜头各自有提示词，却很难从某一剪辑帧反查底片。现在一个项目可把已有取帧表还原为相邻镜头、底片摘要和选中源帧。每版另建输出目录。

在 scripts 目录运行，map.json 示例为 `{"O":[{"shot":"24","localFrame":5}]}`，names.json 为 `{"O":{"24":"takes/old.mp4"}}`。多组需有相同交付镜头顺序。帧号从 0 起，结束位置不包含在内。每条素材路径相对 --root，媒体按来源只读引用。帧数越界还需在精剪阶段对照解码帧检查。

```
python h3project.py import map.json names.json --id Demo --fps 30 --width 896 --height 384 --root media --out edit01 --dry-run
python h3project.py import map.json names.json --id Demo --fps 30 --width 896 --height 384 --root media --out edit01
python h3project.py check --root media --out edit01
```

导入会在 project.json 登记场次和镜号，source/index.jsonl 记录用途和摘要，sequences 下逐镜记录候选和取帧。相同输入再次导入只读比对。要更换输入请另用新目录。可用 freeze 仅冻结所选输入。同一张图允许多处引用。

studio.py 把本地评语和引导来源留在 local-inputs.json，推理包仅保留指定字段。生成用的图像与任务保存在 request.zip。worker.py 按实际结果记录 tasks.json，任务耗时含加载过程，不等于占卡时间。断线后运行原 fetch，不重发。批内失败保留成功结果。旧回执仍可读。

finish.py 先检查工具位置，可用环境变量 H3_TOOLS、H3_HYPERFRAMES、H3_GSAP 覆盖原路径。离线验证可运行 python -B -c "import finish;finish.check_tools()"。回退时切换旧代码并读取旧单镜 JSON，勿将项目清单当作推理任务。
