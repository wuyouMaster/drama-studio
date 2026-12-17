#!/bin/sh
# Run from any directory. Never source .env as shell code.
set -eu
cd "$(dirname "$0")/.."
umask 077
case "${1:-}" in
    ""|--init-only) ;;
    *) echo "使用 ./scripts/deploy.sh [--init-only]" >&2; exit 2 ;;
esac
if [ "${1:-}" != --init-only ]; then
    docker compose version >/dev/null 2>&1 || {
        echo "需要 Docker 和 Compose 插件。请启动 Docker Desktop 或安装 Docker Engine 与 Compose。" >&2
        exit 1
    }
    if ! docker info >/dev/null 2>&1; then
        # Colima removes its Docker context on stop. Only resume the default
        # local VM on explicit opt-in, never redirect a remote Docker host.
        context=$(docker context show 2>/dev/null || true)
        if [ -z "${DOCKER_HOST:-}" ] && [ -z "${DOCKER_CONTEXT:-}" ] &&
            { [ "$context" = default ] || [ "$context" = colima ]; } &&
            [ -f .env ] && grep -qx 'STUDIO_START_COLIMA=1' .env &&
            command -v colima >/dev/null 2>&1 && [ -f "$HOME/.colima/default/colima.yaml" ]; then
            echo "正在启动本机 Colima 中的 Docker 引擎…"
            colima start default
        fi
        docker info >/dev/null 2>&1 || { echo "无法连接 Docker 引擎，请检查服务及当前 Docker 上下文。" >&2; exit 1; }
    fi
fi

if [ ! -e .env ]; then
    command -v openssl >/dev/null 2>&1 || { echo "首次生成 .env 需要 OpenSSL。" >&2; exit 1; }
    temp=$(mktemp ./.env.XXXXXXXX)
    trap 'rm -f "$temp"' EXIT
    db_password=$(openssl rand -hex 32)
    setup_token=$(openssl rand -hex 20)
    sed -e "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=$db_password/" \
        -e "s/^STUDIO_SETUP_TOKEN=$/STUDIO_SETUP_TOKEN=$setup_token/" .env.example >"$temp"
    ln "$temp" .env
    rm -f "$temp"
    trap - EXIT
    echo "已生成 .env，请妥善备份。首位管理员初始化码见 STUDIO_SETUP_TOKEN。"
else
    echo "沿用已有 .env，未改动配置。"
fi
if [ "${1:-}" = --init-only ]; then exit 0; fi
docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 300 || {
    echo "启动未完成，请运行 docker compose ps -a 和 docker compose logs --tail=80 检查服务。" >&2
    exit 1
}
address=$(docker compose port frontend 8080)
echo "制片台已就绪。前端监听 http://$address/"
echo "首次使用时，请从 .env 读取 STUDIO_SETUP_TOKEN 并在网页创建管理员。"
