# 织光 · 第四至第六阶段隔离演练

[内部试点](../../docs/product/stage-d-acceptance.zh-CN.md) · [外部协作](../../docs/product/stage-e-acceptance.zh-CN.md) · [受控生成](../../docs/product/stage-f-acceptance.zh-CN.md) · [试点清单](../../docs/product/pilot-checklist.zh-CN.md) · [常规回归](../../README.md#回归验证)

在仓库根目录运行。使用 macOS 或 Linux、普通用户和项目开发依赖。脚本在临时目录新建 PostgreSQL、媒体卷、测试账号和本机监听端口。不会使用日常数据库、V10 原稿或云账号。登录信息经标准输入或本机进程传递，演练完成后保管好任何主动导出的文件。请勿使用 Python 的优化模式，检查依赖断言。

```sh
(cd backend && uv sync --frozen)
(cd frontend && npm ci && npx playwright install chromium)
PY=backend/.venv/bin/python
```

已配置 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 时可以跳过浏览器安装。常规验收与以下负载演练独立。建议逐条执行，避免其他负载影响计时。任意检查失败将以非零状态退出。

## 生成与核账

[回环模拟器](generator_mock.py)可模拟执行器接单、断线、查单和结果下载。启动与测试命令见[生成执行器协议](../../docs/product/generator-protocol.zh-CN.md#本机验收)。请使用独立测试库和一次性测试密钥。

## 外部分享恢复

```sh
"$PY" scripts/pilot/share_restore.py
```

独立启动非特权数据库和 API，生成测试视频并向两组客户发布。从撤销前的备份两次还原至不同临时库，故意沿用同一凭证目录，验证旧令牌、会话、清单、封面和视频范围请求都被拒绝。正常重启应保留仍有效的链接。最后一轮用同一请求号并发重放 8 次留言和 4 次交片，分别核对唯一记录。详见[第五阶段验收](../../docs/product/stage-e-acceptance.zh-CN.md)。

## 并发和容量

```sh
"$PY" scripts/pilot/load.py race
"$PY" scripts/pilot/load.py race --servers 2
"$PY" scripts/pilot/load.py baseline
"$PY" scripts/pilot/load.py browser
"$PY" scripts/pilot/load.py capacity --seconds 1800
```

- 每条命令使用新数据。1,000 镜、5,000 个独立版本、每版两条意见、200 个任务。复用内置《潮汐线》片段的字节。关闭后台转码，单独量业务请求。双进程共用数据库和素材目录。
- `race` 执行 100 轮，按意见请求号、互斥决定、胜出的改稿、当前采用、交付回执、返工关系和审计记录对账。`baseline` 测完整响应、首屏与 10 轮 20 人同步翻页。`browser` 临时构建网页，验证浏览器深链、分类、跨页搜索、整场切换和手机宽度。
- `capacity` 预热后开始计时，20 个会话各自间隔 1.5–3.5 秒，每分钟打印累计分位数。最后的 `done` 行给出每类延迟、状态码和新增意见数。列表与写入 P95 分别不超过 800 和 1,000 毫秒。403、409 必须精确匹配预先设置的场景，任何意外响应都导致脚本失败。短时冒烟可用 `--seconds 60`，正式记录保留 1,800 秒。

## 媒体和任务恢复

```sh
"$PY" scripts/pilot/media.py all
"$PY" scripts/pilot/media.py limit
"$PY" scripts/pilot/worker.py
```

- `all` 先跑约 256 MiB 的上传中断、签发和下载续传，再在 Chromium 运行 10 路 HLS 和 5 路上传。可单独选 `large` 或 `play`。需要至少 3 GiB 可用临时盘。网络由浏览器模拟，冷启动使用新浏览器上下文。
- `limit` 单独验证 1 GiB 文件上限和超限拒绝，需要至少 8 GiB 可用临时盘。只终止本脚本启动的 API 子进程，再用原临时库和媒体目录重启。原件与 ZIP 续传都要求 206、同一 ETag、正确范围和 SHA-256。
- `worker.py` 排队 20 条 1080p 视频。使用本地 OSS 模拟服务和可用空间注入，不填满物理磁盘。保留卡住的执行者及数据库连接，实际等待 240 秒，再核对接管和迟到写入。通常需 5 分钟以上。

## 权限、整集和恢复

```sh
"$PY" scripts/pilot/permissions.py
"$PY" scripts/pilot/episode.py
```

权限演练使用两个同镜号项目。整集演练通过会话和项目密钥调用应用接口，模拟 7 个账号、3 场、30 镜、两轮返工、两次签发。不会向外部模型发起生成请求。单独运行时，数据库和测试凭据随临时目录释放。

如需恢复演练，使用以下命令重新制作一集。Docker 须使用本机 Unix socket，预先准备本地镜像 `postgres:17-alpine` 和 `drama-studio-backend:latest`。可通过 `--image` 选择兼容的本地后端运行环境。脚本实际复制当前应用源码，镜像仅提供依赖。恢复容器使用内部网络、临时内存卷，不发布宿主端口。脚本会在退出时清理创建的容器和网络。

```sh
umask 077
LAB="$(mktemp -d)"
"$PY" scripts/pilot/episode.py --export "$LAB/episode"
"$PY" scripts/pilot/restore.py "$LAB/episode"
```

要同时验证应用回退，在上面最后一行追加 `--previous "$PREVIOUS_APP"`，其中 `PREVIOUS_APP` 指向可信且兼容该库的上一版 `backend/app` 目录。省略此参数时结果中 `rollback` 为假，仅检查新版恢复。上次演练使用第三阶段工作区快照，仓库基准提交早于交付表，不能直接代替该版。

恢复脚本只接受本轮专用合成导出。先核对离线文件清单，再对演练包做 AES-GCM 加密、篡改拒绝和容器内解密。导出源目录包含明文测试口令、媒体、数据库和配置，必须留在仓库外，核对结束后移除本次新建的临时目录。不要把它作为真实备份工具。生产环境参阅[部署、备份与恢复](../../deploy/docker.md#备份)。
