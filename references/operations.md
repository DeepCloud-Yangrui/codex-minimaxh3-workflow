# 运行手册

## 环境

Windows 使用 Python 3.10 以上、Pillow、FFmpeg、FFprobe、OpenSSH 和预装的 HyperFrames。客户端读取 `~/.config/codex-minimaxh3/server.json` 的 host（账号@服务器）、port（整数）、home（/home/账号）。使用现有 SSH 密钥、严格主机校验和 BatchMode。不得在任务文件中填写口令或密钥。客户端仅发送脚本、任务 JSON 和显式引用的输入图。将任务文件视为会被上传的内容。

服务器默认工作区为 `~/ai-video/projects/qwen_h3_studio/run_<随机编号>`。每一镜有独立输入、输出、用户目录、临时目录及数据库。Linux python3 负责分配，模型进程使用 ~/my_software/miniconda3/envs 下的专用环境。Qwen-image2.1 加载 ~/Qwen-image2.1，z-image 加载 ~/Z-image/models/Z-Image-Turbo。comfy-h3 使用 ~/ai-video/ComfyUI。只绑定回环地址，关闭第三方节点、API 节点和预览。每镜完成即结束私有 ComfyUI。默认不联网拉取权重。

每个镜头用一张卡。在服务器实时检查 RTX 4090 空闲显存至少 22500 MiB 且利用率至多 5%，在本 Skill 的任务间使用文件锁。该锁不约束其他用户的程序。默认并发上限 4，内存充裕时可显式传 --parallel 8。用 --gpus 4 5 限定可用集合。并行前按每个活跃任务预留充足主机内存，必要时降并发。不会清理别人的进程。单个请求的 SSH 连接中断不重复提交，先用 receipt.json 确认目录与日志。

## 任务文件

UTF-8 JSON，每镜一份。示例见 [shot.json](../assets/shot.json)。文件名参数均相对于任务 JSON 解析，使用普通本地 PNG、JPEG 或 WebP。只提交用户授权的项目图片。prefix 用英文字母开头，之后可跟数字、下划线或短横线，最长 48 字符，同批唯一。

| mode | 需要填写的图像字段 |
| --- | --- |
| first_frame | image_prompt，可选 reference_image |
| first_last_frame | image_prompt，last_image_prompt，可选 reference_image |
| existing_first_frame | first_frame_image |
| existing_first_last_frame | first_frame_image，last_frame_image |
| existing_first_generate_last_frame | first_frame_image，last_image_prompt |

没有使用的提示词和路径字段应删去。所有模式均填写 video_prompt，说明动作先后、运动方向、镜位、保持不变的物体和结尾。脚本封装为 H3 单镜描述，只输出视频流。种子用 image_seed、last_image_seed、video_seed 分别记录。对照试验固定种子、画幅、采样和提示词，只改变目标变量。

- backend 默认 qwen21，BF16，image_steps 默认 40。参考图优先用千问 2.1 原生编辑。尾帧改图描述只写需要改变和应保留的元素。z_turbo 仅用于用户指定的构图草案，默认 9 步，无参考图编辑，两个提示词独立文生图。
- 默认 896 × 384，Qwen 边长取 32 的倍数，已有帧模式为 16 的倍数。原有画幅不要拉伸。24 fps，frames 默认 73，取 17k+5，范围 39 到 345。duration 与 frames 二选一，duration 单位秒，自动就近量化。报告实际帧数。长镜头优先拆分续拍，未实测的高分辨率长镜先跑短样。
- video_steps 默认 20，原生 FL2VA pruned INT8、32B 文本编码器、FP16 视频 VAE、simple 和 res_multistep。8 步是可选的实验配置，仅在服务器有对应 Turbo LoRA 时使用。缺文件时直接报错，不自动下载或替换。
- guides 是按 frame_idx 严格递增的数组，最多 16 个，编号从 0 起，排除首尾。每项含 image 与 frame_idx，附 source 和 source_frame 标注来源。

## 输出与故障恢复

`validate` 离线检查字段和引用文件。`run` 要求新的输出目录。默认生成镜头，--stage frames 仅处理图片，--film 自动质检后按输入顺序直切、渲染。--film 要求同画幅静音片，工程入口为 edit/index.html，成片为 edit/film.mp4。剪辑前使用 HyperFrames 的 memory 和 doctor 检查本地偏好及环境。模板采用单 worker、24 fps、高质量和 strict。

`fetch 输出目录 --wait` 等待已提交任务，校验每个文件 SHA-256 后落地。无 --wait 时单次查看并在完成时取回。远端日志在 run.log 及镜头子目录 stills.log、comfy.log。批内单镜报错时会保留成功镜头，先看 errors.json，再核验远端目录。只为失败项新建输出目录。SSH 在上传阶段中断且没有 run.log 时，确认未启动后再开新批次。自动等候到时可继续 fetch。远端任务保留用于追溯，不自动删除。结果清单含 job.json、输入 PNG、images.json（如有生图）、graph.json 和 take.mp4（如有视频）、manifest.json。

仅编辑已生成的镜头时用 `python -B $fin edit A.mp4 B.mp4 --out 剪辑02 --render`。使用新目录，保留源文件。省略 --render 可先打开工程，再用 `python -B $fin render 剪辑02`。如果手改了时间线总帧数，同步维护 cuts.json，避免误判。离线自测为 `python -B "$s\scripts\test_studio.py"`。
