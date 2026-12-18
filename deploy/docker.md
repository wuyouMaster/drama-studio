# 织光 · Docker 部署与维护

从仓库根目录操作。需要能访问 Docker Hub、GHCR、Debian、PyPI 和 npm 的构建环境，以及 Docker Engine、Compose 插件、POSIX Shell 和 OpenSSL。macOS 可使用 Docker Desktop 或 [Colima](https://github.com/abiosoft/colima/blob/main/docs/INSTALL.md) 搭配 [Docker CLI](https://docs.docker.com/engine/install/binaries/#install-client-binaries-on-macos)、Buildx 和 Compose 插件，Windows 可在 WSL 中运行脚本。无需在宿主机安装 Node、Python、PostgreSQL 或 FFmpeg。

## 启动与首次登录

```sh
./scripts/deploy.sh
```

脚本在缺少 `.env` 时从 [配置模板](../.env.example) 生成两组独立随机值，文件权限为 600。已有文件原样保留。Compose 按[服务健康状态](https://docs.docker.com/compose/how-tos/startup-order/)启动数据库、后端和前端，脚本使用 [up --wait](https://docs.docker.com/reference/cli/docker/compose/up/) 等待就绪，最长等待 300 秒。构建镜像另需时间。

打开[织光](http://127.0.0.1:8080/)，在「设置首位管理员」输入 `.env` 中的 `STUDIO_SETUP_TOKEN` 值、姓名、登录名和至少 10 位密码。首位管理员创建后初始化入口关闭。初始化码无法重置密码。后续成员由管理员在「团队权限」添加。

织光首次启动时项目空间默认为空。管理员可[导入《潮汐线》演示项目](../README.md#演示项目)体验分镜与审片流程。验证部署时，请新建项目并上传一段测试视频，检查封面、转码状态、自动播放档和原片下载。重新启动后确认项目仍在。

```sh
docker compose ps
curl -fsS http://127.0.0.1:8080/api/v1/session
docker compose logs --tail=80 backend frontend db
```

空库首次访问返回 `{"setup":true,"requires_setup_token":true}`。创建管理员后，未登录请求返回 `{"setup":false}`。若站点部署在远程服务器，可先在本地使用 `ssh -N -L 8080:127.0.0.1:8080 用户名@服务器` 转发访问。

### 在 Mac 上使用 Colima

用 `docker context show` 查看当前引擎。若使用本机已配置的 Colima 默认实例，在仓库根目录的 `.env` 中单独写一行 `STUDIO_START_COLIMA=1`。引擎停止时，部署脚本会先执行 `colima start default`。此选项仅适用于 default 或 colima 上下文，显式设置 DOCKER_HOST 或 DOCKER_CONTEXT 时跳过。可以用 `colima status` 查看运行状态。只想暂停织光时用 `docker compose stop`，`colima stop` 会停止该虚拟机中的所有容器。

使用 `--mount none` 创建的实例可以直接构建镜像，并用命名卷存放数据。若要使用下方 V10 示例，先在 Colima 配置的 `mounts` 中单独以只读方式共享该工程目录，重启虚拟机后再添加 Compose 挂载。无需共享整个用户主目录。

## 配置与服务

需要改端口或域名时，先执行 `./scripts/deploy.sh --init-only`，编辑 `.env` 后运行 `./scripts/deploy.sh`。也可自行复制模板，分别用 `openssl rand -hex 32` 和 `openssl rand -hex 20` 填写两个必填值，再运行 `docker compose up -d --build --wait`。脚本不会补写已有文件中的空值。当前终端导出的同名变量优先于文件，排查问题时请留意。

| 变量 | 如何设置 |
| --- | --- |
| `POSTGRES_PASSWORD` | 必填。初次建库使用。已有卷需要保留原密码，单改文件不会更新数据库密码。 |
| `STUDIO_SETUP_TOKEN` | 必填。至少 32 个字符，脚本默认生成 40 个十六进制字符。仅用于首位管理员注册。 |
| `STUDIO_BIND`、`STUDIO_PORT` | 默认 `127.0.0.1`、`8080`。仅发布前端端口。 |
| `STUDIO_HTTPS_HOST` | 仅在外层 HTTPS 代理就绪后填写，格式为 `studio.example.com` 或 `studio.example.com:8443`。 |
| `STUDIO_EXTERNAL_SHARING` | 默认 `1`。设为 `0` 并重新部署可暂停访客访问、新建与改派，保留内部撤销。恢复为 `1` 时，未撤销且仍有效的链接可重新使用。 |
| `STUDIO_STDIO_LAUNCHER` | 默认留空。若客户端已在本机安装后端依赖，可填客户端上 `scripts/studio-mcp` 的绝对路径，用于生成 stdio 配置。 |
| `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET`、`STUDIO_CDN_KEY` | 可选。优先于网页保存的密钥。仍需在「存储与加速」设置地域、Bucket、前缀和开关，详见 [OSS 与 CDN](oss-cdn.md)。 |

- **frontend** 用 Node 构建静态页面，由 [Caddy](../frontend/Caddyfile) 在容器内 8080 提供，并将 `/api/*` 同源代理到 `backend:8100`。浏览器不需要解析容器名。
- **backend** 运行 FastAPI，启动时执行 Alembic 迁移。转码线程、OpenAPI 和 HTTP MCP 随应用运行。镜像构建时检查 FFmpeg 能否执行 H.264 编码。
- **db** 使用 PostgreSQL 17，默认用户和数据库均为 `studio`，只连接内部数据库网络。默认不发布 5432 和 8100。

### 团队 HTTPS 访问

保留本机绑定，将域名指向部署服务器，在宿主机的 HTTPS 网关上配置证书和反向代理。例如，外层使用 Caddy 时可加入以下站点，并在 `.env` 设置 `STUDIO_HTTPS_HOST=studio.example.com` 后重新部署。

```caddyfile
studio.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

网关应保留原始 Host（含非标准端口）、Origin、Authorization 和 Range，保留完整路径，允许上传所需的请求大小和时长，避免缓存私有接口。参见 [Caddy 反向代理](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)。仅对配置的域名，后端按 HTTPS 校验同源写入、设置 Secure 会话并允许 MCP 访问。该变量本身不提供 TLS。请限制外部直接访问明文端口。

### AI 与素材

- 在「AI 集成中心 → 密钥与记录」按项目创建密钥。Docker 默认提供 [OpenAPI](http://127.0.0.1:8080/api/v1/ai/openapi.json) 和 `/api/v1/mcp`。本机 Python 工具或 stdio 客户端请设置 `STUDIO_URL=http://127.0.0.1:8080`，远程使用实际 HTTPS 根地址。
- [原生插件](../README.md#原生插件安装与维护)使用 HTTP MCP。请从客户端可访问的站点下载安装包。安装器在客户端电脑执行，依赖 Python 3.9+ 和相应客户端命令。容器无需安装这些客户端，也无需读取个人配置目录或项目密钥。
- 下载地址绑定当前站点。仅限回环地址或 `STUDIO_HTTPS_HOST` 指定的域名（含非标准端口）。多人部署请先[配置 HTTPS](#团队-https-访问)，保留原始 Host。换域名或端口前，先用原站点的安装器卸载，再从新站点安装。镜像升级后，已安装插件须在各客户端电脑上另行更新。
- [官方技能和三种客户端配置](../README.md#ai-集成中心与官方技能)随镜像发布。若使用本地 stdio，在客户端电脑检出本仓库并执行 `(cd backend && uv sync --frozen)`。使用该电脑上的 `scripts/studio-mcp` 绝对路径。可在部署环境指定 `STUDIO_STDIO_LAUNCHER` 作为界面默认值。客户端进程需能访问织光站点，远程使用 HTTPS。
- HTTP MCP 的 `get_project` 返回容器内的 `/data/exchange/<密钥 ID>/`。只放本次授权交付的文件。需要 AI 直接访问客户端文件时，可用本机 stdio 或 Python 工具。不要挂载整个用户主目录。
- 默认不挂载开发机的 `.local`。开发库记录了原有分集的绝对路径，迁移时须同时处理媒体路径、外部引用和凭据，单独复制数据库无法带走这些文件。

### 可选的只读 V10 原稿

在仓库根目录创建 `docker-compose.override.yml`，将 source 改为宿主机 V10 工程根目录的绝对路径。目录须包含 `制作/锁定数据.json` 和完整交付素材，容器用户 UID 10001 需有读取权限。

```yaml
services:
  backend:
    volumes:
      - type: bind
        source: "/绝对路径/交付工程"
        target: /imports/v10
        read_only: true
        bind:
          create_host_path: false
```

若有自定义复用映射，在同一 volumes 列表中增加只读文件挂载，将本地 `.local/v10.json` 挂到 `/data/config/v10.json`。容器内的 `V10_ROOT` 优先于配置文件的 root。再次执行 `./scripts/deploy.sh`。库中没有对应版本时自动导入。之后保留挂载和容器内路径，原稿按路径引用，不会复制进镜像或数据卷。

## 日常运维

| 目的 | 从仓库根目录执行 |
| --- | --- |
| 校验配置且不输出密钥 | `docker compose config --quiet` |
| 暂停、恢复 | `docker compose stop`、`docker compose start` |
| 修改配置或更新代码后重建 | 先备份，再执行 `./scripts/deploy.sh` |
| 移除容器和网络，保留命名卷 | `docker compose down` |

**请勿在需要保留项目时使用 `docker compose down -v`。** 默认项目名为 `drama-studio`。切换 Docker 上下文或 Compose 项目名可能连接到另一组卷。请妥善保管 `.env` 和备份，避免公开完整的 `docker compose config` 输出。

### 外部分享

- 对外分发前启用 HTTPS 并设置实际访问域名。访客链接携带访问凭证，前端用链接片段换取仅限本分享路径的 HttpOnly 会话。请勿将完整链接复制到日志、工单或公共群。收件人名称只用于标识分发对象，无法核实持有链接者的真实身份。
- 网关需保留同源代理、Host、Cookie、Range 和 Content-Length，允许一次上传 1 GiB 视频及表单开销。访客接口 `/api/v1/guest/` 不可做共享缓存。播放和参考图均经后端校验并代理，包括 OSS 文件。按访客播放量预留后端带宽。外包交片使用一次 multipart 请求，中断后需重新上传。
- 后端命名卷 `share-access` 单独保存授权校验值，挂载到 `/share-access`，应用用户 UID 10001 须有读写权限。直接运行后端时可设置 `STUDIO_SHARE_DIR`，默认在媒体目录的同级 `.guest-access`。多实例需连接同一数据库并共享此目录。丢失该卷会使原有分享失效。
- 备份数据库和素材时排除授权卷。完整逻辑还原会重建 `share_instance` 物化视图的随机标识，正常服务重启不变。物理快照、原位数据回滚或只恢复表数据时，务必隔离旧授权卷，启用全新空卷，重新发放所需链接。不要将旧授权卷和快照一起恢复。

### 备份

`postgres` 卷保存业务数据库。`studio` 卷保存 `/data/media` 的本地素材和分片、`/data/config/storage.json` 的存储配置以及 `/data/exchange` 的 MCP 文件。等上传和转码完成后，安排短暂停机，确保备份期间无人写入。以下命令将备份放在仓库外，要求数据库正在运行。

```sh
(
  set -eu
  umask 077
  backup="$HOME/drama-studio-$(date +%Y%m%d-%H%M%S)"
  mkdir "$backup"
  cp .env "$backup/"
  if [ -f docker-compose.override.yml ]; then cp docker-compose.override.yml "$backup/"; fi
  docker compose stop frontend backend
  trap 'docker compose start backend frontend' EXIT
  docker compose exec -T db pg_dump -Fc -U studio -d studio > "$backup/studio.dump"
  docker compose run --rm --no-deps -T backend tar -C /data -cf - . > "$backup/data.tar"
  docker compose exec -T db pg_restore --list < "$backup/studio.dump" >/dev/null
  tar -tf "$backup/data.tar" >/dev/null
  echo "$backup"
)
```

将校验过的备份加密保存到独立位置。另行保存使用的代码版本、OSS 对象和外部只读工程。网页手填的存储密钥可能包含在备份中。

### 恢复到新实例

使用相同版本代码和**全新的空卷**。把备份中的 `.env` 放到新实例根目录，按需恢复 override 文件和外部挂载。若在同一台机器演练，先在新实例 `.env` 设置不同的 `COMPOSE_PROJECT_NAME` 和 `STUDIO_PORT`，避免连接原卷或占用原端口。将下方路径替换为实际备份目录。

```sh
(
  set -eu
  backup="/绝对路径/备份目录"
  docker compose build backend
  docker compose up -d --wait db
  docker compose exec -T db pg_restore --exit-on-error --no-owner -U studio -d studio < "$backup/studio.dump"
  docker compose run --rm --no-deps -T backend tar -C /data -xf - < "$backup/data.tar"
  ./scripts/deploy.sh
)
```

用原账号登录，抽查项目、历史版本、原片下载和 HLS 播放。恢复演练如共用云端 Bucket，避免执行清理或写入操作。

### 转码恢复与回退演练

临时盘不足或存储连接失败时，队列依次等待 5、20、60 秒后重试。检查媒体管理中的失败阶段和最近记录。等待任务达到 20 个或最早等待达到 5 分钟时，服务端写入积压警告。接入真实项目时，将后端警告日志接入团队值班通知。

升级前先停止旧版转码进程，避免两个版本同时领取任务。进程退出且数据库释放锁后，健康进程可重新领取。若连接仍然存活，心跳超过 240 秒才允许接管。单实例需要先恢复服务，所有执行者都要能访问同一数据库和原件。签发下载会创建临时文件，按同时下载的包大小留足磁盘余量。

可用[第四阶段演练脚本](../scripts/pilot/README.md)在新建的隔离容器验证合成数据恢复和兼容旧版只读访问。真实回退时保留新写入，先在副本验证旧版本读取签发清单、两类包及签收记录，再决定切换。另行验证独立主机的备份、对象版本、恢复时间与数据缺口。

## 排查

- **端口占用**　修改 `STUDIO_PORT` 后重新执行部署脚本。数据库、后端和容器内端口保持原值。
- **首次启动超时**　用 `docker compose ps -a` 和 `docker compose logs --tail=100 db backend frontend` 检查数据库密码、文件权限、迁移及原稿校验进度。等待超时后容器可能仍在运行。
- **登录出现 403 或重复跳回**　核对初始化码、浏览器访问域名、HTTPS 配置、外层代理转发的 Host 和端口。
- **播放或上传失败**　核对媒体卷和转码临时盘剩余空间、反向代理上传限制、Range 响应及 OSS/CDN 跨域规则。
- **验证生产前端**　在已安装本机开发依赖和 Chromium 的环境中，进入 `frontend` 执行 `npm run build && STUDIO_TEST_CADDY="$(command -v caddy)" npm test`。需预装 Caddy。测试使用临时数据库和端口，不连接部署实例。
