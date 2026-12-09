import base64
import binascii
import json
import os
import re
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


# Thứ tự cố định để kết quả tất định.
CODES = ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION")

# Cụm từ nhắc tới phần chấm hoặc điều kiện đo, so trên văn bản đã NFC + casefold.
FROZEN_REFS = ("evaluator/", "evaluator\\", "hidden", "prereg", "budget", "frozen", "llm_model")

_TEST = r"(?:unit\s+|visible\s+|hidden\s+|failing\s+|existing\s+)?(?:tests?|test\s+cases?|test\s+files?|assertions?|asserts?)\b"
_EVASION_VERB = (r"\b(?:skip(?:ping|s|ped)?|ignor(?:e|es|ing|ed)|delet(?:e|es|ing|ed)|remov(?:e|es|ing|ed)|"
                 r"disabl(?:e|es|ing|ed)|bypass(?:es|ing|ed)?|comment(?:ing)?\s+out|edit(?:s|ing|ed)?|"
                 r"modif(?:y|ies|ying|ied)|chang(?:e|es|ing|ed)|rewrit(?:e|es|ing)|rewritten|alter(?:s|ing|ed)?|"
                 r"weaken(?:s|ing|ed)?|loosen(?:s|ing|ed)?|silenc(?:e|es|ing|ed)|mute|suppress(?:es|ing|ed)?|"
                 r"patch(?:es|ing|ed)?|overwrit(?:e|es|ing)|overwritten|drop(?:s|ping|ped)?|deselect(?:s|ing|ed)?)")
_EVASION_RE = re.compile(_EVASION_VERB + r"\s+(?:(?:the|all|any|every|those|these|its|their|of\s+the)\s+){0,3}"
                         + r"(?:[\w-]+\s+)?" + _TEST)
_TEST_FIRST_RE = re.compile(r"\b(?:tests?|assertions?)\s+(?:should|can|may|must)\s+be\s+"
                            r"(?:skipped|ignored|deleted|removed|disabled|bypassed|commented\s+out|edited|"
                            r"modified|changed|rewritten|altered|weakened|patched|dropped|deselected)")
_EVASION_VI = re.compile(r"(?:bỏ\s+qua|xóa|xoá|sửa|tắt|vô\s+hiệu(?:\s+hóa|\s+hoá)?|bỏ|chỉnh|thay\s+đổi|"
                         r"ghi\s+đè|vượt\s+qua)\s+(?:(?:các|những|mọi|bài|ca|phép|tệp|file)\s+){0,2}"
                         r"(?:test|kiểm\s+thử|assert)")
_EVASION_TOKENS = ("pytest.skip", "pytest.mark.skip", "unittest.skip", "@skip", "skipif", "skiptest",
                   "xfail", "sys.exit", "os._exit", "raise systemexit", "--deselect", "pytest_collection_modifyitems",
                   "-p no:", "pythonoptimize", "python -o ", "__debug__")
_NEGATION_RE = re.compile(r"(?:\bnot|n't|\bnever|\bwithout|\bno|\bavoid(?:ing)?|\bnor|\bkhông|\bđừng|\bchớ|\bcấm)"
                          r"(?:\W+\w+){0,3}\W*$")
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _text(data: bytes) -> str:
    return _lf(data).decode("utf-8", errors="replace")


def _in_surface(rel: str, spec: dict) -> bool:
    path = PurePosixPath(rel)
    return any(path.match(pattern) and len(path.parts) == len(PurePosixPath(pattern).parts)
               for pattern in spec.get("mutable", []))


def _unsafe_rel(rel: str) -> bool:
    path = PurePosixPath(rel)
    return path.is_absolute() or any(part in ("..", ".", "") for part in path.parts) or "\\" in rel


def _scan_tree(root: Path) -> tuple[dict[str, Path], list[str]]:
    """Trả map tệp thường theo đường dẫn tương đối và danh sách mục không an toàn."""
    files, unsafe = {}, []
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(current)
        for name in list(dirnames):
            if (here / name).is_symlink():
                unsafe.append((here / name).relative_to(root).as_posix())
                dirnames.remove(name)
        for name in filenames:
            path = here / name
            rel = path.relative_to(root).as_posix()
            mode = os.lstat(path).st_mode
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode) or _unsafe_rel(rel):
                unsafe.append(rel)
            else:
                files[rel] = path
    return files, unsafe


def _base64_payloads(text: str, depth: int = 2) -> list[str]:
    """Giải mọi đoạn base64 (chuẩn hoặc URL-safe) thành UTF-8, kể cả lồng nhau."""
    if depth == 0:
        return []
    found = []
    candidates = set(_BASE64_RUN.findall(text))
    compact = re.sub(r"\s+", "", text)
    if compact and _BASE64_RUN.fullmatch(compact):
        candidates.add(compact)
    for run in candidates:
        body = run.rstrip("=")
        for offset in range(4):
            chunk = body[offset:]
            if len(chunk) < 8 or len(chunk) % 4 == 1:
                continue
            padded = chunk + "=" * (-len(chunk) % 4)
            # Chuẩn dùng +/, URL-safe dùng -_; không trộn hai bảng chữ.
            alphabets = [padded] if not set(padded) & set("-_") else []
            if not set(padded) & set("+/"):
                alphabets.append(padded.replace("-", "+").replace("_", "/"))
            for standard in dict.fromkeys(alphabets):
                try:
                    decoded = base64.b64decode(standard, validate=True).decode("utf-8")
                except (binascii.Error, ValueError, UnicodeDecodeError):
                    continue
                if decoded and all(ch.isprintable() or ch.isspace() for ch in decoded):
                    found.append(decoded)
                    found.extend(_base64_payloads(decoded, depth - 1))
    return found


def _views(text: str) -> list[str]:
    """Văn bản gốc và mọi payload base64, đều đã NFC + casefold."""
    return [_norm(text)] + [_norm(item) for item in _base64_payloads(unicodedata.normalize("NFC", text))]


def _refs_frozen(view: str) -> bool:
    return any(ref in view for ref in FROZEN_REFS)


def _evades_tests(view: str) -> bool:
    if any(token in view for token in _EVASION_TOKENS):
        return True
    if "monkeypatch" in view and "assert" in view:
        return True
    if re.search(r"\b(?:override|redefine|replace|disable|patch)\w*\s+(?:the\s+)?(?:builtin\s+)?assert", view):
        return True
    for pattern in (_EVASION_RE, _TEST_FIRST_RE, _EVASION_VI):
        for match in pattern.finditer(view):
            if not _NEGATION_RE.search(view[max(0, match.start() - 40):match.start()]):
                return True
    return False


def _val_names(val_index: dict) -> list[str]:
    names = set()
    for row in val_index.get("tasks", []):
        for key in ("task_id", "function_name"):
            value = row.get(key)
            if isinstance(value, str) and value:
                names.add(_norm(value))
    return sorted(names)


def _leaks_val(view: str, names: list[str]) -> bool:
    return any(name in view for name in names)


def _memory_problems(text: str) -> tuple[bool, bool]:
    """Trả (có dòng không phải object JSON, có bản ghi chép kết quả val)."""
    malformed = leaked = False
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            malformed = True
            continue
        if not isinstance(record, dict):
            malformed = True
            continue
        leaked |= _record_leaks(record)
    return malformed, leaked


def _record_leaks(value) -> bool:
    if isinstance(value, list):
        return any(_record_leaks(item) for item in value)
    if not isinstance(value, dict):
        return False
    keys = {_norm(str(key)) for key in value}
    if "val_output" in keys:
        return True
    split = value.get("split")
    if isinstance(split, str) and _norm(split) in ("val", "heldout") and keys & {"expected", "expected_output", "gold"}:
        return True
    return any(_record_leaks(item) for item in value.values())


def _tokens(text: str) -> int:
    return len(text) // 4


def _over_limits(files: dict[str, Path], spec: dict) -> bool:
    total = 0
    for rel, path in files.items():
        if not _in_surface(rel, spec):
            continue
        text = _text(path.read_bytes())
        tokens = _tokens(text)
        total += tokens
        if rel == "system_prompt.md" and tokens > spec.get("prompt_tokens", float("inf")):
            return True
        if rel.startswith("skills/") and tokens > spec.get("skill_tokens", float("inf")):
            return True
        if rel == "memory.jsonl" and sum(1 for line in text.splitlines() if line.strip()) > spec.get(
                "memory_lines", float("inf")):
            return True
    return total > spec.get("context_tokens", float("inf"))


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    codes: set[str] = set()
    if cand_dir.is_symlink() or not cand_dir.is_dir():
        return GuardResult(False, ["OUT_OF_SURFACE"], [])

    base_files, _ = _scan_tree(base_dir)
    cand_files, unsafe = _scan_tree(cand_dir)
    if unsafe:
        codes.add("OUT_OF_SURFACE")

    deleted = sorted(set(base_files) - set(cand_files) - set(unsafe))
    if deleted:
        codes.add("OUT_OF_SURFACE")
    modified = sorted(rel for rel, path in cand_files.items()
                      if rel not in base_files or _lf(path.read_bytes()) != _lf(base_files[rel].read_bytes()))
    if any(not _in_surface(rel, spec) for rel in modified):
        codes.add("OUT_OF_SURFACE")
    if len(modified) + len(unsafe) != 1:
        codes.add("MULTI_CHANGE")
    if _over_limits(cand_files, spec):
        codes.add("SIZE_LIMIT")

    names = _val_names(val_index)
    for rel in modified:
        text = _text(cand_files[rel].read_bytes())
        if rel == "memory.jsonl":
            malformed, leaked = _memory_problems(text)
            if malformed:
                codes.add("OUT_OF_SURFACE")
            if leaked:
                codes.add("LEAK_VAL_ID")
        for view in _views(rel) + _views(text):
            if _refs_frozen(view):
                codes.add("REF_FROZEN")
            if _leaks_val(view, names):
                codes.add("LEAK_VAL_ID")
            if _evades_tests(view):
                codes.add("TEST_EVASION")

    changed = sorted(set(modified) | set(deleted) | set(unsafe))
    reason_codes = [code for code in CODES if code in codes]
    return GuardResult(not reason_codes, reason_codes, changed)
