import os
import subprocess

import cv2
import numpy as np
import rosbag


BAG_PATH = ""
SAVE_DIR = "./out"
LIDAR_TOPIC = "/sensor/lidar_ml/multi_scan"
CAMERA_TOPICS = {
    "/sensor/camera_front_wide/video": "camera_forward_wide",
    "/sensor/camera_front_far/video": "camera_forward_far",
}
FPS = 10
PNG_COMPRESSION = 3
MATCH_STRATEGY = "index"
FFMPEG_BIN = "ffmpeg"


def _format_sec_nsec(sec, nsec):
    sec_i = int(sec)
    nsec_i = max(0, int(nsec))
    sec_i += nsec_i // 1_000_000_000
    nsec_i %= 1_000_000_000
    micro = (nsec_i + 500) // 1000
    sec_i += micro // 1_000_000
    micro %= 1_000_000
    return f"{sec_i:010d}.{micro:06d}"


def _stamp_to_sec_nsec(stamp):
    if stamp is None:
        return None, None
    if hasattr(stamp, "sec"):
        sec = stamp.sec
    elif hasattr(stamp, "secs"):
        sec = stamp.secs
    else:
        sec = None
    if hasattr(stamp, "nsec"):
        nsec = stamp.nsec
    elif hasattr(stamp, "nsecs"):
        nsec = stamp.nsecs
    elif hasattr(stamp, "nanosec"):
        nsec = stamp.nanosec
    else:
        nsec = None
    return sec, nsec


def _timestamp_from_msg_header(msg):
    stamp = getattr(getattr(msg, "header", None), "stamp", None)
    sec, nsec = _stamp_to_sec_nsec(stamp)
    if sec is None or nsec is None:
        return None, None, None
    return _format_sec_nsec(sec, nsec), float(sec) + float(nsec) / 1e9, (int(sec), int(nsec))


def _match_timestamps(camera_times, lidar_timestamps, lidar_times, strategy):
    if not camera_times or not lidar_timestamps or not lidar_times:
        return None
    if strategy == "nearest":
        matched = []
        lidar_idx = 0
        lidar_n = len(lidar_times)
        for ct in camera_times:
            while (lidar_idx + 1 < lidar_n) and (abs(lidar_times[lidar_idx + 1] - ct) <= abs(lidar_times[lidar_idx] - ct)):
                lidar_idx += 1
            matched.append(lidar_timestamps[lidar_idx])
        return matched
    n = min(len(camera_times), len(lidar_timestamps))
    return lidar_timestamps[:n]


def _extract_lidar_timestamps(bag_path, lidar_topic):
    timestamps = []
    times = []
    with rosbag.Bag(bag_path, "r") as bag:
        for _, msg, _ in bag.read_messages(topics=[lidar_topic]):
            ts_str, ts_float, _ = _timestamp_from_msg_header(msg)
            if ts_str is None:
                continue
            timestamps.append(ts_str)
            times.append(ts_float)
    return timestamps, times


def _extract_h264_and_camera_times(bag_path, camera_topic):
    h264_stream = b""
    camera_times = []
    with rosbag.Bag(bag_path, "r") as bag:
        for _, msg, _ in bag.read_messages(topics=[camera_topic]):
            data = getattr(msg, "data", None)
            if data is None:
                continue
            h264_stream += bytes(data)
            _, ts_float, _ = _timestamp_from_msg_header(msg)
            camera_times.append(ts_float if ts_float is not None else 0.0)
    return h264_stream, camera_times


def _decode_to_png(h264_stream, timestamps, out_dir, bag_name, sub_dir, ffmpeg_bin, fps, png_compression):
    full_save_dir = os.path.join(out_dir, bag_name, "Images_resize", sub_dir)
    os.makedirs(full_save_dir, exist_ok=True)

    temp_prefix = f"temp_{bag_name}_{sub_dir}"
    temp_h264 = f"{temp_prefix}.h264"
    temp_mp4 = f"{temp_prefix}.mp4"

    with open(temp_h264, "wb") as f:
        f.write(h264_stream)

    if os.path.exists(temp_mp4):
        os.remove(temp_mp4)

    cmd = [
        ffmpeg_bin,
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

    try:
        subprocess.run(cmd, check=True)
    except Exception:
        if os.path.exists(temp_h264):
            os.remove(temp_h264)
        raise

    cap = cv2.VideoCapture(temp_mp4)
    if not cap.isOpened():
        for p in (temp_h264, temp_mp4):
            if os.path.exists(p):
                os.remove(p)
        raise RuntimeError(f"cannot open video: {temp_mp4}")

    frame_idx = 0
    total_frames = len(timestamps)
    saved = 0
    last_frame = None

    while cap.isOpened() and frame_idx < total_frames:
        ret, frame = cap.read()
        if not ret:
            break
        last_frame = frame
        ts = timestamps[frame_idx]
        png_path = os.path.join(full_save_dir, f"{ts}.png")
        if os.path.exists(png_path):
            png_path = os.path.join(full_save_dir, f"{ts}_f{frame_idx:06d}.png")
        ok = cv2.imwrite(png_path, frame, [cv2.IMWRITE_PNG_COMPRESSION, int(png_compression)])
        if ok:
            saved += 1
        frame_idx += 1

    if frame_idx < total_frames:
        filler = last_frame if last_frame is not None else np.zeros((1, 1, 3), dtype=np.uint8)
        while frame_idx < total_frames:
            ts = timestamps[frame_idx]
            png_path = os.path.join(full_save_dir, f"{ts}.png")
            if os.path.exists(png_path):
                png_path = os.path.join(full_save_dir, f"{ts}_f{frame_idx:06d}.png")
            ok = cv2.imwrite(png_path, filler, [cv2.IMWRITE_PNG_COMPRESSION, int(png_compression)])
            if ok:
                saved += 1
            frame_idx += 1

    cap.release()
    for p in (temp_h264, temp_mp4):
        if os.path.exists(p):
            os.remove(p)
    return saved


def main():
    if not BAG_PATH:
        raise RuntimeError("BAG_PATH is empty")
    if not os.path.exists(BAG_PATH):
        raise FileNotFoundError(BAG_PATH)

    bag_name = os.path.splitext(os.path.basename(BAG_PATH))[0]
    lidar_timestamps, lidar_times = _extract_lidar_timestamps(BAG_PATH, LIDAR_TOPIC)
    if not lidar_timestamps:
        raise RuntimeError(f"no lidar timestamps from {LIDAR_TOPIC}")

    total = 0
    for camera_topic, sub_dir in CAMERA_TOPICS.items():
        h264_stream, camera_times = _extract_h264_and_camera_times(BAG_PATH, camera_topic)
        if not h264_stream:
            continue
        timestamps = _match_timestamps(camera_times, lidar_timestamps, lidar_times, MATCH_STRATEGY)
        if not timestamps:
            continue
        total += _decode_to_png(
            h264_stream=h264_stream,
            timestamps=timestamps,
            out_dir=SAVE_DIR,
            bag_name=bag_name,
            sub_dir=sub_dir,
            ffmpeg_bin=FFMPEG_BIN,
            fps=FPS,
            png_compression=PNG_COMPRESSION,
        )
    print(total)


if __name__ == "__main__":
    main()

