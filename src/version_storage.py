import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List

def split_version_parts(v: str):
    parts = re.split(r"([.-+])", v.strip())
    out = []
    for p in parts:
        if p in ".-+":
            out.append(p)
            continue
        try:
            out.append(int(p))
        except ValueError:
            out.append(p)
    return out

def version_gt(a: str, b: str) -> bool:
    """Return True if a > b, Scoop style."""
    pa = split_version_parts(a)
    pb = split_version_parts(b)
    for i in range(max(len(pa), len(pb))):
        ca = pa[i] if i < len(pa) else ""
        cb = pb[i] if i < len(pb) else ""
        if isinstance(ca, int) and isinstance(cb, int):
            if ca > cb:
                return True
            if ca < cb:
                return False
        else:
            if str(ca) > str(cb):
                return True
            if str(ca) < str(cb):
                return False
    return False

class VersionStorage:
    def __init__(self, state_file: Path, history_file: Path):
        self.state_file = Path(state_file)
        self.history_file = Path(history_file)

    @staticmethod
    def _load(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            with path.open("r", encoding="utf-8") as file:
                return json.load(file)
        except (json.JSONDecodeError, OSError) as error:
            backup = path.with_suffix(path.suffix + ".corrupt")
            try:
                shutil.copy2(path, backup)
            except OSError:
                pass
            print(f"警告：无法读取 {path}，已备份损坏文件：{error}")
            return default

    def load_state(self) -> Dict[str, Dict[str, Any]]:
        state = self._load(self.state_file, {})
        return state if isinstance(state, dict) else {}

    def load_history(self) -> List[Dict[str, Any]]:
        history = self._load(self.history_file, [])
        return history if isinstance(history, list) else []

    @staticmethod
    def _atomic_write(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        with temp.open("w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
            file.flush()
        temp.replace(path)

    def save_state(self, state: Dict[str, Dict[str, Any]]) -> None:
        self._atomic_write(self.state_file, state)

    def append_history(self, events: Iterable[Dict[str, Any]]) -> None:
        history = self.load_history()
        history.extend(events)
        self._atomic_write(self.history_file, history)
