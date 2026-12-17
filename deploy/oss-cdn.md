# 织光 · 私有 OSS 和 CDN 部署

适用阿里云公共云地域、标准私有 Bucket、HTTPS 和阿里云 CDN A 类 URL 鉴权。织光默认使用本地磁盘，启动时不会创建云资源、迁移历史数据或发送测试文件。演示项目始终使用本地磁盘，请用普通项目验证 OSS 上传与 CDN 播放。

## 开通顺序

1. 在阿里云创建私有 Bucket，开启阻止公共访问。为织光配置专用 RAM 凭据，限在选定目录前缀内读取、写入、复制和删除对象。复制需要能读取源对象、写入目标对象。例示的资源范围为 `acs:oss:*:*:my-drama-media/drama-studio/*`，对应对象操作为 `oss:GetObject`、`oss:PutObject`、`oss:DeleteObject`、`oss:ListParts` 和 `oss:AbortMultipartUpload`。请根据实际 Bucket、前缀和加密策略调整。
2. 在服务端进程环境中提供 OSS_ACCESS_KEY_ID、OSS_ACCESS_KEY_SECRET，可选 STUDIO_CDN_KEY。重启服务读取新的环境变量。也可由管理员在 [存储与加速](http://127.0.0.1:5186/?view=storage) 填写。手填值保存在服务端 `.local/storage.json`，未加密，文件权限 0600，目录已排除出 Git。可用 STUDIO_STORAGE_CONFIG 换路径。只在本机或受信的 HTTPS 连接上管理。输入框留空保留已保存值，环境变量优先。
3. 选择阿里云 OSS，填写 Bucket 名、地域 ID 和前缀。地域示例为 `cn-hangzhou`，无需填写以 oss- 开头的 Endpoint。点击「测试 OSS 读写」会在 staging 下写入 6 字节、校验分段读取、删除测试对象，测试不保存设置。此步骤不会验证浏览器跨域、CDN、私有回源或生产带宽。
4. 在 Bucket 上只为实际前端来源建立 [CORS 规则](https://www.alibabacloud.com/help/en/oss/user-guide/configure-cross-origin-resource-sharing/)。本机默认来源为 `http://127.0.0.1:5186`，方法包括 POST、PUT、GET、HEAD，允许 Content-Type、Content-MD5 和 Range。生产域名需要另配。POST 使用 [OSS V4 表单签名](https://www.alibabacloud.com/help/en/oss/developer-reference/signature-version-4-recommend)，每个文件独立授权 20 分钟。
5. 对指定前缀的 `staging/` 建立临时对象过期和未合并分片清理规则，建议 2 天后清理以覆盖完整的 24 小时续传窗口，例如 `drama-studio/staging/`。不要把规则应用到 `media/` 或整个 Bucket。小文件网页直传成功后会尝试清理临时文件。AI 上传的临时对象会保留供重试，失败及中断的上传也需要靠这条规则回收。启用版本控制时请单独管理历史版本。
6. 打开直传并保存。先用小图测试预览和原图，再用短视频测试播放、拖动和审核。浏览器网络面板应显示上传文件的 POST 或分片 PUT 指向 OSS，织光只收到凭证和业务数据。后端仍会校验大小、按需读取内容进行解码、生成缩略图并使用 ETag 条件复制到正式对象。图片校验可能读取完整原图。私有下载先校验项目权限，再返回临时链接。未开启直传时普通文件表单通过后端写入 OSS。

## 验收分片与视频处理

超过 4 MiB 时，前端、MCP 和 Python 客户端使用 [OSS 分片上传](https://www.alibabacloud.com/help/en/oss/developer-reference/multipart-upload-using-oss-sdk-for-python-v2)。织光创建上传任务，为每片签发带 Content-MD5 的临时 PUT 地址，从 OSS 获取已传清单，合并后再将验证通过的对象[复制到正式目录](https://www.alibabacloud.com/help/en/oss/developer-reference/copyobject)。用超过 8 MiB 的测试视频中途暂停，再刷新并选择同一文件，确认已上传的片号不再重传。普通「测试 OSS 读写」不覆盖分片和跨域配置。

本地或关闭直传时，分片暂存在 MEDIA_DIR/.transfers，反向代理需允许至少 4 MiB 加表单开销，普通多文件表单还需放行整批体积。未合并及已合并的临时分片任务保留 24 小时，后台会定期回收。切换 Bucket、前缀或撤销凭据后，旧临时对象需依靠原 Bucket 的生命周期规则回收。

后台处理会将 OSS 原片完整下载到临时目录，封面和各档播放文件回写原 Bucket 和前缀。需保留原位置读写权限，预留服务端临时磁盘和计算资源。检查回片队列封面、各档画面与音轨、拖动播放、下载原片。核对 CDN 域名、签名和 Range 响应。

## 开启 CDN

- 在 CDN 控制台为 HTTPS 域名设置正确的 OSS 源站，保留完整对象路径，启用 [私有 Bucket 回源](https://www.alibabacloud.com/help/en/cdn/user-guide/grant-alibaba-cloud-cdn-access-permissions-on-private-oss-buckets) 和 [A 类 URL 鉴权](https://www.alibabacloud.com/help/en/cdn/user-guide/type-a-signing)。使用默认参数 auth_key。确认无签名访问被拒绝后，在织光的「存储与加速」中开启 CDN。
- 启用 [Range 回源](https://www.alibabacloud.com/help/en/oss/how-to-solve-the-problem-of-slow-playback-of-videos-uploaded-to-oss)，检查时间轴拖动后的分段请求。对象名按版本随机生成，适合缓存。鉴权地址的有效期在 CDN 控制台设置，页面中的秒数仅影响 OSS 预签名下载链接。建议覆盖正常审片时长。
- 在织光的「存储与加速」中填写加速域名，例如 `media.example.com`，不带协议和路径。配置与 CDN 一致的鉴权密钥。下载时核对跳转目标、图片和音频播放、视频拖动返回的 206 状态及重复访问的缓存命中。已签发的链接可能在到期前继续可用，请勿分享或记录完整链接。
- CDN 故障时关闭 CDN 开关，回到 OSS 临时下载地址。跨域配置有误可关闭直传，文件将由后端接收再存入 OSS。不会静默切换存储目的地。切回本地后新文件存本地，原云端素材仍由对应 Bucket 提供，请保留读取权限。跨 Bucket 更换凭据时需保证旧对象仍可读取。

## HLS 自适应播放验收

1. 织光的接口负责鉴权并返回播放清单。反向代理保留 /api/v1/versions/ 和 /api/v1/assets/ 路径，清单与签名跳转不要公开缓存。媒体文件用独立 UUID 区分版本，分档 MP4 同时供手动播放与 HLS 字节范围请求使用。
2. 为实际前端域名在 OSS 和 CDN 上配置跨域 GET、HEAD 和 Range 请求，允许浏览器读取 Content-Range、Content-Length、Accept-Ranges。经过跨域跳转时检查最终请求的 Origin、预检和返回头。媒体响应不要额外压缩或改写。签名链接只用于指定对象。
3. 打开新回片，选择「自动」，在浏览器网络面板确认 master.m3u8、分档 m3u8 正常返回。跳转到视频后半段，检查对应的字节范围请求返回 206，核对起止偏移与清单一致。再用不同带宽测试多档视频，确认声画同步、切回手动档位及原片可用。
4. 核对云端大小会产生对象元数据和分片清单请求。仅在需要时执行。若启用了 Bucket 版本控制，清理只移除应用使用的当前对象，历史版本仍可能产生费用。请按业务保留要求另行设置生命周期。

## 数据与容量

正式文件携带原存储位置，项目权限、分镜版本及回执仍由 PostgreSQL 管理。外部导入的原稿和旧版磁盘素材不自动搬迁。数据库、媒体、配置及凭据应分别备份。多实例需共享一致的配置和凭据。默认上传限制仍为单图 32 MB、音频 64 MB、视频 1024 MB，每批参考图最多 50 张、合计 256 MB。OSS 请求、临时对象存储、下载和 CDN 流量按云账号配置计费。
