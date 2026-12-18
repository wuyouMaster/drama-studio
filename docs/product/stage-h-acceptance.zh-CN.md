# 织光 · 第八阶段原生插件验收

2026-12-18 · [产品路线图](production-roadmap.zh-CN.md) · [接入步骤](../../README.md#原生插件安装与维护) · [下载接口](../../backend/app/native_plugins.py) · [本机安装器](../../backend/app/plugin_clients/manager.py)

织光插件 v1.0.0 包含当前站点的 HTTP MCP 配置和九份官方技能。安装与更新在运行客户端的电脑上完成。项目密钥另行设置，客户端能访问哪个项目、能做什么，由密钥决定。

## H01　安装与接入检查

从可信站点打开「AI 集成中心 → 原生插件」，选客户端与操作。运行页面提供的一行命令，或将对应 ZIP 解压到独立目录，保留启动文件与 `studio-plugin.pyz` 在同一目录。需要 Python 3.9+ 和对应客户端的命令行工具。

| 操作 | macOS 双击 | Windows 双击（需 `py`） | Linux 或 macOS 终端 |
| --- | --- | --- | --- |
| 首次安装 | `install.command` | `install.cmd` | `python3 -I studio-plugin.pyz install` |
| 更新 | `update.command` | `update.cmd` | `python3 -I studio-plugin.pyz update` |
| 卸载 | `uninstall.command` | `uninstall.cmd` | `python3 -I studio-plugin.pyz uninstall` |

展开「查看命令、校验值与原生包」可以切换命令平台和查看 ZIP 的 SHA-256。浏览器保存 ZIP 前会核对摘要，复制的一行命令会在运行前校验安装器。若站点刚升级导致校验失败，请刷新页面，核对站点和版本后重试。选择「下载纯原生包」需自行安装、更新和卸载。

在同一解压目录运行 `python3 -I studio-plugin.pyz status` 可检查本机受管文件和版本。网页提供的是当前站点可下载的版本。要确认客户端是否启用插件，请在客户端查看插件列表，重新加载后执行下表的接入检查并核对 `get_project` 返回的项目、权限和分集。

## H02　隔离客户端实测

在 macOS 上使用独立的用户目录和临时配置，分别安装插件、切换至测试用的更高版本、卸载。三种官方命令行工具均通过上述操作。

| 客户端 | 插件指令 | 额外检查 |
| --- | --- | --- |
| Codex CLI 0.171.0 | `$drama-studio:zhiguang` | 识别 9 项技能，临时织光服务通过 HTTP 返回只读 9 项、制作交付 15 项工具。卸载后保留原有无关 MCP 配置 |
| Claude Code 2.1.330 | `/drama-studio:zhiguang` | 识别 9 项技能和 1 个 MCP，临时只读密钥连通并列出 9 项工具。已停用的插件更新后保持停用 |
| Antigravity CLI 1.6.0 | `/zhiguang` | 通过严格校验，识别 9 项技能和 1 个 MCP。首次安装后等待用户填写 `STUDIO_TOKEN` 并启用 |

Antigravity 仅验证到本地安装与识别，尚未登录并填写凭证验证在线调用。三种客户端均未执行模型生成。Windows 和 Linux 桌面上的安装流程尚未实测。

## 站点与安装包复验

后端回归 169 项通过，前端、浏览器和端到端测试 38 项通过。另用全新的 Docker Compose 项目启动三项服务，通过 8 项针对性测试，覆盖中英文、窄屏、三种客户端、摘要错误拦截和密钥隔离。

从隔离站点实际下载三个客户端的操作包，在独立用户目录运行 macOS 启动文件。替换同目录下的管理器后，三个启动文件均拒绝继续。对部署后的站点，逐一比对 15 个下载文件与清单摘要，并在临时用户目录运行三种客户端的安装、更新和卸载命令。升级版本测试使用临时打包的较新版本，站点正式版本仍为 v1.0.0。

[安装器与下载接口测试](../../backend/tests/test_native_plugins.py) · [浏览器与命令生成测试](../../frontend/tests/ai-plugins.test.mjs)

## H03　更新与卸载

每个客户端在 `~/.zhiguang/plugins/<client>/drama-studio/` 保存一份受管源码。Codex 和 Claude Code 使用本地市场 `zhiguang-local`。Antigravity 由 `agy` 安装插件副本。需更新时，从原站点取得最新操作包，在同一用户和客户端配置下运行。重复运行旧包不会获取新版本。

卸载只处理当前客户端的受管插件。卸载后如需终止授权，到「密钥与记录」撤销对应密钥，并根据需要移除客户端环境变量或凭证。已下载的制作文件需单独管理。

## H04　常见问题

| 现象 | 处理方式 |
| --- | --- |
| 下载时提示站点不可用 | 在本机使用回环地址。远程站点按[团队 HTTPS 访问](../../deploy/docker.md#团队-https-访问)设置公开域名及端口，确保代理保留 Host |
| 找不到客户端命令 | 在运行安装器的用户环境中检查 `codex`、`claude` 或 `agy` 是否可用。若只有终端能找到命令，直接在该终端运行解压目录中的安装器 |
| 本地已有同名服务器、市场或插件 | 核对原配置，备份自行维护的内容。若要迁移，先通过原来的安装方式处理冲突项，再安装受管插件 |
| 来源或配置不匹配 | 保持协议、主机、端口和客户端配置目录与初次安装一致。迁移站点前先用原安装器卸载，再用新站点的安装器安装 |
| 受管文件被修改 | 备份本地改动，比对 `receipt.json` 和原版文件。核实并恢复受管文件后重试。不要直接删除配置目录或安装记录 |
| 连接成功但看不到本机待交文件 | HTTP 的交换目录在服务端。需要直接访问客户端文件时，使用[手动 stdio 配置](../../README.md#原生-mcp-server)或 Python 工具 |

客户端适配测试见 [Codex](../../backend/tests/test_codex_plugin.py)、[Claude Code](../../backend/tests/test_claude_plugin.py) 与 [Antigravity](../../backend/tests/test_antigravity_plugin.py)。完整命令见 [README 回归验证](../../README.md#回归验证)。
