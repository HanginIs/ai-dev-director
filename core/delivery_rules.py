"""Optional delivery limits from Director-owned configuration only."""
from fnmatch import fnmatchcase
from pathlib import Path
from unicodedata import normalize


def rules_for(config, project):
    rules = {}
    for key, section in (config.get("projects") or {}).items():
        if not isinstance(section, dict) or "delivery" not in section:
            continue
        if Path(key).resolve() != Path(project).resolve():
            continue
        value = section["delivery"]
        if not isinstance(value, dict) or rules.keys() & value.keys():
            return {"invalid": True}
        rules.update(value)
    for key, value in rules.items():
        if key in ("max_lines", "max_files"):
            valid = type(value) is int and value > 0
        elif key in ("manual_only", "require_tests"):
            valid = type(value) is bool
        elif key == "protected_paths":
            valid = isinstance(value, list) and all(
                isinstance(s, str) and s.strip() and s.strip() == s and not s.startswith(("/", "./"))
                and ".." not in Path(s).parts and "\\" not in s for s in value)
        else:
            valid = False
        if not valid:
            return {"invalid": True}
    return rules


def tests_passed(evidence):
    test = (evidence or {}).get("test") or {}
    return test.get("executed") is True and test.get("passed") is True


def _key(s):
    return normalize("NFC", s).casefold()


def violations(rules, root, manifest, evidence, human, delta):
    if not rules:
        return []
    if rules.get("invalid"):
        return ["프로젝트 delivery 설정 오류"]
    problems = []
    if not human and rules.get("manual_only"):
        problems.append("이 프로젝트는 직접 반영만 허용합니다.")
    if rules.get("require_tests") and not tests_passed(evidence):
        problems.append("통과한 테스트 실행 기록이 필요합니다.")
    if "max_files" in rules and len(manifest) > rules["max_files"]:
        problems.append(f"파일 한도 초과 ({len(manifest)}/{rules['max_files']})")
    lines = 0
    for entry in manifest:
        rel = entry["path"]
        for pattern in rules.get("protected_paths", []):
            key = _key(pattern.rstrip("/"))
            if fnmatchcase(_key(rel), key) or _key(rel).startswith(key + "/"):
                problems.append(f"보호 경로 · {rel}")
                break
        if "max_lines" in rules:
            try:
                src = entry.get("source")
                if not src:
                    raise ValueError()
                lines += sum(delta(Path(root) / rel, Path(src), strict=True))
            except (OSError, ValueError):
                problems.append(f"변경 줄 수 계산 불가 · {rel}")
    if "max_lines" in rules and lines > rules["max_lines"]:
        problems.append(f"변경 줄 한도 초과 ({lines}/{rules['max_lines']})")
    return problems
