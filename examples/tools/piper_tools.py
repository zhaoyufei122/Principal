#!/usr/bin/env python3
"""Piper arm control tools."""

import os
import subprocess
import sys
from pathlib import Path

# where the Piper SDK checkout is, and the Python that has its dependencies
PIPER_DIR = os.environ.get("PIPER_DIR", str(Path.home() / "Desktop/Agilex_Piper"))
PIPER_PYTHON = os.environ.get("PIPER_PYTHON", sys.executable)


def check_can0():
    """Checks if can0 interface is UP."""
    try:
        out = subprocess.check_output(["ip", "link", "show", "can0"], stderr=subprocess.DEVNULL).decode()
        return "UP" in out
    except Exception:
        return False


def move_arm_to_obs(piper_dir=PIPER_DIR):
    """Moves Piper arm to table observation pose [-90, 60, -45, 0, 30, 0]."""
    if not check_can0():
        return False, "❌ can0 接口未启动，请先执行 sudo ip link set can0 up type can bitrate 1000000"

    script = Path(piper_dir) / "sdk_tests/joint_position_ctrl.py"
    if not script.exists():
        return False, f"❌ 找不到机械臂控制脚本: {script}"

    cmd = [
        PIPER_PYTHON,
        str(script),
        "--target", "-90", "60", "-45", "0", "30", "0",
        "--yes",
        "--no-trace"
    ]
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
        if p.returncode == 0:
            return True, "🦾 机械臂已平滑移动至桌面观察位 ([-90, 60, -45, 0, 30, 0] deg) 并保持使能锁定！"
        else:
            return False, f"❌ 机械臂移动失败: {p.stderr or p.stdout}"
    except subprocess.TimeoutExpired:
        return False, "⚠️ 机械臂动作超时 (20s)"
    except Exception as e:
        return False, f"❌ 执行异常: {e}"


def get_arm_status():
    """Gets can0 status."""
    can_up = check_can0()
    return f"🦾 *【Piper 机械臂接口】*\n• can0 状态: {'🟢 正常 (UP)' if can_up else '🔴 未启动'}"


if __name__ == "__main__":
    print(get_arm_status())
