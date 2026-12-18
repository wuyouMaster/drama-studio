# 织光生成执行器接入协议

[运行模式](#运行模式) · [报价](#报价) · [提交](#提交) · [回执和查单](#回执和查单) · [结果文件](#结果文件) · [本机验收](#本机验收)

织光按部署选择一个执行器。制作方在项目内发起三条候选，制片逐项或批量审批。每条候选独立报价、预留预算和结算。审核人员选定一条后，精制任务沿用该候选的种子，重新报价并等待审批。精制成片经制作人员确认后可提交回片审核。

## 运行模式

默认 `STUDIO_GENERATOR_MODE=local`。本地预演使用程序绘制的海港与帆船，若有参考图则取第一张，按提示词和种子确定取景和运镜。精制沿用同一输入重新渲染。临时对白保留在任务里。此模式仅用于排演制作流程，视频无音轨，不调用模型或外部服务。

| 参数 | 本地预演 | HTTP 执行器约定 |
| --- | --- | --- |
| `seconds` | 从镜头净帧数按 24 帧每秒换算，取整后限制在 2–10 秒，可编辑 | 使用提交的整数秒数。服务需按此时长输出，无法满足时拒单 |
| `draft` | 640 × 360 | 低清试拍，建议 360p |
| `final` | 1280 × 720 | 基于选定候选和参考图精制，建议至少 720p |
| 文件 | MP4、H.264、24 fps、16∶9 | 返回可播放 MP4，建议同一帧率和宽高比 |

HTTP 模式需要部署实现下列协议的执行服务。模型调用、供应商认证、计费与供应商状态转换由该服务处理。服务地址仅由织光后端配置。真实执行会将已批准的素材交给指定服务，并可能产生费用。内置演示项目只允许本地预演。

| 变量 | 用途 |
| --- | --- |
| `STUDIO_GENERATOR_MODE` | `local` 或 `http` |
| `STUDIO_GENERATOR_DRAFT_COST` / `STUDIO_GENERATOR_FINAL_COST` | 本地每条模拟费用，默认均为 0。适合验证预算和审批。真实报价取自 HTTP 服务 |
| `STUDIO_GENERATOR_URL` | 执行服务根地址，可以带固定路径前缀 |
| `STUDIO_GENERATOR_KEY` | 织光后端访问执行服务的 Bearer 密钥，使用无空格的可打印 ASCII |
| `STUDIO_GENERATOR_PAID` | HTTP 模式必须显式设为 `1`。关闭时不发送报价、任务、查单及取回请求 |
| `STUDIO_GENERATOR_LOOKUP` | 默认 `1`。服务不支持按内部请求号查单时设为 `0` |
| `STUDIO_GENERATOR_CALLBACK_BASE` | 可选。执行服务能访问的织光后端地址，留空时不下发回调地址和任务令牌 |

两端地址使用 HTTPS。本机联调允许 HTTP 回环地址。地址中不能有凭据、查询参数或片段。织光不会跟随重定向。所有发往执行服务的请求都使用 `Authorization: Bearer <STUDIO_GENERATOR_KEY>`。回调使用单独的任务令牌。两端都应关闭请求体及认证头日志。

## 报价

`POST /quotes` 接收 JSON。报价接口不得创建付费任务。织光仅发送当前任务 ID、阶段、时长和单位，审批前不发送提示词、对白或文件。

```json
{"id":"c7b2541c-dc66-4e3a-8c28-53825936f785","stage":"draft","seconds":2,"unit":"USD"}
```

返回 HTTP 2xx 和 JSON。以下报价为 5 美元。

```json
{"unit":"USD","quote":500}
```

`USD` 和 `CNY` 按分计，`POINTS` 按整点计。报价和实际费用均为 0 至 10¹² 的 JSON 整数。单位不匹配、`null`、字符串、小数、布尔值或网络异常均视为报价未知。审批和实际派发前再查一次价格。金额变化时暂停执行，等待重新确认。执行服务也应在受理时核对锁定报价，禁止自行涨价下单。

## 提交

`POST /jobs` 使用 `multipart/form-data`，并带 `Idempotency-Key: <spec.id>`。每个输出有独立的 UUID，请将它作为请求号。服务须对并发和重放去重，已受理的请求返回原单当前回执。同一 ID 的输入或文件不同应返回 409，不能覆盖原单或重复扣费。

| 表单字段 | 内容 |
| --- | --- |
| `spec` | `application/json` 文本字段，包含以下示例所列数据 |
| `reference-0.jpg` 等 | 可选。按顺序从 0 编号。扩展名支持 `jpg`、`jpeg`、`png`、`webp`。字段名即文件名 |
| `parent.mp4` | 精制时附带选中候选的原始视频。参考图与父件合计上限 128 MiB |
| `callback_url`、`callback_token` | 配置回调地址时成对发送。凭据仅可操作该任务，禁止转交给下游模型 |

```json
{
  "id":"c7b2541c-dc66-4e3a-8c28-53825936f785",
  "shot_code":"SC01-02",
  "stage":"draft",
  "seed":303,
  "seconds":2,
  "prompt":"暮色中的灯塔，缓慢推进",
  "dialogue":"灯亮了",
  "unit":"USD",
  "quote":500,
  "fingerprint":"b63d460972591df9862716ac025341fbe77bb225e4ed76dc7a0640687b795ebe",
  "parent_id":null,
  "parent_external_id":null
}
```

`fingerprint` 标识制作输入快照。精制时 `parent_id` 指向选中候选的内部请求号，`parent_external_id` 为其外部单号。服务应及时返回回执，长任务先返回 `running`。织光的连接超时为 5 秒，单次读写超时为 30 秒。JSON 响应最多 16 KiB。响应使用原始内容，不启用传输压缩。

## 回执和查单

提交响应、`GET /jobs/{id}` 的响应和任务回调采用相同的 JSON 结构。

```json
{"external_id":"exec-9021","seq":1,"status":"running"}
```

```json
{"external_id":"exec-9021","seq":2,"status":"succeeded","actual":500,"sha256":"b2957bdd327f14b225de12c847c3b3b80376f75837f8f75918c79bda6dc5ee35"}
```

- `external_id` 为服务侧唯一单号，匹配 `[A-Za-z0-9_.:-]{1,128}`。同一内部任务的外部单号保持不变。
- `seq` 为 1 到 2147483647 的整数，状态更新时递增。相同回执可重放，旧序号忽略。同序号内容冲突、终态变更或外部单号不一致会被拒绝。
- `status` 取 `running`、`succeeded` 或 `failed`。终态必须提供 `actual`，按报价单位填实际费用，无扣费时填 0。出现差额时转交制片核账。
- `sha256` 为可选的整份 MP4 文件摘要，64 位小写十六进制。建议成功时提供。织光取回后会计算文件摘要并核验已提供的值。

若提交后失联，织光按原请求号查单。无法确认受理结果或不支持查单时，保留预算并进入待核账，不自动重发付费请求。关闭查单的异步服务需要配置回调。无外部单号、回执和分片记录时，制片核实执行服务确未受理后，可填写依据确认未接单，释放预算。

回调用 `POST {callback_url}`，即 `POST /api/v1/execution/{id}/events`，请求头带 `Authorization: Bearer <callback_token>`。只发送上述回执字段。任务令牌自提交起有效一小时，撤销、过期、超出任务范围或相关授权失效时返回 401。撤销回调权限不会取消已受理的外部订单。

## 结果文件

执行服务可选择以下任一交付方式。

1. **织光取回**。成功回执后，织光向同一服务发起 `GET /jobs/{id}/file?external_id={external_id}`。服务返回 MP4 字节，最大 1 GiB。服务应校验两个编号属于同一任务。取回失败可单独重试下载。若候选后续须精制，请为候选和参考图预留 128 MiB 合计输入额度。
2. **执行服务分片回传**。使用与回调相同的任务令牌。先 `GET /api/v1/execution/{id}` 获取 `offset`，再 `PUT /api/v1/execution/{id}/result` 上传原始字节。每片不超过 4 MiB，文件不超过 128 MiB。请求头携带 `Content-Range: bytes 0-4095/8192` 和 `X-Content-SHA256: <整份文件摘要>`，区间两端均包含。响应 `offset` 是下一片的起点。中断时重新查询进度。重发已确认区间的相同内容不会重复写入。跳过区间、修改文件大小、摘要或已接收内容会返回 409。全部传完再发送成功回执。

## 本机验收

在仓库根目录运行以下测试。测试使用独立 PostgreSQL、合成素材和一次性回环服务，覆盖掉线查单、进程中断、乱序回调、断点回传、令牌失效、取回重试、精制与费用核对，不需要任何真实供应商密钥。

```sh
cd backend
.venv/bin/python -m pytest -q tests/test_generator.py tests/test_genhttp.py
```

若需单独联调，可在仓库根目录启动 [回环执行服务](../../scripts/pilot/generator_mock.py)。它只监听 `127.0.0.1`，在内存中保存模拟订单，退出后清空，单次表单上限 64 MiB。

```sh
export STUDIO_GENERATOR_KEY="$(openssl rand -hex 24)"
backend/.venv/bin/python scripts/pilot/generator_mock.py --port 8413 --scenario normal
```

在隔离的本机后端进程中使用同一个临时密钥，设置 `STUDIO_GENERATOR_MODE=http`、`STUDIO_GENERATOR_URL=http://127.0.0.1:8413` 和 `STUDIO_GENERATOR_PAID=1`，仅用于合成测试项目。两个进程需能访问同一个回环地址。脚本默认每条候选报价 500，精制 1500。`--scenario lost` 模拟接单后断线，`absent` 模拟接单前断线，`failed` 返回失败，`running` 保持生成中，适合由测试代码模拟推送回调。模拟服务本身不主动发送回调。
