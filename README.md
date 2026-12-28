# Python Scoop 版本更新检测与版本记录管理

> 项目名称：`py-scoop-version-checker`

## 1. 项目目标

本项目用于批量读取 Scoop manifest，检测软件是否存在新版本，并持久化检测状态与版本历史。

核心目标：

- 加载本地或指定目录中的标准 Scoop `manifest.json`
- 优先读取 manifest 的 `checkver`，识别上游最新版本
- 根据本地 Scoop 安装状态与 manifest 基准版本判断更新
- 使用 JSON 保存软件状态、检测历史和报告
- 支持批量检测、单软件检测、强制刷新、历史查看和结果导出

明确不实现：下载、解压、安装、卸载、修改 manifest、提交桶变更。

设计原则：

- 直接复用 Scoop 原生 manifest，不维护另一套清单格式
- 网络请求、Scoop 命令、文件读写、版本比较均可独立测试
- 批量检测必须容错，单个软件失败不能中断整个任务
- 所有状态以时间、来源和错误信息为准，不只保存“最新版本”

## 2. 目录结构

```text
py-scoop-version-checker/
├── main.py                 # 程序入口与 CLI 调度
├── config.yaml             # 超时、重试、缓存、GitHub token 等配置
├── bucket/                 # 当前项目的 manifest 来源示例
├── src/
│   ├── manifest_loader.py  # 加载 manifest 和本地 Scoop 版本
│   ├── autoupdate_parser.py# 解析 checkver/autoupdate 检测规则
│   ├── version_checker.py  # 拉取并解析上游版本
│   ├── version_storage.py  # JSON 状态、历史与报告读写
│   ├── semver_utils.py     # 版本清洗与比较
│   └── utils.py            # HTTP 重试、日志及通用工具
├── data/
│   ├── software_state.json # 软件最近一次检测状态
│   └── version_history.json# 版本变更事件
└── logs/
    └── app.log
```

## 3. 模块职责

| 模块 | 职责 |
| --- | --- |
| `manifest_loader` | 验证 JSON、提取文件名、`version`、`checkver`、`autoupdate` 和来源信息；执行 `scoop list --json` 获取本地版本 |
| `autoupdate_parser` | 将 `checkver` 和 `autoupdate` 转换为统一的检测任务，不直接猜测未知规则 |
| `version_checker` | 依次支持 GitHub Release/Tag、HTTP 页面正则和 JSON API；返回规范化版本、来源及原始数据 |
| `version_storage` | 原子写入状态与历史，加载损坏文件时报告警告并提供空结构回退 |
| `semver_utils` | 清洗常见前缀与后缀，使用语义化比较；无法解析时执行受控降级策略 |
| `utils` | 统一超时、重试、User-Agent、日志和配置读取 |

## 4. 配置与来源

`config.yaml` 建议结构：

```yaml
bucket_paths:
  - "~/scoop/buckets"
  - "./bucket"

http:
  timeout: 15
  retries: 3
  user_agent: "py-scoop-version-checker/1.0"
  github_token_env: "GITHUB_TOKEN"

cache:
  ttl_seconds: 3600

storage:
  state_file: "data/software_state.json"
  history_file: "data/version_history.json"

logging:
  level: "INFO"
  file: "logs/app.log"
```

配置优先级：命令参数 > 环境变量/配置文件 > 内置默认值。

路径来源优先级：

1. 命令指定的 bucket 或 manifest
2. `config.yaml` 中的 `bucket_paths`
3. 默认的 Scoop 用户目录 `~/scoop/buckets`
4. 项目 `bucket/` 目录

## 5. 数据模型

不修改原始 manifest。内部检测任务示例：

```json
{
  "app_name": "python",
  "bucket": "main",
  "manifest_path": "D:/scoop/buckets/main/bucket/python.json",
  "manifest_version": "3.15.2",
  "local_version": "3.15.1",
  "source": "checkver",
  "strategy": "url_regex",
  "latest_version": "3.15.2"
}
```

软件状态使用的状态值：

- `up_to_date`：本地版本等于或高于上游版本
- `update_available`：上游版本高于本地版本
- `no_checkver`：manifest 不支持自动版本检测
- `failed`：网络、解析或其他执行失败
- `skipped`：重复检测因缓存而跳过

状态记录建议包含：软件名、bucket、manifest 路径、manifest 本地版本、本地安装版本、上游版本、状态、检测时间、错误信息。

历史记录每次版本变化或失败时追加，并保留应用版本、上游版本、状态、时间戳和简短原因。历史应追加写入而非覆盖。

## 6. 核心流程

1. 加载配置和目标 manifest。
2. 调用 `manifest_loader` 验证 manifest，并读取 `scoop list --json` 的本地版本。
3. 本地版本优先级：Scoop 安装版本 > manifest 内 `version`。
4. 检查缓存；未强制刷新且缓存未过期时直接复用状态。
5. 解析 `checkver`：
   - 字符串 `"github"`：读取 GitHub 仓库或 manifest 中的 `homepage` 对应仓库
   - 对象中的 `url` + `regex`：请求页面并提取版本
   - 对象中的 `jsonpath`：请求 JSON 并提取版本
   - 不支持的规则：标记为 `failed`，记录明确原因
6. 必要时参考 `autoupdate`，仅用于补充 GitHub 仓库、正则和模板，不能据此修改 manifest。
7. 清洗并比较版本；比较失败时降级为保守的可读比较，并在日志和状态中标记警告。
8. 原子更新状态并追加事件到历史。
9. 汇总成功、失败、可更新、不支持检测和缓存命中的软件，输出控制台结果及可选 JSON 报告。

## 7. 版本比较规则

采用以下顺序：

1. 去除首尾空白及常见的 `v` 前缀
2. 使用 `semver` 解析标准版本
3. 支持预发布版本比较
4. 如果无法解析，移除已知构建信息后再降级比较，不使用原始字符串的任意比较冒充语义比较
5. Scoop 特殊版本始终保存在原始字段中，并可额外记录规范化字段

不应只在清洗后丢失原始版本；日志、状态和历史必须同时保留原始值与规范化值。

## 8. 异常与边界处理

- 缺少 `checkver` 和可识别的更新规则：标记 `no_checkver`，跳过网络请求
- manifest 缺少 `version`：返回无效清单，不参与业务检测
- manifest JSON 格式损坏：记录文件和解析错误，继续处理其他文件
- Scoop 不在 PATH 或命令失败：回退到 manifest 版本，并记录警告
- GitHub 限流、超时、4xx/5xx：标记 `failed`，每次请求遵守重试上限
- 状态或历史 JSON 损坏：不得覆盖原文件；备份损坏文件并创建空结构
- 并发写入：使用临时文件、重命名和进程锁；禁止直接截断后写入
- 响应无匹配版本：标记解析失败，不把页面内容误判为版本

## 9. 测试与验收标准

建议使用本地 fixture，不依赖真实网络：

- 无效/缺字段 manifest
- 标准与预发布语义版本
- 带 `v` 前缀和非标准版本号
- `checkver: "github"`
- `checkver: { "url": ..., "regex": ... }`
- GitHub 限流、超时和 404
- 本地已安装、未安装和版本未知
- 状态/历史 JSON 缺失和损坏
- 缓存命中与强制刷新
- 批量部分失败时仍能完成汇总

验收标准：

1. 不修改任何原始 Scoop manifest。
2. 不执行下载、解压或安装操作。
3. 单个软件失败不会中断批量检测。
4. 检测状态和历史可重复写入且不丢失原始版本信息。
5. 离线测试无需真实 GitHub 请求。
6. 输出可解释：包含软件名、本地版本、上游版本、状态和失败原因。

## 10. 实施阶段

1. 完成 manifest 加载、本地版本读取和配置加载。
2. 实现统一检测任务模型与 `checkver` 基础规则。
3. 实现版本清洗、语义比较和降级策略。
4. 实现状态、历史及原子写入。
5. 实现缓存、重试、日志和错误汇总。
6. 增加命令入口、控制台输出和 JSON 导出。
7. 补充单元测试和小型集成测试，最后校验真实 Scoop 环境。
