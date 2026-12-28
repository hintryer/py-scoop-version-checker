import re
from typing import Optional, Tuple

import semver


_VERSION_PREFIX = re.compile(r"^[vV]+")
_BUILD_SUFFIX = re.compile(r"\+[^+]+$")


def clean_version(version: str) -> str:
    """清洗版本号首尾空白、常见 v 前缀和构建元数据。"""
    if not isinstance(version, str):
        return ""
    cleaned = _VERSION_PREFIX.sub("", version.strip())
    return _BUILD_SUFFIX.sub("", cleaned)


def parse_version(version: str) -> Optional[semver.Version]:
    cleaned = clean_version(version)
    try:
        return semver.Version.parse(cleaned)
    except (semver.ParseError, TypeError, ValueError):
        return None


def split_fallback_version(version: str) -> Tuple[tuple, bool]:
    """将非 SemVer 版本拆为数字/字符串片段，用于保守比较。"""
    cleaned = clean_version(version)
    pieces = re.split(r"([._+\-])", cleaned)
    normalized = []
    for piece in pieces:
        if piece in {".", "_", "+", "-"}:
            normalized.append(piece)
        elif piece.isdigit():
            normalized.append(int(piece))
        elif piece:
            normalized.append(piece.lower())
    return tuple(normalized), bool(normalized)


def is_newer(latest_remote: str, local: str) -> bool:
    remote = parse_version(latest_remote)
    local_version = parse_version(local)
    if remote is not None and local_version is not None:
        return remote > local_version

    remote_parts, remote_ok = split_fallback_version(latest_remote)
    local_parts, local_ok = split_fallback_version(local)
    if not remote_ok or not local_ok:
        return False

    for remote_part, local_part in zip(remote_parts, local_parts):
        if isinstance(remote_part, int) and isinstance(local_part, int):
            if remote_part != local_part:
                return remote_part > local_part
        else:
            remote_text = str(remote_part)
            local_text = str(local_part)
            if remote_text != local_text:
                return remote_text > local_text

    return len(remote_parts) > len(local_parts)
