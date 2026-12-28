import json
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests


@dataclass
class CheckVerResult:
    version: Optional[str] = None
    matches: List[str] = None
    source: str = "unknown"
    error: Optional[str] = None

    def __post_init__(self) -> None:
        if self.matches is None:
            self.matches = []


class HttpClient:
    def __init__(
        self,
        timeout: float = 15,
        retries: int = 2,
        github_tokens: Optional[List[str]] = None,
        user_agent: str = "py-scoop-version-checker/1.0",
    ):
        self.timeout = timeout
        self.retries = max(0, retries)
        self.github_tokens = github_tokens or []
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})

    def get(self, url: str, github_api: bool = False) -> requests.Response:
        headers = {}
        if github_api and self.github_tokens:
            headers["Authorization"] = f"Bearer {self.github_tokens[0]}"

        last_error: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                response = self.session.get(url, headers=headers, timeout=self.timeout)
                response.raise_for_status()
                return response
            except requests.RequestException as error:
                last_error = error
                if attempt < self.retries:
                    time.sleep(min(2 ** attempt, 4))
        raise last_error or RuntimeError("HTTP 请求失败")


def _github_repo(value: str) -> Optional[str]:
    value = value.strip().rstrip("/")
    marker = "github.com/"
    if marker in value.lower():
        value = value.lower().split(marker, 1)[1]
    parts = value.split("/")
    if len(parts) == 2 and all(parts):
        return f"{parts[0]}/{parts[1]}"
    return None


def _findall(pattern: str, text: str) -> List[str]:
    found = re.findall(pattern, text)
    normalized: List[str] = []
    for item in found:
        if isinstance(item, tuple):
            normalized.append(item[0] if item and item[0] else "".join(str(part) for part in item))
        else:
            normalized.append(str(item))
    return [item for item in normalized if item]


def _extract_jsonpath(expression: str, payload: Any) -> List[str]:
    try:
        from jsonpath_ng import parse

        matches = parse(expression).find(payload)
        return [str(match.value) for match in matches]
    except Exception:
        raise ValueError("JSONPath 解析失败或未找到有效值")


def run_checkver(
    manifest: Dict[str, Any],
    http: HttpClient,
    forced_version: Optional[str] = None,
) -> CheckVerResult:
    if forced_version:
        return CheckVerResult(version=forced_version, matches=[], source="forced")

    checkver = manifest.get("checkver")
    if checkver is None:
        return CheckVerResult(error="manifest 缺少 checkver")

    try:
        if isinstance(checkver, str):
            if checkver.strip().casefold() == "github":
                repo = _github_repo(manifest.get("homepage", ""))
                if not repo:
                    return CheckVerResult(error="无法从 homepage 推断 GitHub 仓库")
                return _check_github(repo, http, None)

            homepage = manifest.get("homepage")
            if not homepage:
                return CheckVerResult(error="字符串 checkver 缺少 homepage")
            response = http.get(homepage)
            matches = _findall(checkver, response.text)
            if not matches:
                return CheckVerResult(error="正则未匹配到版本")
            return CheckVerResult(version=matches[0], matches=matches, source="regex")

        if not isinstance(checkver, dict):
            return CheckVerResult(error="checkver 类型不受支持")

        github = checkver.get("github")
        if github:
            repo = _github_repo(str(github))
            if not repo:
                return CheckVerResult(error="GitHub 仓库格式无效")
            return _check_github(repo, http, checkver)

        url = checkver.get("url")
        if not url:
            return CheckVerResult(error="checkver 缺少 github 或 url")

        response = http.get(url)
        reverse = bool(checkver.get("reverse", False))
        jsonpath_expression = checkver.get("jp") or checkver.get("jsonpath")
        xpath_expression = checkver.get("xpath")
        regex = checkver.get("re") or checkver.get("regex")

        matches: List[str] = []
        if jsonpath_expression:
            payload = response.json()
            matches = _extract_jsonpath(str(jsonpath_expression), payload)
        elif xpath_expression:
            try:
                from lxml import etree

                tree = etree.HTML(response.text)
                matches = [str(node) for node in tree.xpath(str(xpath_expression))]
            except Exception as error:
                raise ValueError(f"XPath 解析失败：{error}")
        elif regex:
            matches = _findall(str(regex), response.text)
        else:
            return CheckVerResult(error="url checkver 缺少 regex、jsonpath 或 xpath")

        if reverse:
            matches.reverse()
        if not matches:
            return CheckVerResult(error="未从上游响应提取到版本")

        raw_version = matches[0]
        raw_version = _apply_replace(checkver.get("replace"), raw_version, matches)
        return CheckVerResult(version=raw_version, matches=matches, source="url")
    except requests.RequestException as error:
        return CheckVerResult(error=f"网络请求失败：{error}")
    except json.JSONDecodeError:
        return CheckVerResult(error="上游返回了无效 JSON")
    except (ValueError, re.error) as error:
        return CheckVerResult(error=str(error))


def _check_github(
    repo: str,
    http: HttpClient,
    checkver: Optional[Dict[str, Any]],
) -> CheckVerResult:
    response = http.get(
        f"https://api.github.com/repos/{repo}/releases?per_page=100",
        github_api=True,
    )
    releases = response.json()
    if not isinstance(releases, list):
        return CheckVerResult(error="GitHub Releases 响应格式无效")

    stable = bool(checkver and checkver.get("stable", False))
    regex = checkver.get("regex") or checkver.get("re") if checkver else None
    tags: List[str] = []
    for release in releases:
        if stable and release.get("prerelease", False):
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        if regex:
            extracted = _findall(str(regex), tag)
            tags.extend(extracted)
        else:
            tags.append(tag)

    if checkver and checkver.get("reverse", False):
        tags.reverse()
    if not tags:
        return CheckVerResult(error="GitHub 未找到可用版本")

    raw_version = _apply_replace(checkver.get("replace") if checkver else None, tags[0], tags)
    return CheckVerResult(version=raw_version, matches=tags, source="github")


def _apply_replace(replace: Any, raw_version: str, matches: List[str]) -> str:
    if not isinstance(replace, str):
        return raw_version
    rendered = replace.replace("$version", raw_version).replace("${version}", raw_version)
    for index, match in enumerate(matches, start=1):
        rendered = rendered.replace(f"$match{index}", str(match))
        rendered = rendered.replace(f"${{match{index}}}", str(match))
    return rendered
