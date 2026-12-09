import copy
import json
from dataclasses import dataclass


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


MIN_EVIDENCE = 2


def _require_dev(row, where: str) -> None:
    if not isinstance(row, dict):
        raise ValueError(f"{where}: dòng trace phải là object JSON")
    if row.get("split") != "dev":
        raise SplitError(f"{where}: split phải là 'dev', nhận {row.get('split')!r}")


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    rows = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            _require_dev(row, f"{path}:{number}")
            rows.append(row)
    return rows


def _failure_events(row: dict) -> list[dict]:
    """Event test_result trượt của một dòng trace, chép nguyên bản."""
    events = row.get("events")
    if not isinstance(events, list):
        return []
    return [copy.deepcopy(event) for event in events
            if isinstance(event, dict) and event.get("type") == "test_result" and event.get("passed") is False]


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
        raise ValueError(f"min_size phải là số nguyên >= 1, nhận {min_size!r}")
    for index, row in enumerate(rows):
        _require_dev(row, f"dòng {index}")

    groups: dict[str, dict[str, list[dict]]] = {}
    for row in rows:
        tags = row.get("failed_tags") or []
        if row.get("passed") is not False or not tags:
            continue
        key = f"{row['family']}:{tags[0]}"
        task_events = groups.setdefault(key, {})
        if row["task_id"] not in task_events:
            task_events[row["task_id"]] = _failure_events(row)

    clusters = []
    for key, task_events in groups.items():
        task_ids = sorted(task_events)
        evidence = [{"task_id": task_id, "split": "dev", "event": event}
                    for task_id in task_ids for event in task_events[task_id]]
        if len(task_ids) >= min_size and len(evidence) >= MIN_EVIDENCE:
            clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence))
    clusters.sort(key=lambda cluster: (-len(cluster.task_ids), cluster.key))
    return clusters
