原版 checkver.ps1 完整流程

阶段 1：加载与参数解析
接收目标：单个 app、*、目录；参数 -u / -Update、-ForceUpdate、-Dir；也可以直接传入一个版本号跳过网络抓取；
读取 bucket 目录下的 *.json manifest；
读取 manifest 里 version、homepage、checkver、autoupdate；没有 checkver → 无法自动发现版本，直接跳过。
阶段 2：选择抓取源
如果 checkver 是字符串：目标 URL = homepage；提取器 = 这个正则；
如果 checkver.github：调用 GitHub API releases，过滤预发布（除非规则允许），遍历 tag；
如果 checkver.url：使用该 URL；可以是网页、JSON、XML；
其他内置源（SourceForge 等）走专门的内置解析分支；
发送 HTTP 请求，支持自定义 UA、处理限流、重试。
阶段 3：提取版本
按配置选择提取方式：
regex/re：对文本匹配；reverse 控制取第一个还是最后一个匹配；捕获组保存为 $match1、命名组 $matchName；
jsonpath/jp：对 JSON 结果求值；
xpath：对 XML/HTML 求值；
内置 github 分支：从 release tag 提取；
拿到原始匹配结果后，执行 replace：支持 $version、$matchX、$majorVersion 等版本变量替换，生成最终候选版本字符串。
阶段 4：版本校验 + 对比
校验候选版本是否符合 Scoop 版本规范；非法版本直接丢弃；
使用 Scoop 自带 Compare-Version：不是简单 semver，兼顾 Windows 软件习惯（数字分段比较、识别 alpha/beta/rc 预发布顺序、+ 构建元信息）；
对比：候选上游版本 vs manifest 里原有 version。
上游更新：标记为可更新；
版本相同：默认不继续；-ForceUpdate 时继续走 autoupdate（常用于刷新 hash）；
上游更低：标记为无更新。
阶段 5：autoupdate（可选，-u 才执行）
这一步不属于 “发现版本” 本身，是配套流程：
用新的 $version + 所有 $match* 变量渲染 autoupdate 模板（url、extract_dir、hash 规则）；
如果有 hash 规则：按规则提取哈希；失败时可以下载文件本地计算 hash；
生成新 manifest；
输出结果，可选写回 JSON 文件；
如果没有 autoupdate：就算发现新版本，也只能报告，不能自动更新 manifest。
阶段 6：输出报告
打印：app 名称、旧版本、上游发现版本、状态（up-to-date /outdated/failed /no checkver）；
批量模式汇总；失败单独标出（网络失败、regex 不匹配、jsonpath 无结果等）。
