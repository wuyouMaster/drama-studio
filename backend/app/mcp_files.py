"""Local media exchange. Each project key gets its own flat folder."""

import os
import stat
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

from mcp.server.fastmcp import Image
from mcp.server.fastmcp.exceptions import ToolError
from PIL import Image as PILImage
from PIL import ImageOps

from .media import IMAGES, MOVIES, SOUNDS

MEDIA = IMAGES | MOVIES | SOUNDS


def location(key_id: UUID):
    return Path(os.getenv("STUDIO_MCP_ROOT", Path.home() / "DramaStudio")) / str(key_id)


@contextmanager
def exchange(key_id: UUID):
    root = location(key_id)
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    except OSError:
        raise ToolError("交换目录不可用，请检查目录权限和符号链接") from None
    try:
        yield fd
    finally:
        os.close(fd)


def safe_name(name):
    return (
        name
        and not name.startswith(".")
        and Path(name).name == name
        and "\\" not in name
        and not any(ord(c) < 32 for c in name)
        and Path(name).suffix.lower() in MEDIA
    )


def available(key_id):
    with exchange(key_id) as fd:
        items = []
        for name in sorted(os.listdir(fd)):
            if not safe_name(name):
                continue
            try:
                item = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(item.st_mode) and item.st_nlink == 1:
                items.append({"name": name, "bytes": item.st_size})
        return items


@contextmanager
def upload_file(key_id, name, slot):
    suffix = Path(name).suffix.lower()
    valid = MOVIES if slot == "video" else SOUNDS if slot == "audio" else IMAGES
    if not safe_name(name) or suffix not in valid:
        raise ToolError("仅接受交换目录内与素材类型匹配的文件名，不能使用路径")
    limit = 1024 if slot == "video" else 64 if slot == "audio" else 32
    with exchange(key_id) as fd:
        try:
            source = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        except OSError:
            raise ToolError("文件不存在或无法访问，请先用 list_files 核对") from None
        with os.fdopen(source, "rb") as f:
            info = os.fstat(source)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ToolError("请使用普通文件，不支持链接")
            if not 0 < info.st_size <= limit * 1024**2:
                raise ToolError(f"请选择非空且不超过 {limit} MB 的文件")
            yield f


def save_download(key_id, temp, suffix, preview):
    if suffix not in MEDIA:
        raise ToolError("未知媒体格式")
    name = f"studio-{uuid4().hex}{suffix}"
    result = [f"已保存到交换目录，文件名为 {name}"]
    if preview and suffix in IMAGES:
        temp.seek(0)
        with PILImage.open(temp) as image, BytesIO() as buffer:
            image.thumbnail((1024, 1024))
            ImageOps.exif_transpose(image).convert("RGB").save(buffer, "JPEG", quality=85)
            result.append(Image(data=buffer.getvalue(), format="jpeg"))
    with exchange(key_id) as fd:
        dest = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
        try:
            with os.fdopen(dest, "wb") as out:
                temp.seek(0)
                while chunk := temp.read(1024 * 1024):
                    out.write(chunk)
        except BaseException:
            os.unlink(name, dir_fd=fd)
            raise
    return result
