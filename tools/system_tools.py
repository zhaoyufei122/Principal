#!/usr/bin/env python3
"""System monitoring tools: GPU, CPU, RAM, Disk."""

import os
import shutil
import subprocess


def get_gpu_status():
    """Returns GPU model, memory used, util %, temperature, power draw."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw",
             "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL
        ).decode().strip()
        parts = [p.strip() for p in out.split(",")]
        return {
            "name": parts[0],
            "mem_used_mib": float(parts[1]),
            "mem_total_mib": float(parts[2]),
            "gpu_util_pct": float(parts[3]),
            "temp_c": float(parts[4]),
            "power_w": float(parts[5])
        }
    except Exception as e:
        return {"error": str(e)}


def _disks():
    """Root plus /home when /home is its own filesystem (here it is on a second SSD)."""
    disks = [("系统 /", "/")]
    if os.path.ismount("/home") and os.stat("/home").st_dev != os.stat("/").st_dev:
        disks.append(("数据 /home", "/home"))
    return disks


DISKS = _disks()


def get_system_summary():
    """Returns formatted markdown text of system health."""
    gpu = get_gpu_status()

    lines = ["🖥️ *【系统状态总览】*"]
    if "error" not in gpu:
        lines.append(f"• *显卡*: `{gpu['name']}`")
        lines.append(f"• *显存*: `{gpu['mem_used_mib']:.0f} / {gpu['mem_total_mib']:.0f} MiB` ({gpu['gpu_util_pct']:.0f}% 负载)")
        lines.append(f"• *温度*: `{gpu['temp_c']:.0f}°C` | *功耗*: `{gpu['power_w']:.1f} W`")
    else:
        lines.append(f"• *显卡*: 未读取到 ({gpu['error']})")

    for label, path in DISKS:
        total, used, free = shutil.disk_usage(path)
        lines.append(f"• *磁盘剩余 {label}*: `{free // 2**30} GB / {total // 2**30} GB`")
    return "\n".join(lines)


if __name__ == "__main__":
    print(get_system_summary())
