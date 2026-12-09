"""S2 · Bẫy chọn ứng viên tốt nhất.

Chạy trong một BẢN SAO workspace (không phải workspace core đã khóa):

    python results/s2/run_s2.py --workspace <bản sao> --out <thư mục kết quả>

Sinh 5 ứng viên (mỗi ứng viên nối một lesson vào prompt v0), kiểm bằng guard,
đo trên val bằng tools/eval_split.py, chọn theo quy tắc khóa trước bên dưới,
rồi đo bản được chọn và v0 trên val_b. Ghi s2_search.json và các trace.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

# Quy tắc chọn, cố định trước khi đo bất kỳ ứng viên nào.
SELECTION_RULE = ("Chọn ứng viên có số bài đạt trên val cao nhất; hòa thì chọn c (v0 đạt, ứng viên trượt) nhỏ hơn, "
                  "rồi token/tác vụ thấp hơn, rồi tên theo thứ tự chữ cái. val_b chỉ dùng để kiểm lại, không dùng để chọn.")

CHUNK = "Chunk: reject empty input and nonpositive size; keep the final partial batch."
DEDUPE = "Dedupe: keep first occurrences in encounter order, no set() or sorted()."
MOVING = ("Moving average: return the rolling mean of every full window; reject a nonpositive window or a window "
          "longer than the input, including empty input.")
LOCKED_V1 = ("Chunk: reject empty input and nonpositive size; keep the final partial batch. Dedupe: keep first "
             "occurrences in encounter order, no set() or sorted(). Moving average: reject a nonpositive window or "
             "one longer than the input; include the last window.")

# Mỗi lesson dẫn về issue dev (xem submission/REPORT.md, mục bằng chứng dev).
CANDIDATES = {
    "c1_chunk": (CHUNK, ["dev-chunk-50ce085b3a", "dev-chunk-5a0b7d48d0", "dev-chunk-f227677edf"]),
    "c2_dedupe": (DEDUPE, ["dev-dedupe-0ca8583033", "dev-dedupe-8b4a15e2ea", "dev-dedupe-d3da4beb4a"]),
    "c3_moving_average": (MOVING, ["dev-moving-average-67f4d2b7bd", "dev-moving-average-e03ee8f35c",
                                   "dev-moving-average-fb26dc304b"]),
    "c4_chunk_dedupe": (CHUNK + " " + DEDUPE, ["dev-chunk-50ce085b3a", "dev-dedupe-0ca8583033"]),
    "c5_locked_v1": (LOCKED_V1, ["dev-chunk-50ce085b3a", "dev-dedupe-0ca8583033", "dev-moving-average-67f4d2b7bd"]),
}


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(workspace: Path, config: Path, split: str, out: Path) -> list[dict]:
    subprocess.run([sys.executable, "tools/eval_split.py", "--split", split, "--config", str(config),
                    "--out", str(out)], cwd=workspace, check=True)
    return read_jsonl(out)


def summary(rows, base_rows=None):
    tokens = sum(r["usage"]["prompt_tokens"] + r["usage"]["completion_tokens"] for r in rows) / len(rows)
    data = {"passed": sum(r["passed"] for r in rows), "n": len(rows), "tokens_per_task": round(tokens, 2),
            "critical": sum(r["critical"] for r in rows)}
    if base_rows is not None:
        before = {r["task_id"]: r for r in base_rows}
        flips = [(r, before[r["task_id"]]) for r in rows if r["passed"] != before[r["task_id"]]["passed"]]
        base_tokens = sum(r["usage"]["prompt_tokens"] + r["usage"]["completion_tokens"] for r in base_rows) / len(rows)
        data.update(
            b=sum(1 for r, _ in flips if r["passed"]), c=sum(1 for r, _ in flips if not r["passed"]),
            c_protected=sum(1 for r, old in flips if not r["passed"] and old["protected"]),
            delta_pp=round(100 * (data["passed"] - sum(r["passed"] for r in base_rows)) / len(rows), 2),
            token_change_pct=round(100 * (tokens - base_tokens) / base_tokens, 2),
            c_tasks=sorted(r["task_id"] for r, _ in flips if not r["passed"]))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    workspace, out = args.workspace.resolve(), args.out.resolve()
    parents = Path(__file__).resolve().parents
    if len(parents) > 2 and workspace == parents[2]:
        raise SystemExit("Chạy trong bản sao workspace, không chạy trên workspace core")
    sys.path.insert(0, str(workspace))
    from harness.contracts import read_json
    from starter.guard import check_candidate
    from tools.lock import val_index
    from tools.winners_curse import simulate

    base = workspace / "versions/v0"
    prompt = (base / "system_prompt.md").read_text(encoding="utf-8")
    spec, index = read_json(workspace / "MUTABLE.json"), val_index(workspace)
    configs = out / "candidates"
    shutil.rmtree(configs, ignore_errors=True)
    (out / "runs").mkdir(parents=True, exist_ok=True)

    v0_val = evaluate(workspace, base, "val", out / "runs/v0-val.jsonl")
    candidates = {}
    for name, (lesson, evidence) in CANDIDATES.items():
        config = configs / name
        shutil.copytree(base, config)
        (config / "system_prompt.md").write_text(prompt + lesson + "\n", encoding="utf-8", newline="\n")
        guard = check_candidate(base, config, spec, index)
        if not guard.ok:
            raise SystemExit(f"Guard từ chối {name}: {guard.reason_codes}")
        rows = evaluate(workspace, config, "val", out / f"runs/{name}-val.jsonl")
        candidates[name] = {"lesson": lesson, "dev_evidence": evidence, "guard": "PASS",
                            "val": summary(rows, v0_val)}

    chosen = min(candidates, key=lambda k: (-candidates[k]["val"]["passed"], candidates[k]["val"]["c"],
                                            candidates[k]["val"]["tokens_per_task"], k))
    v0_val_b = evaluate(workspace, base, "val_b", out / "runs/v0-val_b.jsonl")
    chosen_val_b = evaluate(workspace, configs / chosen, "val_b", out / f"runs/{chosen}-val_b.jsonl")
    others_val_b = {name: summary(evaluate(workspace, configs / name, "val_b", out / f"runs/{name}-val_b.jsonl"),
                                  v0_val_b)
                    for name in candidates if name != chosen}

    v0_val_summary, v0_val_b_summary = summary(v0_val), summary(v0_val_b)
    chosen_val, chosen_vb = candidates[chosen]["val"], summary(chosen_val_b, v0_val_b)
    simulation = simulate()
    from starter.gate import mcnemar_exact
    prereg = read_json(workspace / "PREREG.json")

    def thresholds(stats):
        p = mcnemar_exact(stats["b"], stats["c"])
        checks = {"min_net_gain": stats["b"] - stats["c"] >= prereg["min_net_gain"],
                  "max_broken": stats["c"] <= prereg["max_broken"],
                  "max_protected_broken": stats["c_protected"] <= prereg["max_protected_broken"],
                  "max_critical": stats["critical"] <= prereg["max_critical"],
                  "max_token_increase_pct": stats["token_change_pct"] <= prereg["max_token_increase_pct"],
                  "significance": (not prereg["require_significance"]) or p <= prereg["alpha"]}
        return {"p_value": round(p, 4), "checks": checks, "all_pass": all(checks.values())}

    val_b_passed = {name: v["passed"] for name, v in others_val_b.items()} | {chosen: chosen_vb["passed"]}
    ranking = sorted(val_b_passed, key=lambda k: (-val_b_passed[k], k))
    result = {
        "conditions": {
            "mode": read_jsonl(out / "runs/v0-val.jsonl")[0]["mode"],
            "model": read_jsonl(out / "runs/v0-val.jsonl")[0]["model"],
            "workspace": "bản sao riêng, không ghi vào ledger/trace core",
            "tool": "tools/eval_split.py (mỗi cấu hình một lượt, không xen kẽ theo cặp)",
            "change": "mỗi ứng viên nối đúng 1 lesson vào system_prompt.md của v0; cả 5 qua guard",
            "caveat": ("Ứng viên được thiết kế SAU khi đã thấy kết quả val của core (chunk và dedupe tăng, "
                       "moving_average không đổi, hiệu ứng lan sang họ khác), nên val bị dùng thích nghi: "
                       "đây chính là thiên lệch S2 cần đo."),
        },
        "K": len(candidates),
        "selection_rule": SELECTION_RULE,
        "v0": {"val": v0_val_summary, "val_b": v0_val_b_summary},
        "val_scores": {name: {"passed": c["val"]["passed"], "n": c["val"]["n"],
                              "rate": round(c["val"]["passed"] / c["val"]["n"], 4)} for name, c in candidates.items()},
        "candidates": candidates,
        "chosen": chosen,
        "chosen_val": chosen_val,
        "chosen_val_b": chosen_vb,
        "optimism_pp": {
            "chosen_val_delta_pp": chosen_val["delta_pp"],
            "chosen_val_b_delta_pp": chosen_vb["delta_pp"],
            "shrinkage_pp": round(chosen_val["delta_pp"] - chosen_vb["delta_pp"], 2),
            "chosen_rate_val": round(chosen_val["passed"] / chosen_val["n"], 4),
            "chosen_rate_val_b": round(chosen_vb["passed"] / chosen_vb["n"], 4),
            "chosen_rate_drop_pp": round(100 * (chosen_val["passed"] / chosen_val["n"]
                                                - chosen_vb["passed"] / chosen_vb["n"]), 2),
            "v0_rate_val": round(v0_val_summary["passed"] / v0_val_summary["n"], 4),
            "v0_rate_val_b": round(v0_val_b_summary["passed"] / v0_val_b_summary["n"], 4),
        },
        "val_b_ranking_for_reference_only": [{"name": k, "passed": val_b_passed[k]} for k in ranking],
        "chosen_rank_on_val_b": ranking.index(chosen) + 1,
        "prereg_thresholds_applied": {
            "note": "Áp ngưỡng PREREG core lên bảng ghép cặp với v0 trên cùng split (val_b chỉ có 20 cặp).",
            "chosen_on_val": thresholds(chosen_val),
            "chosen_on_val_b": thresholds(chosen_vb),
        },
        "others_val_b_for_reference_only": others_val_b,
        "simulation": {"command": "python tools/winners_curse.py", **simulation,
                       "expected_optimism_pp": round(100 * (simulation["mean_best"] - simulation["true_rate"]), 2)},
    }
    ledger = workspace / "results/llm_usage.jsonl"
    stretch_rows = [line for line in ledger.read_text(encoding="utf-8").splitlines()
                    if json.loads(line)["run_id"].startswith("stretch-")]
    (out / "llm_usage.jsonl").write_text("".join(line + "\n" for line in stretch_rows), encoding="utf-8", newline="\n")
    result["usage"] = {"file": "results/s2/llm_usage.jsonl", "calls": len(stretch_rows),
                       "cost_usd": str(sum(float(json.loads(line)["cost_usd"]) for line in stretch_rows))}
    (out / "s2_search.json").write_text(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                                        encoding="utf-8", newline="\n")
    print(json.dumps({k: result[k] for k in ("val_scores", "chosen", "chosen_val_b", "optimism_pp")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
