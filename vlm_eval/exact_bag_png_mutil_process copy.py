# -*- coding: utf-8 -*-
import rosbags
import cv2
import numpy as np
import os
import subprocess
import argparse
import threading
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

# ===================== 配置项（无需频繁修改）=====================
DEFAULT_BAG_DIR = "./bags"              # 默认bag文件夹路径
BASE_SAVE_SUBDIR = "Images_resize"      # 固定子目录名（不可改）
DEFAULT_THREADS = 4                     # 默认线程数（根据CPU核心调整）
# 多话题配置：{话题名: 保存子目录}
TOPIC_CONFIG = {
    "/sensor/camera_front_wide/video": "camera_forward_wide",
    "/sensor/camera_front_far/video": "camera_forward_far"
}
# 相机配置（若不同话题参数不同，可改为字典映射）
CAMERA_CONFIG = {
    "width": 3840,        # 相机宽度
    "height": 2160,       # 相机高度
    "frame_rate": 10      # 帧率
}
# =====================================================================

# 全局锁：避免多线程打印混乱
print_lock = threading.Lock()

def log_print(msg):
    """线程安全的打印函数"""
    with print_lock:
        print(msg)

def _format_sec_nsec(sec, nsec):
    # 1秒 = 10^9纳秒，要保留六位小数（即精确到微秒）
    # 先将纳秒数转为以秒为单位的小数（nsec / 1e9），再乘以1e6得到六位小数的基数
    # round函数四舍五入到整数，确保六位小数的精度
    microsec = round(nsec / 1000)  # 1微秒=1000纳秒，直接转微秒并四舍五入
    # 将微秒数格式化为6位数字（不足补0，超过则自然显示）
    microsec_str = f"{int(microsec):06d}"
    # 拼接秒数（10位，不足补0）和毫秒数（6位），保留原有的格式结构
    return f"{int(sec):010d}.{microsec_str}"
    # nsec_str = f"{int(nsec):09d}"
    # return f"{int(sec):010d}.{nsec_str[:6]}"

def _sec_nsec_to_float(sec, nsec):
    try:
        return float(sec) + float(nsec) / 1e9
    except Exception:
        return 0.0

def _get_stamp_sec_nsec(stamp):
    if stamp is None:
        return None, None
    if hasattr(stamp, 'sec'):
        sec = stamp.sec
    elif hasattr(stamp, 'secs'):
        sec = stamp.secs
    else:
        sec = None
    if hasattr(stamp, 'nsec'):
        nsec = stamp.nsec
    elif hasattr(stamp, 'nsecs'):
        nsec = stamp.nsecs
    else:
        nsec = None
    return sec, nsec

def _get_bag_time_sec_nsec(bag_time):
    if bag_time is None:
        return None, None
    if hasattr(bag_time, 'to_sec'):
        t = float(bag_time.to_sec())
        sec = int(t)
        nsec = int(round((t - sec) * 1e9))
        return sec, nsec
    if hasattr(bag_time, 'sec') and hasattr(bag_time, 'nsec'):
        return bag_time.sec, bag_time.nsec
    if hasattr(bag_time, 'secs') and hasattr(bag_time, 'nsecs'):
        return bag_time.secs, bag_time.nsecs
    return None, None

def get_timestamp(msg, bag_time=None, source="header"):
    if source == "bag":
        sec, nsec = _get_bag_time_sec_nsec(bag_time)
    else:
        stamp = getattr(getattr(msg, "header", None), "stamp", None)
        sec, nsec = _get_stamp_sec_nsec(stamp)
        if sec is None or nsec is None:
            sec, nsec = _get_bag_time_sec_nsec(bag_time)
    if sec is None or nsec is None:
        sec, nsec = 0, 0
    return _format_sec_nsec(sec, nsec), _sec_nsec_to_float(sec, nsec)

def detect_lidar_topic(bag_path):
    try:
        bag = rosbags.Bag(bag_path, 'r')
        _, topics_info = bag.get_type_and_topic_info()
        topics = list(topics_info.keys())
        bag.close()
    except Exception:
        return None

    candidates = []
    for t in topics:
        lt = t.lower()
        score = 0
        if "lidar" in lt:
            score += 100
        if "velodyne" in lt:
            score += 80
        if "points" in lt:
            score += 20
        if "scan" in lt:
            score += 10
        if score > 0:
            candidates.append((score, t))

    if not candidates:
        return None
    candidates.sort(key=lambda x: (-x[0], x[1]))
    return candidates[0][1]

def extract_topic_data(bag_path, topic, timestamp_source="header"):
    """提取单个话题的H264流和时间戳列表"""
    if not os.path.exists(bag_path):
        log_print(f"❌ 错误：找不到bag文件 {bag_path}")
        return None, None, None
    
    h264_stream = b''
    timestamp_list = []
    time_sec_list = []
    
    try:
        bag = rosbags.Bag(bag_path, 'r')
        msg_count = 0
        for _, msg, t in bag.read_messages(topics=[topic]):
            h264_stream += bytes(msg.data)
            ts_str, ts_sec = get_timestamp(msg, t, source=timestamp_source)
            timestamp_list.append(ts_str)
            time_sec_list.append(ts_sec)
            msg_count += 1
        bag.close()
        log_print(f"✅ 提取 [{os.path.basename(bag_path)}][{topic}] 消息数：{msg_count}")
        return h264_stream, timestamp_list, time_sec_list
    except Exception as e:
        log_print(f"❌ 提取 [{os.path.basename(bag_path)}][{topic}] 失败：{str(e)}")
        return None, None, None

def extract_timestamps_only(bag_path, topic, timestamp_source="header"):
    if not os.path.exists(bag_path):
        log_print(f"❌ 错误：找不到bag文件 {bag_path}")
        return None, None
    timestamps = []
    times = []
    try:
        bag = rosbags.Bag(bag_path, 'r')
        msg_count = 0
        for _, msg, t in bag.read_messages(topics=[topic]):
            ts_str, ts_sec = get_timestamp(msg, t, source=timestamp_source)
            timestamps.append(ts_str)
            times.append(ts_sec)
            msg_count += 1
        bag.close()
        log_print(f"✅ 提取 [{os.path.basename(bag_path)}][{topic}] 消息数：{msg_count}")
        return timestamps, times
    except Exception as e:
        log_print(f"❌ 提取 [{os.path.basename(bag_path)}][{topic}] 失败：{str(e)}")
        return None, None

def _match_lidar_timestamps(camera_times, lidar_timestamps, lidar_times, strategy="index"):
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

def decode_topic_to_png(h264_stream, timestamp_list, root_save_dir, bag_name, sub_dir, width, height, fps):
    """
    解码单个话题为PNG，保存路径：root_save_dir/bag_name/Images_resize/sub_dir
    """
    # 核心路径拼接：根目录 → bag名 → Images_resize → 子目录
    full_save_dir = os.path.join(root_save_dir, bag_name, BASE_SAVE_SUBDIR, sub_dir)
    os.makedirs(full_save_dir, exist_ok=True)
    
    # 临时文件（带bag名称前缀，避免多线程冲突）
    temp_prefix = f"temp_{bag_name}_{sub_dir}"
    temp_h264 = f"{temp_prefix}.h264"
    temp_mp4 = f"{temp_prefix}.mp4"
    
    # 写入H264数据
    with open(temp_h264, 'wb') as f:
        f.write(h264_stream)
    
    # 转码为MP4
    cmd_transcode = [
        "ffmpeg", "-loglevel", "error",
        "-framerate", str(fps),
        "-i", temp_h264,
        "-c:v", "copy",
        temp_mp4
    ]
    try:
        subprocess.run(cmd_transcode, check=True)
    except subprocess.CalledProcessError as e:
        log_print(f"❌ [{bag_name}][{sub_dir}] 转码失败：{str(e)}")
        os.remove(temp_h264)
        return 0
    
    # 逐帧提取保存
    cap = cv2.VideoCapture(temp_mp4)
    if not cap.isOpened():
        log_print(f"❌ [{bag_name}][{sub_dir}] 无法打开视频文件")
        os.remove(temp_h264)
        os.remove(temp_mp4)
        return 0
    
    frame_idx = 0
    total_frames = len(timestamp_list)
    saved_count = 0
    
    while cap.isOpened() and frame_idx < total_frames:
        ret, frame = cap.read()
        if not ret:
            break
        
        # 保存PNG
        timestamp = timestamp_list[frame_idx]
        png_path = os.path.join(full_save_dir, f"{timestamp}.png")
        if os.path.exists(png_path):
            png_path = os.path.join(full_save_dir, f"{timestamp}_f{frame_idx:06d}.png")
        cv2.imwrite(png_path, frame, [cv2.IMWRITE_PNG_COMPRESSION, 0])
        
        saved_count += 1
        frame_idx += 1
    
    # 清理资源
    cap.release()
    for temp_file in [temp_h264, temp_mp4]:
        if os.path.exists(temp_file):
            os.remove(temp_file)
    
    log_print(f"✅ [{bag_name}][{sub_dir}] 保存完成：{saved_count} 帧 | 路径：{full_save_dir}")
    return saved_count

def process_single_bag(bag_file, root_save_dir="."):
    """
    处理单个bag文件的所有话题
    :param bag_file: bag文件路径
    :param root_save_dir: 根保存目录（默认当前目录）
    """
    if not bag_file.endswith('.bag'):
        log_print(f"⚠️  跳过非bag文件：{bag_file}")
        return 0
    
    # 获取bag文件名（不含后缀）
    bag_name = os.path.splitext(os.path.basename(bag_file))[0]
    log_print(f"\n========== 开始处理：{bag_name} ==========")
    log_print(f"📁 根保存目录：{os.path.abspath(root_save_dir)}")
    
    total_saved = 0
    lidar_timestamps = None
    lidar_times = None
    timestamp_source = getattr(process_single_bag, "_timestamp_source", "header")
    use_lidar_timestamp = getattr(process_single_bag, "_use_lidar_timestamp", False)
    lidar_topic = getattr(process_single_bag, "_lidar_topic", None)
    match_strategy = getattr(process_single_bag, "_match_strategy", "index")

    if use_lidar_timestamp:
        if not lidar_topic:
            lidar_topic = detect_lidar_topic(bag_file)
        if not lidar_topic:
            log_print("❌ 未指定lidar话题，且无法自动识别lidar话题，改用相机时间戳命名")
            use_lidar_timestamp = False
        else:
            log_print(f"🧭 使用lidar话题作为命名基准：{lidar_topic} | 匹配方式：{match_strategy}")
            lidar_timestamps, lidar_times = extract_timestamps_only(bag_file, lidar_topic, timestamp_source=timestamp_source)
            if not lidar_timestamps:
                log_print("❌ lidar话题未提取到时间戳，改用相机时间戳命名")
                use_lidar_timestamp = False

    # 处理当前bag的所有配置话题
    for topic, sub_dir in TOPIC_CONFIG.items():
        # 提取数据
        h264_stream, cam_timestamp_list, cam_time_list = extract_topic_data(bag_file, topic, timestamp_source=timestamp_source)
        if not h264_stream or not cam_timestamp_list:
            continue

        if use_lidar_timestamp:
            matched = _match_lidar_timestamps(cam_time_list, lidar_timestamps, lidar_times, strategy=match_strategy)
            if not matched:
                timestamp_list = cam_timestamp_list
            else:
                timestamp_list = matched
        else:
            timestamp_list = cam_timestamp_list
        
        # 解码保存
        saved = decode_topic_to_png(
            h264_stream=h264_stream,
            timestamp_list=timestamp_list,
            root_save_dir=root_save_dir,
            bag_name=bag_name,
            sub_dir=sub_dir,
            width=CAMERA_CONFIG["width"],
            height=CAMERA_CONFIG["height"],
            fps=CAMERA_CONFIG["frame_rate"]
        )
        total_saved += saved
    
    log_print(f"========== 完成处理：{bag_name} | 总计保存：{total_saved} 帧 ==========")
    return total_saved

def process_bag_folder(bag_dir, root_save_dir, thread_num):
    """多线程处理文件夹下所有bag文件（强制指定根保存目录）"""
    # 校验根保存目录：不存在则创建
    if not os.path.exists(root_save_dir):
        os.makedirs(root_save_dir)
        log_print(f"📁 根保存目录不存在，已创建：{os.path.abspath(root_save_dir)}")
    
    # 获取文件夹下所有bag文件
    bag_files = [
        os.path.join(bag_dir, f) 
        for f in os.listdir(bag_dir) 
        if f.endswith('.bag')
    ]
    if not bag_files:
        log_print(f"❌ 文件夹 {bag_dir} 中未找到任何bag文件")
        return 0
    
    log_print(f"\n===== 开始批量处理文件夹：{bag_dir} =====")
    log_print(f"📂 共发现 {len(bag_files)} 个bag文件")
    log_print(f"🔧 使用 {thread_num} 个线程并行处理")
    log_print(f"📁 所有文件将保存至根目录：{os.path.abspath(root_save_dir)}")
    
    total_saved_all = 0
    start_time = time.time()
    
    # 多线程执行
    with ThreadPoolExecutor(max_workers=thread_num) as executor:
        # 提交所有任务（传递根保存目录）
        future_to_bag = {
            executor.submit(process_single_bag, bag_file, root_save_dir): bag_file
            for bag_file in bag_files
        }
        
        # 追踪完成状态
        completed = 0
        for future in as_completed(future_to_bag):
            bag_file = future_to_bag[future]
            completed += 1
            try:
                saved = future.result()
                total_saved_all += saved
                log_print(f"\n📊 进度：{completed}/{len(bag_files)} | 累计保存：{total_saved_all} 帧")
            except Exception as e:
                log_print(f"❌ 处理 {os.path.basename(bag_file)} 时发生未捕获异常：{str(e)}")
    
    # 统计耗时
    elapsed_time = time.time() - start_time
    log_print(f"\n===== 批量处理完成 =====")
    log_print(f"⏱️  总耗时：{elapsed_time:.2f} 秒")
    log_print(f"📈 总计保存PNG帧：{total_saved_all} 个")
    log_print(f"📁 所有文件最终根目录：{os.path.abspath(root_save_dir)}")
    
    return total_saved_all

def main():
    # 命令行参数解析
    parser = argparse.ArgumentParser(description='ROS Bag视频帧提取工具（支持单文件/批量文件夹）')
    parser.add_argument('--mode', type=str, required=True, choices=['single', 'batch'],
                        help='运行模式：single（单个bag）/ batch（文件夹批量）')
    parser.add_argument('--path', type=str, required=True,
                        help='文件/文件夹路径：single模式填bag文件路径，batch模式填文件夹路径')
    parser.add_argument('--save-dir', type=str,
                        help='根保存目录（batch模式必填，single模式可选，默认当前目录）')
    parser.add_argument('--threads', type=int, default=DEFAULT_THREADS,
                        help=f'批量模式线程数（默认：{DEFAULT_THREADS}）')
    parser.add_argument('--timestamp-source', type=str, default='header', choices=['header', 'bag'],
                        help='时间戳来源：header=msg.header.stamp（默认）/ bag=bag记录时间')
    parser.add_argument('--use-lidar-timestamp', action='store_true',
                        help='导出图片按lidar时间戳命名（默认按相机话题时间戳命名）')
    parser.add_argument('--lidar-topic', type=str, default=None,
                        help='lidar话题名（不填则自动识别，识别失败会回退到相机时间戳）')
    parser.add_argument('--match-strategy', type=str, default='index', choices=['index', 'nearest'],
                        help='相机帧与lidar帧匹配：index=按顺序对齐/ nearest=按最近时间匹配')
    
    args = parser.parse_args()
    process_single_bag._timestamp_source = args.timestamp_source
    process_single_bag._use_lidar_timestamp = args.use_lidar_timestamp
    process_single_bag._lidar_topic = args.lidar_topic
    process_single_bag._match_strategy = args.match_strategy
    
    # 执行对应模式
    if args.mode == 'single':
        # 单文件模式：save-dir可选，默认当前目录
        root_save_dir = args.save_dir if args.save_dir else "."
        if not os.path.exists(args.path):
            log_print(f"❌ 错误：找不到文件 {args.path}")
            return
        process_single_bag(args.path, root_save_dir)
    
    elif args.mode == 'batch':
        # 批量模式：强制检查save-dir参数
        if not args.save_dir:
            log_print(f"❌ 批量模式必须指定 --save-dir 参数！")
            parser.print_help()
            return
        if not os.path.isdir(args.path):
            log_print(f"❌ 错误：{args.path} 不是有效文件夹")
            return
        process_bag_folder(args.path, args.save_dir, args.threads)

if __name__ == "__main__":
    main()
