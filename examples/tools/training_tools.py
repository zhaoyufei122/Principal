#!/usr/bin/env python3
"""Training monitoring tools for UMI & ACT."""

import os
from pathlib import Path
import re
import subprocess


def get_training_status(umi_dir=os.environ.get("UMI_DIR", str(Path.home() / "Desktop/Agilex_UMI"))):
    """Reads latest training status from outputs/act_insert_v2/train.log."""
    log_path = Path(umi_dir) / "outputs/act_insert_v2/train.log"
    if not log_path.exists():
        return "⚠️ 未找到训练日志文件 outputs/act_insert_v2/train.log"

    # Check if process is currently running
    is_running = False
    try:
        out = subprocess.check_output(["pgrep", "-af", "train_act_umi"], stderr=subprocess.DEVNULL).decode()
        if "train_act_umi" in out:
            is_running = True
    except subprocess.CalledProcessError:
        is_running = False

    # Read last 30 lines
    try:
        with open(log_path, "r") as f:
            lines = f.readlines()[-30:]
        text = "".join(lines)
    except Exception as e:
        return f"读取日志出错: {e}"

    # Check if finished
    done_match = re.search(r"done in ([\d\.]+) min", text)
    last_step_match = re.findall(r"step\s+(\d+)/(\d+)\s+loss\s+([\d\.]+)\s+([\d\.]+)\s+steps/s", text)

    status_lines = ["📈 *【UMI-ACT 训练状态】*"]
    if is_running:
        status_lines.append("• *进程状态*: 🟢 正在运行中")
    elif done_match:
        status_lines.append(f"• *进程状态*: ✅ 训练已圆满完成 (耗时 {done_match.group(1)} 分钟)")
    else:
        status_lines.append("• *进程状态*: ⏸️ 进程已停止 (未检测到运行)")

    if last_step_match:
        step, total, loss, speed = last_step_match[-1]
        pct = (int(step) / int(total)) * 100
        status_lines.append(f"• *最新进度*: `{step} / {total} 步` ({pct:.1f}%)")
        status_lines.append(f"• *当前 Loss*: `{loss}`")
        status_lines.append(f"• *训练速度*: `{speed} steps/s`")

    return "\n".join(status_lines)


if __name__ == "__main__":
    print(get_training_status())
