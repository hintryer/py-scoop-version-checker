import re
import semver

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