# 示例：秘书和岗位可以用的本机工具

这里是作者自己实验室用的几个小脚本，供参考，默认不启用。要用的话，在 `secretary/local.md` 里告诉秘书怎么调用（见 `secretary/local.example.md`）。

| 脚本 | 做什么 | 依赖与设置 |
|---|---|---|
| `tools/camera_tools.py` | 用 RealSense 或普通摄像头拍一张照片，存到 `data/snapshots/` | `opencv-python`，可选 `pyrealsense2` |
| `tools/training_tools.py` | 读 UMI-ACT 训练日志，报告进度 | 环境变量 `UMI_DIR`（默认 `~/Desktop/Agilex_UMI`） |
| `tools/piper_tools.py` | 检查 CAN 口、把 Piper 机械臂移到观察位 | `PIPER_DIR`、`PIPER_PYTHON`；控制真实硬件，务必先确认安全 |

通用的 GPU、内存、磁盘查看在仓库根目录的 `tools/system_tools.py`，秘书默认就会用。
