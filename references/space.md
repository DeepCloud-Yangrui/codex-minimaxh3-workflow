# 用透视预演核对支撑与视线

运行 `python -B scripts/h3space.py 9 proof09`。示例 6 为双人接箱，7 为转向后靠近，9 为落箱撤指。输出目录不可预先存在。数学投影仅用 Python 标准库。视频与联系表沿用 Pillow、FFmpeg。没有 Blender 仍可运行，未主动安装三维软件。

## 设计与测量

使用 `project_scene(geometry, lens, transforms)`。世界坐标的正 X 朝右，正 Y 朝上，正 Z 朝前。镜头 position 与对象共用坐标系。yaw 水平旋转、pitch 向上为正，单位为度。焦距 focal 与主点 center 用像素表示。没有完整标定时仅做相对机位判断。相机前方有效，背后的点标为出画。

geometry.points 按名称给出三维点，bottom 是底面角点，table 是水平面高度。逐帧 transforms 允许 offset、turn、position、pitch、yaw、focal、release 与 masks。遮挡物的 rect 用屏幕矩形，depth 是相机前方的相对深度。按投影点逐个判断部分可见、全遮挡或出画。未见支撑保留 unseen_contact，不得自动签收。

只有指定 unit 为 mm、镜头标定齐全、几何来自设计或复核通过的测量时才报告毫米间距。实拍需 evidence 为 measured，上传 calibration_id、depth_source 与 depth_verified，数据不足时 gap_mm 留空。例题的水平桌面以 1 mm 为接触容差，真实测量应按实际误差设置。点采样和水平面只支持几何排查，不能代替材质、重心及真实受力检验。

用 `h3camera.compare_lenses` 固定人物轨迹并更换两份机位参数，观察前后景相对移动。用 `h3state.spatial_gaps` 输出仍需回看的区间。静态正交骨架与二维动态预演继续可用。