import argparse
import csv
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Tuple


DEFAULT_BAG_DIR = r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\bags"
DEFAULT_TOPICS = [
    "/sensor/camera_front_wide/video",
    "/sensor/camera_front_far/video",
]


def _count_with_rosbags(bag_path: Path, topics: List[str]) -> Dict[str, int]:
    from rosbags.rosbag1 import Reader

    want = set(topics)
    counts: Dict[str, int] = {t: 0 for t in topics}

    with Reader(bag_path) as reader:
        conns = [c for c in reader.connections if c.topic in want]
        for c, _, _ in reader.messages(conns):
            counts[c.topic] += 1

    return counts


def _try_count_with_rosbag(bag_path: Path, topics: List[str]) -> Tuple[bool, Dict[str, int]]:
    try:
        import rosbag  # type: ignore
    except Exception:
        return False, {}

    counts: Dict[str, int] = {t: 0 for t in topics}
    with rosbag.Bag(str(bag_path), "r") as bag:
        for topic, _, _ in bag.read_messages(topics=topics, raw=True):
            counts[topic] += 1
    return True, counts


def _count_messages(bag_path: Path, topics: List[str]) -> Dict[str, int]:
    ok, counts = _try_count_with_rosbag(bag_path, topics)
    if ok:
        return counts
    return _count_with_rosbags(bag_path, topics)


def _iter_bags(bag_dir: Path) -> Iterable[Path]:
    return sorted(bag_dir.glob("*.bag"), key=lambda p: p.name)


def main():
    parser = argparse.ArgumentParser(description="统计多个ROS1 bag里指定topic的消息数")
    parser.add_argument("--bag-dir", default=DEFAULT_BAG_DIR, help="bag目录路径")
    parser.add_argument("--topic", action="append", default=None, help="要统计的topic（可重复传参）")
    parser.add_argument("--out", default=None, help="输出CSV路径（默认写到bag目录同级）")
    args = parser.parse_args()

    bag_dir = Path(args.bag_dir)
    if not bag_dir.exists() or not bag_dir.is_dir():
        raise FileNotFoundError(str(bag_dir))

    topics = list(args.topic) if args.topic else list(DEFAULT_TOPICS)
    bags = list(_iter_bags(bag_dir))
    out_path = Path(args.out) if args.out else (bag_dir.parent / "bag_topic_message_counts.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    header = ["bag_name", "bag_path", *topics, "total"]
    if not bags:
        with out_path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=header)
            w.writeheader()
        print("bags=0")
        print(f"csv={out_path}")
        print(f"no .bag under {bag_dir}")
        return

    total_by_topic = Counter()
    rows: List[Dict[str, object]] = []

    for bag_path in bags:
        try:
            counts = _count_messages(bag_path, topics)
        except Exception:
            continue
        total = sum(counts.values())
        for t, n in counts.items():
            total_by_topic[t] += int(n)
        row: Dict[str, object] = {"bag_name": bag_path.name, "bag_path": str(bag_path)}
        for t in topics:
            row[t] = int(counts.get(t, 0))
        row["total"] = int(total)
        rows.append(row)

    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    print(f"bags={len(rows)}")
    print(f"csv={out_path}")
    print("totals:")
    for t in topics:
        print(t, int(total_by_topic[t]))


if __name__ == "__main__":
    main()
