#!/usr/bin/env python3
"""Camera capture tools: take snapshot and return jpg file path."""

import glob
import os
from pathlib import Path
import subprocess
import time

import cv2


def capture_snapshot(save_path=str(Path(__file__).resolve().parents[2] / "data/snapshots/snapshot.jpg")):
    """Captures a frame from RealSense D405 or Fisheye camera and saves to save_path."""
    Path(save_path).parent.mkdir(parents=True, exist_ok=True)

    # 1. Try RealSense D405
    try:
        import pyrealsense2 as rs
        pipeline = rs.pipeline()
        config = rs.config()
        config.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)
        pipeline.start(config)
        # Warmup a few frames
        for _ in range(5):
            frames = pipeline.wait_for_frames(timeout_ms=1000)
        color = frames.get_color_frame()
        if color:
            import numpy as np
            img = np.asanyarray(color.get_data())
            cv2.imwrite(save_path, img)
            pipeline.stop()
            return save_path
        pipeline.stop()
    except Exception:
        pass

    # 2. Fallback to OpenCV V4L2 (Fisheye or USB cam)
    candidate_devices = ["/dev/video10", "/dev/video4", "/dev/video0"]
    for dev in candidate_devices:
        if os.path.exists(dev):
            cap = cv2.VideoCapture(dev, cv2.CAP_V4L2)
            if cap.isOpened():
                for _ in range(3):
                    ret, frame = cap.read()
                cap.release()
                if ret and frame is not None:
                    cv2.imwrite(save_path, frame)
                    return save_path

    return None


if __name__ == "__main__":
    res = capture_snapshot()
    print("Snapshot saved to:", res)
