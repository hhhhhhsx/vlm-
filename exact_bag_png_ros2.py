import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import cv2
import numpy as np


RUN_BAG_DIR = r""
RUN_SAVE_DIR = r"./out_ros2"
RUN_LIDAR_TOPIC = "/sensor/lidar_ml/multi_scan"
RUN_CAMERA_TOPICS: Dict[str, str] = {
    "/sensor/camera_front_wide/video": "camera_forward_wide",
    "/sensor/camera_front_far/video": "camera_forward_far",
}
RUN_FPS = 10
RUN_MATCH_STRATEGY = "index"
RUN_PNG_COMPRESSION = 3
RUN_FFMPEG = None


def _resolve_ffmpeg_path(ffmpeg_path: Optional[str]) -> Optional[str]:
    if ffmpeg_path and os.path.isfile(ffmpeg_path):
        return ffmpeg_path
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    return None


def _format_sec_nsec(sec, nsec) -> str:
    sec_i = int(sec)
    nsec_i = max(0, int(nsec))
    sec_i += nsec_i // 1_000_000_000
    nsec_i %= 1_000_000_000
    micro = (nsec_i + 500) // 1000
    sec_i += micro // 1_000_000
    micro %= 1_000_000
    return f"{sec_i:010d}.{micro:06d}"


def _stamp_to_sec_nsec(stamp) -> Tuple[Optional[int], Optional[int]]:
    if stamp is None:
        return None, None
    sec = getattr(stamp, "sec", None)
    if sec is None:
        sec = getattr(stamp, "secs", None)
    nsec = getattr(stamp, "nanosec", None)
    if nsec is None:
        nsec = getattr(stamp, "nanosecs", None)
    if nsec is None:
        nsec = getattr(stamp, "nsec", None)
    if nsec is None:
        nsec = getattr(stamp, "nsecs", None)
    return sec, nsec


def _msg_header_stamp_ns(msg) -> Optional[int]:
    header = getattr(msg, "header", None)
    stamp = getattr(header, "stamp", None) if header is not None else None
    sec, nsec = _stamp_to_sec_nsec(stamp)
    if sec is None or nsec is None:
        return None
    return int(sec) * 1_000_000_000 + int(nsec)


def _bag_time_ns_to_float(t_ns: int) -> float:
    return float(t_ns) / 1e9


def _stamp_ns_to_str_and_float(stamp_ns: int) -> Tuple[str, float]:
    sec = stamp_ns // 1_000_000_000
    nsec = stamp_ns % 1_000_000_000
    return _format_sec_nsec(sec, nsec), float(sec) + float(nsec) / 1e9


def _match_lidar_timestamps(
    camera_times: List[float],
    lidar_timestamps: List[str],
    lidar_times: List[float],
    strategy: str,
) -> Optional[List[str]]:
    if not camera_times or not lidar_timestamps or not lidar_times:
        return None
    if strategy == "nearest":
        matched: List[str] = []
        lidar_idx = 0
        lidar_n = len(lidar_times)
        for ct in camera_times:
            while (lidar_idx + 1 < lidar_n) and (
                abs(lidar_times[lidar_idx + 1] - ct) <= abs(lidar_times[lidar_idx] - ct)
            ):
                lidar_idx += 1
            matched.append(lidar_timestamps[lidar_idx])
        return matched
    n = min(len(camera_times), len(lidar_timestamps))
    return lidar_timestamps[:n]


def _decode_h264_to_png(
    h264_stream: bytes,
    timestamp_list: List[str],
    root_save_dir: str,
    bag_name: str,
    sub_dir: str,
    fps: int,
    ffmpeg_path: str,
    png_compression: int,
) -> int:
    full_save_dir = os.path.join(root_save_dir, bag_name, "Images_resize", sub_dir)
    os.makedirs(full_save_dir, exist_ok=True)

    temp_prefix = f"temp_{bag_name}_{sub_dir}"
    temp_h264 = f"{temp_prefix}.h264"
    temp_mp4 = f"{temp_prefix}.mp4"

    with open(temp_h264, "wb") as f:
        f.write(h264_stream)

    if os.path.exists(temp_mp4):
        os.remove(temp_mp4)

    cmd_copy = [
        ffmpeg_path,
        "-y",
        "-loglevel",
        "error",
        "-framerate",
        str(fps),
        "-i",
        temp_h264,
        "-c:v",
        "copy",
        temp_mp4,
    ]
    cmd_reencode = [
        ffmpeg_path,
        "-y",
        "-loglevel",
        "error",
        "-framerate",
        str(fps),
        "-i",
        temp_h264,
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        temp_mp4,
    ]

    try:
        subprocess.run(cmd_copy, check=True)
    except Exception:
        subprocess.run(cmd_reencode, check=True)

    cap = cv2.VideoCapture(temp_mp4)
    if not cap.isOpened():
        for p in (temp_h264, temp_mp4):
            if os.path.exists(p):
                os.remove(p)
        return 0

    frame_idx = 0
    total_frames = len(timestamp_list)
    saved_count = 0
    last_frame = None

    while cap.isOpened() and frame_idx < total_frames:
        ret, frame = cap.read()
        if not ret:
            break
        last_frame = frame
        timestamp = timestamp_list[frame_idx]
        png_path = os.path.join(full_save_dir, f"{timestamp}.png")
        if os.path.exists(png_path):
            png_path = os.path.join(full_save_dir, f"{timestamp}_f{frame_idx:06d}.png")
        ok = cv2.imwrite(png_path, frame, [cv2.IMWRITE_PNG_COMPRESSION, int(png_compression)])
        if ok:
            saved_count += 1
        frame_idx += 1

    if frame_idx < total_frames:
        filler = last_frame if last_frame is not None else np.zeros((1, 1, 3), dtype=np.uint8)
        while frame_idx < total_frames:
            timestamp = timestamp_list[frame_idx]
            png_path = os.path.join(full_save_dir, f"{timestamp}.png")
            if os.path.exists(png_path):
                png_path = os.path.join(full_save_dir, f"{timestamp}_f{frame_idx:06d}.png")
            ok = cv2.imwrite(png_path, filler, [cv2.IMWRITE_PNG_COMPRESSION, int(png_compression)])
            if ok:
                saved_count += 1
            frame_idx += 1

    cap.release()
    for p in (temp_h264, temp_mp4):
        if os.path.exists(p):
            os.remove(p)
    return saved_count


def _iter_ros2_messages(bag_dir: str, topic: str):
    from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions
    from rclpy.serialization import deserialize_message
    from rosidl_runtime_py.utilities import get_message

    storage_options = StorageOptions(uri=bag_dir, storage_id="")
    converter_options = ConverterOptions(input_serialization_format="cdr", output_serialization_format="cdr")
    reader = SequentialReader()
    reader.open(storage_options, converter_options)

    topic_types = {t.name: t.type for t in reader.get_all_topics_and_types()}
    if topic not in topic_types:
        return

    msg_type = get_message(topic_types[topic])
    reader.set_filter({"topics": [topic]})
    while reader.has_next():
        topic_name, data, t_ns = reader.read_next()
        if topic_name != topic:
            continue
        msg = deserialize_message(data, msg_type)
        yield msg, int(t_ns)


def _load_lidar_timestamps(bag_dir: str, lidar_topic: str) -> Tuple[List[str], List[float]]:
    timestamps: List[str] = []
    times: List[float] = []
    for msg, t_ns in _iter_ros2_messages(bag_dir, lidar_topic):
        stamp_ns = _msg_header_stamp_ns(msg)
        if stamp_ns is None:
            stamp_ns = t_ns
        ts_str, ts_float = _stamp_ns_to_str_and_float(stamp_ns)
        timestamps.append(ts_str)
        times.append(ts_float)
    return timestamps, times


def _extract_camera_stream_and_times(bag_dir: str, camera_topic: str) -> Tuple[bytes, List[float]]:
    h264_stream = b""
    cam_times: List[float] = []
    for msg, t_ns in _iter_ros2_messages(bag_dir, camera_topic):
        data = getattr(msg, "data", None)
        if data is not None:
            h264_stream += bytes(data)
        stamp_ns = _msg_header_stamp_ns(msg)
        if stamp_ns is None:
            cam_times.append(_bag_time_ns_to_float(t_ns))
        else:
            _, ts_float = _stamp_ns_to_str_and_float(stamp_ns)
            cam_times.append(ts_float)
    return h264_stream, cam_times


def _bag_name_from_dir(bag_dir: str) -> str:
    p = Path(bag_dir)
    if p.is_dir():
        return p.name
    return os.path.splitext(os.path.basename(bag_dir))[0]


def main():
    bag_dir = RUN_BAG_DIR
    if not bag_dir:
        raise RuntimeError("RUN_BAG_DIR is empty")
    if not os.path.exists(bag_dir):
        raise FileNotFoundError(bag_dir)

    ffmpeg_path = _resolve_ffmpeg_path(RUN_FFMPEG)
    if not ffmpeg_path:
        raise RuntimeError("ffmpeg not found")

    try:
        import rosbag2_py  # noqa: F401
        import rclpy  # noqa: F401
    except Exception as e:
        raise RuntimeError(f"ROS2 python modules not available: {e}")

    bag_name = _bag_name_from_dir(bag_dir)
    lidar_timestamps, lidar_times = _load_lidar_timestamps(bag_dir, RUN_LIDAR_TOPIC)
    if not lidar_timestamps:
        raise RuntimeError(f"no lidar timestamps from {RUN_LIDAR_TOPIC}")

    total_saved = 0
    for camera_topic, sub_dir in RUN_CAMERA_TOPICS.items():
        h264_stream, cam_times = _extract_camera_stream_and_times(bag_dir, camera_topic)
        if not h264_stream:
            continue
        matched = _match_lidar_timestamps(cam_times, lidar_timestamps, lidar_times, RUN_MATCH_STRATEGY)
        if not matched:
            continue
        saved = _decode_h264_to_png(
            h264_stream=h264_stream,
            timestamp_list=matched,
            root_save_dir=RUN_SAVE_DIR,
            bag_name=bag_name,
            sub_dir=sub_dir,
            fps=RUN_FPS,
            ffmpeg_path=ffmpeg_path,
            png_compression=RUN_PNG_COMPRESSION,
        )
        total_saved += saved
    print(total_saved)


if __name__ == "__main__":
    main()

