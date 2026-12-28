# manifest_loader.py
from pathlib import Path
import json
import subprocess
import logging
from typing import Optional, Dict, Any, Iterable

logger = logging.getLogger(__name__)


class ScoopManifestLoader:
    def __init__(self, scoop_root: Optional[str] = None):
        """
        :param scoop_root: Scoop 根目录，默认使用用户目录下的 scoop
        """
        self.scoop_root = Path(scoop_root).expanduser() if scoop_root else Path.home() / "scoop"
        self.apps_dir = self.scoop_root / "apps"
        self._scoop_list_cache: Optional[Dict[str, str]] = None

    def load_manifest_file(self, manifest_path: Path) -> Optional[Dict[str, Any]]:
        """
        加载单个 manifest json 文件，返回解析后的 manifest
        返回 None 代表文件损坏/无法读取
        """
        manifest_path = Path(manifest_path)
        if not manifest_path.is_file():
            logger.warning("Manifest 文件不存在：%s", manifest_path)
            return None

        try:
            with manifest_path.open("r", encoding="utf-8") as file:
                manifest = json.load(file)
        except json.JSONDecodeError as error:
            logger.error("JSON 解析失败 %s: %s", manifest_path, error)
            return None
        except OSError as error:
            logger.error("读取文件异常 %s: %s", manifest_path, error)
            return None

        if not isinstance(manifest, dict):
            logger.warning("manifest 根节点不是对象：%s", manifest_path)
            return None
        if not isinstance(manifest.get("version"), str) or not manifest["version"].strip():
            logger.warning("manifest 缺少有效 version 字段：%s", manifest_path)
            return None
        return manifest

    def get_local_installed_versions(self) -> Dict[str, str]:
        """
        调用 scoop list --json，返回 {app_name: installed_version}
        优先使用这个，这是 Scoop 官方给出的真实安装版本
        """
        if self._scoop_list_cache is not None:
            return self._scoop_list_cache

        result: Dict[str, str] = {}
        try:
            proc = subprocess.run(
                ["scoop", "list", "--json"],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
            data = json.loads(proc.stdout)
            items = data if isinstance(data, list) else data.get("apps", [])
            if not isinstance(items, list):
                raise ValueError("scoop list --json 返回格式异常")
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                version = item.get("version")
                if isinstance(name, str) and isinstance(version, str):
                    result[name.casefold()] = version
        except FileNotFoundError:
            logger.warning("scoop 命令不在 PATH，无法读取本地安装版本")
        except (subprocess.SubprocessError, json.JSONDecodeError, ValueError) as error:
            logger.warning("scoop list --json 执行失败：%s", error)

        self._scoop_list_cache = result
        return result

    def get_local_version_for_app(self, app_name: str, manifest_version: str) -> str:
        """
        获取软件本地版本：优先 scoop list 结果，fallback 为 manifest 内 version
        """
        installed = self.get_local_installed_versions()
        return installed.get(app_name.casefold(), manifest_version)

    def scan_bucket(self, bucket_dir: Path) -> list[Dict[str, Any]]:
        """
        扫描一个 bucket 目录，遍历所有 *.json manifest
        返回列表，每一项：
        {
            "app_name": "git",
            "bucket": "main",
            "manifest_path": "...",
            "manifest": {...原始scoop manifest...},
            "local_version": "本地安装版本",
            "has_autoupdate": bool
        }
        """
        bucket_dir = Path(bucket_dir)
        if not bucket_dir.is_dir():
            logger.error("bucket 目录不存在：%s", bucket_dir)
            return []

        items: list[Dict[str, Any]] = []
        for manifest_path in sorted(bucket_dir.glob("*.json"), key=lambda path: path.name.casefold()):
            manifest = self.load_manifest_file(manifest_path)
            if manifest is None:
                continue

            app_name = manifest_path.stem
            manifest_version = manifest["version"]
            items.append({
                "app_name": app_name,
                "bucket": bucket_dir.name,
                "manifest_path": str(manifest_path.resolve()),
                "manifest": manifest,
                "manifest_version": manifest_version,
                "local_version": self.get_local_version_for_app(app_name, manifest_version),
                "has_checkver": "checkver" in manifest,
                "has_autoupdate": "autoupdate" in manifest,
            })
        return items


# 简单测试入口
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    loader = ScoopManifestLoader()
    buckets_root = Path.home() / "scoop" / "buckets"
    apps = loader.scan_buckets(buckets_root)
    for app in apps[:10]:
        print(f"{app['app_name']:20} local: {app['local_version']:10} autoupdate: {app['has_autoupdate']}")
