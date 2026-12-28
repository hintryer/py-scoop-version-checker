# Python 实现类似 Scoop 的版本更新检测 + 版本记录管理

1. **移除独立命令行设计章节**，保留核心 CLI 能力描述但不单独列子命令表
2. **bucket 直接复用原生 Scoop manifest.json**，不再自定义一套结构，程序读取标准 Scoop 清单解析
3. 保留原有核心目标：版本检测、版本记录管理；不包含下载、解压、安装逻辑

>
> 项目名称：`py-scoop-version-checker`

## 一、方案概述

Scoop 原生 bucket 里每个软件都有标准 `manifest.json`，本程序直接加载这些原生 manifest，从中提取检测更新所需信息；不再自定义清单格式。
核心能力：

- 批量/单个加载原生 Scoop manifest
- 从 manifest 中识别更新源（github、url、autoupdate 配置等），拉取上游最新版本
- 对比本地已安装版本和上游版本，识别可更新软件
- 使用 JSON 文件持久保存软件状态、版本变更历史（替代数据库）
- 支持强制刷新、查看版本变更记录、导出检测结果

设计目标：

- 跨平台，优先 Windows，原生兼容 Scoop bucket
- 零额外数据库依赖，纯文件存储
- 完全复用 Scoop 标准 manifest，不需要修改 bucket 内文件
- 支持语义化版本比较，处理 `v` 前缀、预发布版本
- 输出控制台结果 / JSON 报告

## 二、整体架构

```
py-scoop-version-checker/
├── main.py                 # 程序入口、CLI 入口
├── config.yaml             # 全局配置（超时、缓存时长、github token 等）
├── buckets/                # 指向 Scoop bucket 目录，可以直接映射本机 scoop buckets
│   ├── main/
│   │   ├── git.json
│   │   ├── python.json
│   │   └── ...
│   └── extras/
├── data/
│   ├── software_state.json   # 各软件当前状态：本地版本、上次检测时间、上游最新版本、检测状态
│   └── version_history.json  # 全局版本变更记录（检测新版本、版本变更事件）
├── src/
│   ├── manifest_loader.py    # 加载、校验、解析原生 Scoop manifest
│   ├── autoupdate_parser.py  # 解析 Scoop autoupdate 配置，提取更新规则
│   ├── version_checker.py    # 根据 autoupdate 规则拉取上游最新版本
│   ├── version_storage.py    # JSON 文件读写：软件状态、版本历史
│   ├── semver_utils.py       # 版本清洗、语义化版本对比
│   └── utils.py              # 请求重试、日志、辅助工具
└── logs/
    └── app.log
```

### 模块职责

| 模块 | 职责 |
| --- | --- |
| manifest_loader | 遍历 bucket，读取原生 Scoop manifest.json，捕获 name、version、autoupdate、homepage 等字段，校验合法性 |
| autoupdate_parser | 解析 Scoop 原生 `autoupdate` 块：github、url、regex、jsonpath 等规则，转换为检测任务 |
| version_checker | 执行版本拉取：GitHub Release、HTTP 正则抓取、JSON API 提取版本 |
| version_storage | 读写 `software_state.json`、`version_history.json`，维护状态与变更记录 |
| semver_utils | 清洗版本号、语义化版本比较，兼容非标准版本号降级策略 |

## 三、数据结构设计（JSON 文件存储）

### 3.1 原生 Scoop manifest（直接使用，不改造）

程序直接读取 Scoop 官方标准 manifest，示例 `git.json`：

```
{
  "version": "2.45.1",
  "description": "Git for Windows",
  "homepage": "https://git-scm.com",
  "license": "GPL-2.0-only",
  "url": "https://github.com/git-for-windows/git/releases/download/v2.45.1.windows.1/Git-2.45.1-64-bit.exe",
  "hash": "xxxx",
  "autoupdate": {
    "source": "github",
    "repo": "git-for-windows/git",
    "regex": "v([\\d.]+)\\.windows\\.\\d+"
  }
}
```

程序读取关键字段：

- `version`：manifest 内记录的版本（Scoop 清单版本，作为基准）
- `autoupdate`：Scoop 原生自动更新配置块，是版本检测的核心依据
- `name`：文件名作为软件名称（Scoop bucket 惯例）

>
> 说明：Scoop 本地实际安装版本可以两种方式获取：
>
>
> 1. 优先读取 Scoop 自身安装目录记录（`~/scoop/apps/<name>/current` 对应版本）
> 2. 兜底：使用 manifest 里的 `version` 作为本地版本基线

### 3.2 data/software_state.json

保存每个软件的运行时状态，用于缓存检测结果，避免频繁请求上游：

```
{
  "git": {
    "name": "git",
    "bucket": "main",
    "manifest_path": "buckets/main/git.json",
    "local_version": "2.45.1",
    "last_check_time": "2026-12-28T09:00:00",
    "latest_remote_version": "2.46.0",
    "check_status": "ok",
    "error_msg": ""
  }
}
```

字段说明：

- `check_status`：`ok` / `failed` / `no_autoupdate`（该 manifest 没有 autoupdate，无法自动检测）
- `local_version`：本地已安装版本，优先读取 Scoop 本地安装信息
- `latest_remote_version`：本次检测到上游最新版本

### 3.3 data/version_history.json

版本变更事件记录，替代数据库历史表：

```
[
  {
    "software_name": "git",
    "old_version": "2.45.1",
    "new_version": "2.46.0",
    "event_time": "2026-12-28T09:01:00",
    "event_type": "detect_new",
    "message": "检测到上游新版本，大于本地版本"
  }
]
```

事件类型 `event_type`：

- `detect_new`：检测到新版本
- `version_sync`：同步本地安装版本变更
- `rollback`：版本回滚记录
- `check_failed`：检测失败记录

## 四、核心业务流程

### 流程 1：版本检测流程

1. 加载 `config.yaml`，读取 bucket 根目录配置
2. 遍历 bucket，逐个加载原生 Scoop manifest
   - 无 `autoupdate` 字段 → 标记 `no_autoupdate`，跳过上游检测
   - 存在 `autoupdate` → 使用 `autoupdate_parser` 解析规则
3. 读取软件当前本地版本（优先 Scoop apps 目录，兜底 manifest.version）
4. 根据 autoupdate source 规则拉取上游版本号：
   - `github`：读取 release / tag，配合 regex 提取版本
   - `url`：请求页面，正则或 jsonpath 提取版本
5. 使用 `semver_utils` 清洗版本号、对比版本高低
6. 更新 `software_state.json` 缓存状态与检测时间
7. 如果上游版本 > 本地版本，新增一条 `detect_new` 记录写入 `version_history.json`
8. 全部检测完成，汇总输出可更新列表

### 流程 2：版本记录管理流程

- 检测出新版本 → 追加历史事件
- 外部完成 scoop 更新后，程序可以同步读取本地 scoop 版本，写入 `version_sync`
- 手动回滚 scoop 版本 → 写入 `rollback` 事件
- 查询历史：读取 `version_history.json`，支持按软件名称筛选

### 流程 3：缓存策略

配置缓存 TTL（例如 6 小时）：

- 如果距离上次检测时间小于 TTL，直接读取 `software_state.json` 缓存结果，不访问上游
- 提供强制刷新开关，忽略缓存，重新拉取上游

## 五、关键算法 & 工具选型

1. **版本比较**：`semver` 库，自动去除 `v` 前缀，支持预发布版本；解析失败时降级字符串比较
2. **HTTP 请求**：`requests`，增加重试、超时、UA、可选 GitHub token，缓解 API 限流
3. **JSON 存储**：Python 内置 `json` 模块，读写状态与历史文件；文件写入时加简单锁防止并发冲突
4. **配置文件**：`pyyaml`
5. **日志**：标准库 `logging`
6. **Scoop 本地版本读取**：路径遍历读取 `scoop/apps/<name>/current` 目录对应的版本信息

依赖清单

```
requests>=2.31.0
semver>=3.0.0
pyyaml>=6.0
```

## 六、核心代码片段

### semver_utils.py

```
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
```

### version_storage.py（JSON 持久化）

```
import json
from pathlib import Path
from datetime import datetime

STATE_PATH = Path("data/software_state.json")
HISTORY_PATH = Path("data/version_history.json")

def load_json(path: Path, default):
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_state():
    return load_json(STATE_PATH, {})

def save_state(state):
    save_json(STATE_PATH, state)

def add_history_event(name, old_ver, new_ver, event_type, msg):
    history = load_json(HISTORY_PATH, [])
    event = {
        "software_name": name,
        "old_version": old_ver,
        "new_version": new_ver,
        "event_time": datetime.utcnow().isoformat(),
        "event_type": event_type,
        "message": msg
    }
    history.append(event)
    save_json(HISTORY_PATH, history)
```

### manifest_loader.py（读取原生 Scoop manifest）

```
import json
from pathlib import Path

def load_scoop_manifest(filepath: Path):
    with filepath.open("r", encoding="utf-8") as f:
        manifest = json.load(f)
    return {
        "name": filepath.stem,
        "version": manifest.get("version"),
        "autoupdate": manifest.get("autoupdate"),
        "homepage": manifest.get("homepage")
    }
```

### autoupdate_parser + github 版本获取简要

```
import requests

def fetch_github_version(repo: str, regex: str = None):
    url = f"https://api.github.com/repos/{repo}/releases"
    resp = requests.get(url, timeout=10, headers={"User-Agent": "py-scoop-version-checker"})
    resp.raise_for_status()
    releases = resp.json()
    for rel in releases:
        tag = rel["tag_name"]
        if regex:
            m = re.search(regex, tag)
            if m:
                return m.group(1)
        else:
            return tag
    return None
```

## 七、异常与边界处理

1. manifest 缺少 `autoupdate`：标记不支持自动更新，跳过拉取上游
2. GitHub API 限流、超时、4xx/5xx：状态标记 `failed`，写入历史事件，不中断批量检测
3. 版本号不规则：捕获 semver 解析异常，降级对比并记录警告
4. JSON 文件损坏：加载时捕获异常，自动 fallback 为空结构，输出警告日志
5. Scoop 本地不存在该软件：回退直接使用 manifest 内 version 作为本地版本
6. 重复检测到同一个新版本：增加判断，避免重复写入多条 `detect_new` 历史记录

## 八、扩展方向

1. 对接 Scoop 命令行 `scoop list` 来获取真实本地安装版本，比读取目录更可靠
2. 支持多 bucket 同时管理，自动同步远程 bucket（类似 `scoop bucket update`）
3. 增加 Webhook / 通知推送，检测更新后推送消息
4. 增加导出全部可更新软件清单
5. 增加定时后台检测
6. 扩展 autoupdate 解析器，完整对齐 Scoop 全部 autoupdate 规则（jsonpath、stable-only 等）

## 九、风险说明

- GitHub API 未配置 token 时请求额度有限，批量检测大量软件容易触发限流
- 基于正则抓取网页版本稳定性弱，上游页面改版会失效；优先使用 autoupdate 里的 github 源
- 本程序只做版本检测和版本记录管理，**不实现 scoop install/update/download**

如果你需要，下一步我可以输出：
一份完整可直接运行的整套源码包（包含上面所有模块 + 配置示例）。
