# 动态预演

在技能根目录运行 `python -B scripts/h3animatic.py demo6 proof06`。还可试 demo7、demo9、demo11、demo12 或替换为 UTF-8 JSON 文件。输出目录必须是新目录。文件只在本地生成，需 Pillow 与 FFmpeg。旧的静态分镜入口保留。

## 如何接入镜头

1. 复制 `scripts/h3blocking.py` 的 exercise 返回值，替换 action 为 h3action.compile_actions 的结果。frames 是镜内长度，phases 使用左闭右开帧段，regions 必须对应图层名。goal 可用 support、turn、place、nod、still。静止镜填写 still_reason。
2. tracks 的每层提供 shape、z 与 keys，每个时间锚点为 [帧号, 横坐标, 纵坐标, 朝向角度]，左上角为原点，横向向右、纵向向下。图层按 z 绘制。父级 parent 传递位移和角度，attach 按时间段把手锁定在相对道具的 offset。握持关系以手与箱体的锚点约束表示，不插值切换状态。默认单帧位移超过 24 个设计像素提示跳变，可在轨迹上改 max_step。
3. camera 使用独立 keys，格式为 [帧号, 构图中心横坐标, 构图中心纵坐标, 缩放]。masks 使用 start、end、rect、z 描述前景遮挡。cut 是保留的镜内帧段。调用 `h3plan.dynamic_preview(spec, out)` 或命令行渲染。画面内经过推近的位移不会当作演员转身。
4. 先看 plain/preview.mp4，再看 marked/preview.mp4、contact-strip.png、occlusions.csv 及 preview-map.json。检查最先丢失的阶段和帧、手指是否可见、共握与支撑是否成立。按实际原帧再验拍摄结果。ready 只代表预演规则通过，不能签收表演。

预演输出的两套 PNG 均携带只供审片标记，重命名仍会拦截。移除元数据、重新描画或另存截图后不能仅凭图片判断来源，需在独立资产清单中核对原始来源与审批。旧静态预演继续使用已有重复图检查。动态冻结额外检查未移动的世界坐标。