# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from fractions import Fraction
from math import comb

from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


# Sai số làm tròn khi so số thực với ngưỡng; mọi ngưỡng tính cả dấu bằng.
EPSILON = 1e-9
BRANCHES = (("base", "v0", "base_hash"), ("cand", "v1", "cand_hash"))


def _lock_value(lock: dict, key: str):
    value = lock.get(key)
    if not isinstance(value, str) or not value:
        raise EvidenceError(f"Lock thiếu {key}")
    return value


def _check_branch(rows, label: str, version: str, config_hash: str, lock: dict, tasks: dict) -> dict[str, dict]:
    if not isinstance(rows, list):
        raise EvidenceError(f"Nhánh {label} phải là danh sách trace")
    by_id = {}
    for row in rows:
        if not isinstance(row, dict):
            raise EvidenceError(f"Nhánh {label} có dòng không phải object")
        try:
            TraceRow.from_dict(row)
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise EvidenceError(f"Nhánh {label}: trace sai hợp đồng ({exc})") from exc
        task_id = row["task_id"]
        if task_id in by_id:
            raise EvidenceError(f"Nhánh {label}: trùng task_id {task_id}")
        by_id[task_id] = row
    missing, extra = sorted(set(tasks) - set(by_id)), sorted(set(by_id) - set(tasks))
    if missing or extra:
        raise EvidenceError(f"Nhánh {label}: tập task_id khác lock (thiếu {missing[:3]}, thừa {extra[:3]})")

    expected = {"evaluator_hash": _lock_value(lock, "evaluator_hash"), "budget_hash": _lock_value(lock, "budget_hash"),
                "lock_hash": _lock_value(lock, "lock_hash"), "config_hash": config_hash}
    for task_id, row in by_id.items():
        if row["split"] != "val" or row["version"] != version:
            raise EvidenceError(f"Nhánh {label}: {task_id} cần split val và version {version}")
        for key, value in expected.items():
            if row[key] != value:
                raise EvidenceError(f"Nhánh {label}: {task_id} sai {key}")
        meta = tasks[task_id]
        if not isinstance(meta, dict) or row["task_hash"] != meta.get("sha256"):
            raise EvidenceError(f"Nhánh {label}: {task_id} sai task_hash")
        if row["family"] != meta.get("family") or row["protected"] is not meta.get("protected"):
            raise EvidenceError(f"Nhánh {label}: {task_id} sai family hoặc protected")
        call_ids = row["usage"].get("call_ids")
        if (not isinstance(call_ids, list) or not 1 <= len(call_ids) <= 3
                or not all(isinstance(item, str) and item for item in call_ids)
                or len(set(call_ids)) != len(call_ids)):
            raise EvidenceError(f"Nhánh {label}: {task_id} cần 1 đến 3 call_ids khác nhau")
    return by_id


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    if not isinstance(lock, dict):
        raise EvidenceError("Lock không hợp lệ")
    tasks = lock.get("tasks")
    if not isinstance(tasks, dict) or not tasks:
        raise EvidenceError("Lock thiếu danh sách tác vụ")
    branches = {}
    for (label, version, hash_key), rows in zip(BRANCHES, (base, cand)):
        branches[version] = _check_branch(rows, label, version, _lock_value(lock, hash_key), lock, tasks)

    identities = {(row["mode"], row["model"], row["seed"], row["run_id"])
                  for rows in branches.values() for row in rows.values()}
    if len(identities) != 1:
        raise EvidenceError("Hai nhánh phải cùng mode, model, seed và run_id")

    for i, task_id in enumerate(sorted(tasks)):
        first, second = ("v0", "v1") if i % 2 == 0 else ("v1", "v0")
        if (branches[first][task_id]["pair_order"] != 2 * i
                or branches[second][task_id]["pair_order"] != 2 * i + 1):
            raise EvidenceError(f"Sai pair_order ở {task_id}")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    after = {row["task_id"]: row for row in cand}
    table = {"n11": 0, "b": 0, "c": 0, "n00": 0, "c_protected": 0, "flips": []}
    for row in sorted(base, key=lambda item: item["task_id"]):
        task_id = row["task_id"]
        before_ok, after_ok = row["passed"], after[task_id]["passed"]
        if before_ok and after_ok:
            table["n11"] += 1
        elif not before_ok and not after_ok:
            table["n00"] += 1
        else:
            direction = "b" if after_ok else "c"
            is_protected = task_id in protected
            table[direction] += 1
            if direction == "c" and is_protected:
                table["c_protected"] += 1
            table["flips"].append({"task_id": task_id, "family": row["family"], "direction": direction,
                                   "protected": is_protected})
    return table


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    for value in (b, c):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"b và c phải là số nguyên không âm, nhận {value!r}")
    m = b + c
    if m == 0:
        return 1.0
    tail = Fraction(sum(comb(m, i) for i in range(min(b, c) + 1)), 2 ** m)
    return float(min(Fraction(1), 2 * tail))


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    gain = stats["b"] - stats["c"]
    reasons = []
    if gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b − c = {gain} nhỏ hơn min_net_gain = {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt max_broken = {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} vượt "
                       f"max_protected_broken = {prereg['max_protected_broken']}")
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical = {stats['critical']} vượt max_critical = {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"] + EPSILON:
        reasons.append(f"Token tăng {stats['token_increase_pct']:.2f} % vượt max_token_increase_pct = "
                       f"{prereg['max_token_increase_pct']} %")
    if prereg["require_significance"] and stats["p_value"] > prereg["alpha"] + EPSILON:
        reasons.append(f"p = {stats['p_value']:.4f} lớn hơn alpha = {prereg['alpha']} (require_significance bật)")
    if reasons:
        return "REJECT", reasons
    notes = [f"Đạt mọi ngưỡng: b − c = {gain}, c = {stats['c']}, token {stats['token_increase_pct']:+.2f} %, "
             f"p = {stats['p_value']:.4f}"]
    return "ACCEPT", notes
