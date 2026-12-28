# manifest_loader.py
from pathlib import Path
import json
import subprocess
import logging
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class ScoopManifestLoader:
    def __init__(self, scoop_root: Optional[str] = None):
        """
        :param scoop_root: scoop 根目录，默认自动识别（%USERPROFILE%\scoop）
        """
        if scoop_root:
            self.scoop_root = Path(scoop_root)
        else:
            # Windows 默认 scoop 路径
            self.scoop_root = Path.home() / "scoop"
        self.apps_dir = self.scoop_root / "apps"
        self._scoop_list_cache: Optional[Dict[str, str]] = None

    def load_manifest_file(self, manifest_path: Path) -> Optional[Dict[str, Any]]:
        """
        加载单个 manifest json 文件，返回解析后的 manifest
        返回 None 代表文件损坏/无法读取
        """
        if not manifest_path.exists():
            logger.warning(f"Manifest 文件不存在：{manifest_path}")
            return None
        try:
            with manifest_path.open("r", encoding="utf-8") as f:
                manifest = json.load(f)
        except json.JSONDecodeError as e:
            logger.error(f"JSON 解析失败 {manifest_path}: {e}")
            return None
        except Exception as e:
            logger.error(f"读取文件异常 {manifest_path}: {e}")
            return None

        # 基础校验：必须要有 version
        if "version" not in manifest:
            logger.warning(f"manifest {manifest_path} 缺少 version 字段")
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
                check=True
            )
            data = json.loads(proc.stdout)
            for item in data:
                name = item.get("name")
                ver = item.get("version")
                if name and ver:
                    result[name] = ver
        except FileNotFoundError:
            logger.warning("scoop 命令不在 PATH，无法执行 scoop list")
        except Exception as e:
            logger.warning(f"scoop list --json 执行失败：{e}")

        self._scoop_list_cache = result
        return result

    def get_local_version_for_app(self, app_name: str, manifest_ver: str) -> str:
        """
        获取软件本地版本：优先 scoop list 结果，fallback 为 manifest 内 version
        """
        installed_map = self.get_local_installed_versions()
        if app_name in installed_map:
            return installed_map[app_name]
        return manifest_ver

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
        if not bucket_dir.exists() or not bucket_dir.is_dir():
            logger.error(f"bucket 目录不存在：{bucket_dir}")
            return []

        bucket_name = bucket_dir.name
        manifest_items = []
        for json_file in bucket_dir.glob("*.json"):
            manifest = self.load_manifest_file(json_file)
            if manifest is None:
                continue

            app_name = json_file.stem
            manifest_ver = manifest.get("version", "")
            local_ver = self.get_local_version_for_app(app_name, manifest_ver)
            has_autoupdate = "autoupdate" in manifest

            manifest_items.append({
                "app_name": app_name,
                "bucket": bucket_name,
                "manifest_path": str(json_file.resolve()),
                "manifest": manifest,
                "local_version": local_ver,
                "has_autoupdate": has_autoupdate
            })
        return manifest_items

    def scan_buckets(self, buckets_root: Path) -> list[Dict[str, Any]]:
        """
        扫描 buckets 根目录下全部 bucket 子文件夹
        buckets_root 示例： ~/scoop/buckets
        """
        all_items = []
        for bucket_dir in buckets_root.iterdir():
            if bucket_dir.is_dir():
                items = self.scan_bucket(bucket_dir)
                all_items.extend(items)
        return all_items


# 简单测试入口
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    loader = ScoopManifestLoader()
    buckets_root = Path.home() / "scoop" / "buckets"
    apps = loader.scan_buckets(buckets_root)
    for app in apps[:10]:
        print(f"{app['app_name']:20} local: {app['local_version']:10} autoupdate: {app['has_autoupdate']}")
