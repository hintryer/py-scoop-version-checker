from typing import Any, Dict, Iterable, Mapping, Sequence

def render_autoupdate(
    autoupdate: Mapping[str, Any],
    version: str,
    matches: Sequence[str] = (),
) -> Dict[str, Any]:
    """渲染检测结果，不修改或写回原始 manifest。"""
    context: Dict[str, str] = {"$version": version}
    for index, match in enumerate(matches, start=1):
        context[f"$match{index}"] = str(match)

    def render_value(value: Any) -> Any:
        if isinstance(value, str):
            rendered = value
            for token, replacement in context.items():
                rendered = rendered.replace(token, replacement)
            return rendered
        if isinstance(value, dict):
            return {key: render_value(child) for key, child in value.items()}
        if isinstance(value, list):
            return [render_value(child) for child in value]
        return value

    return render_value(dict(autoupdate))


def find_github_repo(manifest: Mapping[str, Any]) -> str | None:
    checkver = manifest.get("checkver")
    candidates: Iterable[Any] = (
        checkver.get("github") if isinstance(checkver, dict) else None,
        manifest.get("homepage"),
    )
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        normalized = candidate.rstrip("/").lower()
        marker = "github.com/"
        if marker in normalized:
            suffix = normalized.split(marker, 1)[1]
            parts = suffix.strip("/").split("/")
            if len(parts) >= 2:
                return f"{parts[0]}/{parts[1]}"
    return None
