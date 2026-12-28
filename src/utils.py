import re
import semver

from pathlib import Path
from typing import Optional

def clean_version(ver: str) -> str:
    return re.sub(r"^v", "", ver.strip())

def is_newer(latest_remote: str, local: str) -> bool:
    try:
        v_remote = semver.Version.parse(clean_version(latest_remote))
        v_local = semver.Version.parse(clean_version(local))
        return v_remote > v_local
    except semver.ParseError:
        # 非标准语义化版本，降级字符串比较
        return latest_remote > local


def get_project_root(start_path: Optional[Path] = None) -> Path:
    """
    自动查找项目根目录,判定标记：README.md > .git
    """
    if start_path is None:
        start_path = Path(__file__).resolve()

    for parent in start_path.parents:
        if (parent / "README.md").exists():
            return parent
        if (parent / ".git").is_dir():
            return parent

    raise FileNotFoundError("无法识别项目根目录，请确认存在 README.md 或 .git")

if __name__ == "__main__":
    root = get_project_root()
    print("项目根目录：", root)
    # 示例：拼接配置文件路径
    # config_path = root / "config.yaml"