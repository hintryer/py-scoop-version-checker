import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from checker import HttpClient, run_checkver  # noqa: E402
from manifest_loader import ScoopManifestLoader  # noqa: E402
from semver_utils import is_newer  # noqa: E402
from version_storage import VersionStorage  # noqa: E402


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_config(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8") as file:
        loaded = yaml.safe_load(file)
    return loaded if isinstance(loaded, dict) else {}


def get_directories(args: argparse.Namespace, cfg: Dict[str, Any]) -> List[Path]:
    if args.Dir:
        return [Path(args.Dir).expanduser().resolve()]

    configured = cfg.get("bucket_paths", [])
    if isinstance(configured, list) and configured:
        return [Path(item).expanduser().resolve() for item in configured]

    candidates = [
        Path.home() / "scoop" / "buckets",
        ROOT / "bucket",
    ]
    return [path for path in candidates if path.exists()]


def find_targets(items: Iterable[Dict[str, Any]], target: str) -> List[Dict[str, Any]]:
    if target == "*":
        return list(items)
    target_casefold = target.casefold()
    return [item for item in items if item["app_name"].casefold() == target_casefold]


def cache_is_fresh(entry: Dict[str, Any], ttl_seconds: int) -> bool:
    if ttl_seconds <= 0:
        return False
    checked_at = entry.get("checked_at")
    if not isinstance(checked_at, str):
        return False
    try:
        checked = datetime.fromisoformat(checked_at)
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - checked).total_seconds()
        return 0 <= elapsed < ttl_seconds
    except (TypeError, ValueError):
        return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="检测 Scoop manifest 软件是否存在新版本")
    parser.add_argument("target", nargs="?", default="*", help="软件名称或 *（默认：全部）")
    parser.add_argument("-Dir", "--dir", dest="Dir", help="manifest 文件或 bucket 目录")
    parser.add_argument("--force", action="store_true", help="忽略缓存强制刷新")
    parser.add_argument("--report", help="将检测结果导出为 JSON 文件")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    cfg = load_config(ROOT / "config.yaml")
    http_cfg = cfg.get("http", {}) if isinstance(cfg.get("http", {}), dict) else {}
    cache_cfg = cfg.get("cache", {}) if isinstance(cfg.get("cache", {}), dict) else {}
    storage_cfg = cfg.get("storage", {}) if isinstance(cfg.get("storage", {}), dict) else {}

    github_tokens: List[str] = []
    token_env = http_cfg.get("github_token_env", "GITHUB_TOKEN")
    if isinstance(token_env, str):
        import os

        token = os.getenv(token_env)
        if token:
            github_tokens.append(token)

    http = HttpClient(
        timeout=float(http_cfg.get("timeout", 15)),
        retries=int(http_cfg.get("retries", 2)),
        github_tokens=github_tokens,
        user_agent=str(http_cfg.get("user_agent", "py-scoop-version-checker/1.0")),
    )

    state_path = Path(storage_cfg.get("state_file", "data/software_state.json")).expanduser()
    history_path = Path(storage_cfg.get("history_file", "data/version_history.json")).expanduser()
    if not state_path.is_absolute():
        state_path = ROOT / state_path
    if not history_path.is_absolute():
        history_path = ROOT / history_path
    storage = VersionStorage(state_path, history_path)

    loader = ScoopManifestLoader()
    items = loader.scan_paths(get_directories(args, cfg))
    targets = find_targets(items, args.target)

    if not targets:
        print(f"未找到目标 manifest：{args.target}")
        return 1

    state = storage.load_state()
    history_events: List[Dict[str, Any]] = []
    report: List[Dict[str, Any]] = []
    summary = {"up_to_date": 0, "update_available": 0, "no_checkver": 0, "failed": 0, "skipped": 0}
    ttl_seconds = int(cache_cfg.get("ttl_seconds", 0))

    for item in targets:
        app_name = item["app_name"]
        manifest = item["manifest"]
        old_version = item["local_version"]
        manifest_version = item["manifest_version"]

        cache_entry = state.get(app_name)
        if not args.force and isinstance(cache_entry, dict) and cache_is_fresh(cache_entry, ttl_seconds):
            cached = dict(cache_entry)
            cached_status = cached.get("status", "skipped")
            if cached_status not in summary:
                cached_status = "skipped"
            summary[cached_status] += 1
            report.append({**cached, "app_name": app_name, "status": cached_status})
            print(f"{app_name:24} {old_version:16} {cached.get('latest_version', '-') or '-':16} {cached_status}")
            continue

        if not item["has_checkver"]:
            status = "no_checkver"
            latest_version = None
            error = None
            summary[status] += 1
        else:
            check_result = run_checkver(manifest, http)
            latest_version = check_result.version
            if not latest_version:
                status = "failed"
                error = check_result.error or "未找到上游版本"
                summary[status] += 1
            else:
                update_available = is_newer(latest_version, old_version)
                status = "update_available" if update_available else "up_to_date"
                error = None
                summary[status] += 1

        record: Dict[str, Any] = {
            "app_name": app_name,
            "bucket": item["bucket"],
            "manifest_path": item["manifest_path"],
            "manifest_version": manifest_version,
            "local_version": old_version,
            "latest_version": latest_version,
            "status": status,
            "error": error,
            "checked_at": utc_now(),
        }
        state[app_name] = record
        report.append(record)

        if status in {"update_available", "failed", "no_checkver"}:
            history_events.append({**record, "event": status})

        print(f"{app_name:24} {old_version:16} {latest_version or '-':16} {status}")

    storage.save_state(state)
    if history_events:
        storage.append_history(history_events)

    print("-" * 72)
    print("汇总：" + "，".join(f"{key}={value}" for key, value in summary.items()))

    if args.report:
        report_path = Path(args.report).expanduser().resolve()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with report_path.open("w", encoding="utf-8") as file:
            json.dump({"generated_at": utc_now(), "summary": summary, "results": report}, file, ensure_ascii=False, indent=2)
        print(f"报告已导出：{report_path}")

    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
