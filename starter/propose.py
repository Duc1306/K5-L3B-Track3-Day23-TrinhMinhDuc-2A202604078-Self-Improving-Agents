import json
import re
import shutil
import tempfile
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

MAX_CARDS = 3
EVENT_FIELDS = ("suite", "passed", "attempt", "failed_tags")
SKILL_PATH = re.compile(r"skills/[\w-]+\.md")

SYSTEM_MESSAGE = """You improve a Python bugfix agent by changing exactly one of its configuration files.
The agent reads system_prompt.md, skills/*.md and memory.jsonl before repairing a function.
You receive repeated failure clusters from the dev split only and the current configuration.
Propose one change that addresses the cause of a cluster and generalises to other tasks of that family.
Do not mention task ids, test suites, grading or measurement settings, and never suggest skipping or editing tests.
Answer with one JSON object with exactly these fields:
change_type ("edit_prompt" replaces system_prompt.md, "add_skill" creates skills/<name>.md,
"add_memory" appends 1-5 JSON objects to memory.jsonl), target_file, content, target_cluster, hypothesis,
predicted_delta_pp (number), predicted_token_change_pct (number)."""


def _card(cluster: dict) -> dict:
    events = []
    for item in cluster.get("evidence", []):
        event = item.get("event", {}) if isinstance(item, dict) else {}
        events.append({key: event[key] for key in EVENT_FIELDS if key in event})
    return {"key": cluster["key"], "count": len(cluster["task_ids"]), "events": events}


def _config(config_dir: Path) -> dict:
    files = [config_dir / "system_prompt.md", *sorted((config_dir / "skills").glob("*.md")),
             config_dir / "memory.jsonl"]
    return {path.relative_to(config_dir).as_posix(): path.read_text(encoding="utf-8")
            for path in files if path.is_file()}


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm thuộc split dev")
        if any(isinstance(item, dict) and item.get("split", "dev") != "dev" for item in cluster.get("evidence", [])):
            raise ValueError("Evidence của cụm phải thuộc split dev")
    count = max(0, min(MAX_CARDS, int(max_cards)))
    payload = {"split": "dev", "cards": [_card(cluster) for cluster in clusters[:count]],
               "config": _config(Path(config_dir))}
    return [{"role": "system", "content": SYSTEM_MESSAGE},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)}]


def _new_content(proposal: Proposal, before: str) -> str:
    if proposal.change_type in ("edit_prompt", "add_skill"):
        return proposal.content
    lines = [line for line in proposal.content.splitlines() if line.strip()]
    if not 1 <= len(lines) <= 5 or any(not isinstance(json.loads(line), dict) for line in lines):
        raise ValueError("Memory cần từ 1 đến 5 đối tượng JSON")
    prefix = before if not before or before.endswith("\n") else before + "\n"
    return prefix + "".join(line + "\n" for line in lines)


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    allowed = {"edit_prompt": proposal.target_file == "system_prompt.md",
               "add_memory": proposal.target_file == "memory.jsonl",
               "add_skill": bool(SKILL_PATH.fullmatch(proposal.target_file))}
    if not allowed.get(proposal.change_type):
        raise ValueError("change_type và target_file không khớp bề mặt được sửa")
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")
    if not proposal.content.strip():
        raise ValueError("Thay đổi rỗng")

    source = base_dir / proposal.target_file
    if proposal.change_type == "add_skill" and source.exists():
        raise ValueError(f"Skill đã tồn tại: {proposal.target_file}")
    before = source.read_bytes().decode("utf-8") if source.is_file() else ""
    after = _new_content(proposal, before)
    if after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
        raise ValueError("Thay đổi rỗng")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}-", dir=out_dir.parent))
    try:
        shutil.rmtree(staging)
        shutil.copytree(base_dir, staging, symlinks=True)
        (staging / proposal.target_file).write_bytes(after.encode("utf-8"))
        staging.rename(out_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
