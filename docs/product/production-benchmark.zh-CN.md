# 织光 · 四款影像制作工具的工作流评估

2026-12-17　｜　面向制片、导演、制作与工程　｜　[产品路线图](production-roadmap.zh-CN.md) · [试点验收清单](pilot-checklist.zh-CN.md)

**建议把下一次正式发布的目标定为让一支团队完成一集可追溯的交付。** 制片能知道哪镜卡住、卡在谁手里。制作能拿到正确的一套参考资料。导演能看到上一版的问题是否解决。剪辑能取到签发时确认的原片。先在这四个交接点投入，能直接减少错版、漏改和重复制作。

[织光实测](#baseline) · [Kitsu](#kitsu) · [Jellyfish](#jelly) · [FreeFrame](#free) · [IV Studio](#iv) · [五个产品取舍](#decisions) · [复测方法](#method)

## 研究范围与证据

| 对象 | 本次实际做过的事 | 证据边界 |
| --- | --- | --- |
| [织光 c98513b](https://github.com/wuyouMaster/drama-studio/tree/c98513bb47d980acb35a198c81641629cd18ca10) | 临时 PostgreSQL、Chromium 和 MCP 回归。另建五个身份并发提交，查阅回片和采用权限 | 虚构演示与合成文件。未测真实团队规模、云端带宽或长时间压力 |
| [Kitsu v1.0.87 源码](https://github.com/cgwire/kitsu/tree/v1.0.87) · AGPL-3.0 | 本机独立 Docker 试用环境，在网页建项目、设 24 fps、批量建镜、打开批量任务弹窗 | 镜像与源码标签分开核对。已确认容器 Zou 1.1.10，未断言镜像前端版本。角色排期、客户演示及全流程发布依据官方手册 |
| [Jellyfish v1.1.1](https://github.com/Forget-C/Jellyfish/tree/v1.1.1) · Apache-2.0 | 浏览器挂载原候选关系组件与绑定函数，替换、解除、重新采用场景 | 模拟字段目录、按钮外层、文案和可连接规则。未启动 MySQL、对象存储和生成服务 |
| [FreeFrame v1.24.1](https://github.com/Techiebutler/freeframe/tree/v1.24.1) · MIT | 在浏览器键盘操作原划像分界组件，执行对比时间换算函数 | 未测两路实际视频解码、客户外链或剪辑软件导入 |
| [IV Studio v1.2.7](https://github.com/hollisorg/iv-studio/tree/v1.2.7) · MIT | 挂载付费确认窗，运行报价分组与审批逻辑，观察确认和取消调用 | 余额与队列为模拟数据。未安装 Electron 客户端、连接 GPU 或发生真实扣费 |

下文的「实测」仅指上表的操作。「资料」指项目自己的说明、源代码和版本记录。「建议」是织光的产品决定草案。未对四款产品的吞吐、完整权限或稳定性进行横向排名。

<a id="baseline"></a>
## 1　织光现在能否支撑一支团队

[现有使用说明](../../README.md)已涵盖项目角色、制作看板、分镜与参考图、回片、返工、断点续传、HLS 和 AI 接口。隔离浏览器回归共 12 项，其中 10 项通过，2 项因未接入私有 V10 工程跳过。HTTP 和 stdio MCP 专项均通过。以下用例另外执行，不能从常规回归通过推断生产就绪。

| 交接点 | 本机结果 | 对生产的意义 |
| --- | --- | --- |
| 同集不同镜头同时写意见 | 审核与制片持同一集修订号，分别提交 B03 与 A01，一条 200、一条 409。两轮均复现 | 仅追加意见也会更新整集修订。冲突保护有价值，但两人处理独立镜头时会产生不必要的重试。见 [guard 与 lock_episode](../../backend/app/studio.py)、[decide](../../backend/app/feedback.py) |
| 手动创建普通视频任务 | B03 新任务未附新视频、未绑定旧版，开始制作、提交验收、验收通过均返回 200 | 看板完成数不能代表交片数。允许文字类任务，视频类要有具体版本。见 [任务状态转换](../../backend/app/tasks.py) |
| 返工和复审 | 一键通过并采用 B03 V2 后，原返工任务变成已完成。另退回 A01，未填负责人也成功，任务为待开始且负责人为空 | 保留复审联动。把未分配退回列入制片待认领，设接手期限 |
| 谁能定版 | 制作和只读角色直接执行「通过并采用」均为 403。审核通过后，制作通过素材接口取消、再恢复采用均为 200 | 符合现有素材协作规则。须把可变的工作采用和正式签发分开，剪辑交付不能跟着工作区变化。见 [素材切换](../../backend/app/media.py) |
| 时间码 | 给 5 秒演示片通过 API 提交 60 秒标记，返回 200 | 网页从当前播放位置取值，服务端仍要按片长校验，区分时间点、区间与全片意见 |
| 项目可见范围 | 只读角色的回片接口一次返回两集共 66 镜。制作可读取另一镜的媒体片段，移出项目后再次取片和读审片队列均为 403 | 当前适用于项目内部共享。临时外包不能当作普通制作成员，客户也不能当作项目只读成员。该测试未覆盖已签发的 CDN 地址 |

**代码复核。** [分镜关联](../../backend/app/models.py)保存资源身份和依据，[审片队列](../../backend/app/feedback.py)读取当前参考资料。历史回片缺少一组不可变的具体参考图、台词和执行参数。[对比页](../../frontend/src/Screening.tsx)已提供两个播放器，主播放器记录时间，尚缺统一对齐和逐条问题复核。[转码](../../backend/app/playback.py)有持久化状态和互斥锁，同库目前串行处理。任务与回片接口按项目取全量数据。大项目下先测量再扩容。

<a id="kitsu"></a>
## 2　Kitsu　把制片决策放到镜头与工序的交叉处

**实测。** 空项目页用五项清单串起个人资料、同事、项目、镜头和首次派工。新建项目有九段设置，包含模板、帧率、比例、分辨率、日期、资产工序、镜头工序、状态和资产类型。试建一个短片，选概念设计、动画、角色等配置后进入资产页。进入镜头页建立 SQ01，批量模式填 B010、3、10，提交前看到 B010、B020、B030。成功后显示创建数量，下一组从 B040 开始。回到列表已看到三镜及 TODO。添加任务时可选筛选范围或整部制作，可补齐缺少的任务。[建项逻辑](https://github.com/cgwire/kitsu/blob/v1.0.87/src/components/pages/production/NewProduction.vue) · [镜头弹窗](https://github.com/cgwire/kitsu/blob/v1.0.87/src/components/modals/ManageShotsModal.vue)

| 角色与操作 | 资料核对 | 织光怎样落地 |
| --- | --- | --- |
| 制片拆解与派工 | [三栏拆解](https://kitsu.cg-wire.com/guides/production/breakdown-casting/)中按场选镜、查看已用素材、批量关联。点[工序格](https://kitsu.cg-wire.com/guides/production/assign-tasks/)看责任人，可多选派工 | 保留现有单镜精修页，另加可筛选的镜头表。选 12 镜时明确列出要新建、会跳过、需确认改派的数量与名单 |
| 美术交接 | [Ready For](https://kitsu.cg-wire.com/guides/production/manage-assets/)将资产工序的完成情况映射到镜头可否开工 | 「2/3 就绪」点开即见待确认定妆和负责人。空关联分「未检查」与「确认无需资产」。允许制片记录例外理由 |
| 制片排期 | [合同节点与生产排期分开](https://kitsu.cg-wire.com/guides/scheduling/schedules/)，[估算](https://kitsu.cg-wire.com/guides/scheduling/estimates/)可和实际投入比较 | 先给出截止日、阻塞时长、个人在制量和已知冲突。采集工时前不承诺精确预测完工日期 |
| 导演与客户 | [发布预览](https://kitsu.cg-wire.com/guides/review-publishing/publish/)将状态与版本放在一起。[待审与画批](https://kitsu.cg-wire.com/guides/review-publishing/review/)可直接定位帧。[播放清单](https://kitsu.cg-wire.com/guides/review-publishing/playlist/)能逐镜或整段看，区分内审外审 | 导演打开「待我审」直接从上次位置继续。外部意见由制片整理为执行问题，保留引用，制作方不必看到客户原话 |
| 外包与自动化 | [角色](https://kitsu.cg-wire.com/guides/team-management/team-roles/)支持按指派收窄范围。[Bot](https://dev.kitsu.cloud/guides/bot-automation)有独立身份、角色与停用机制 | 让外包只见授权任务和所需参考版本。AI 留下执行者与人类发起人两条记录，延期和撤权均可查 |

**取舍。** 织光保留快速建项，默认给出可修改的轻量模板，专业参数按需展开。Kitsu 手册提示同项目客户之间有可见性边界，不能直接套用一套客户角色。织光应按收件人发布固定清单。其[官方容器](https://github.com/cgwire/kitsu-docker)只用于试用，生产参考[部署](https://dev.kitsu.cloud/self-hosting/setup.html)和[备份](https://dev.kitsu.cloud/self-hosting/backup)文档。

<a id="jelly"></a>
## 3　Jellyfish 水母　让团队知道这一镜究竟用了哪张图

**组件实测。** 模拟已采用站台 V1、已连接 V2。按钮预告从 V1 换到 V2，点击后绑定只剩 V2。再次点击解除，绑定为空，候选仍可重选。这个操作把「可选」和「已用」分开。见[候选按钮](https://github.com/Forget-C/Jellyfish/blob/v1.1.1/front/src/pages/aiStudio/generationCanvas/DesignCandidateRelations.tsx)与[替换逻辑](https://github.com/Forget-C/Jellyfish/blob/v1.1.1/front/src/pages/aiStudio/generationCanvas/designRelationRules.ts)。

1. **从原文拆场。** [原文与场次](https://github.com/Forget-C/Jellyfish/blob/v1.1.1/site/content/docs/guide/chapter-and-scene-versions.md)关联，拆并时预览保留、退出、未分配的范围。织光先让场次保存剧本修订和引用段，改稿时列受影响镜头，不按镜号覆盖工作稿。
2. **选择参考。** [场次参考](https://github.com/Forget-C/Jellyfish/blob/v1.1.1/site/content/docs/guide/scene-references.md)将创建资产和选用分开，关联失败只补关联。织光应在镜头侧栏区分人物定妆、场景、道具、首尾帧，显示用途和版本。上镜尾帧被下镜使用时保留明确来源。
3. **处理取舍。** [分镜工作台](https://github.com/Forget-C/Jellyfish/blob/v1.1.1/site/content/docs/guide/sequence-workflow.md)在卡片和任务中心展示待确认问题，允许接受、拒绝、另提意见。把它用于「AI 建议改台词」「定妆已经换版」。显示原内容、建议、影响范围，人工改过的字段重新核对。
4. **确认后才执行。** [画布架构](https://github.com/Forget-C/Jellyfish/blob/v1.1.1/docs/development/architecture/generation-canvas.md)区分候选、实际输入与受理时的执行依据。织光交给外部制作前固定镜头要求和引用，回片时发现上游改变就标待复核，不能悄悄把新参考图写进旧版本。
5. **恢复出错步骤。** [执行与历史](https://github.com/Forget-C/Jellyfish/blob/v1.1.1/site/content/docs/tools/generation-canvas.md)保留失败状态和既有正式结果。批次中一个模型失败，其他镜继续，重试只补失败项。该版本自由画布 MCP 使用部署级凭据，织光继续保留项目密钥，再增加任务范围和有效期。

**取舍。** 用户当前最常见的决定是「用哪版、换了影响谁」。先用侧栏、版本差异和影响清单，确认团队确有复杂分支需求后再投入节点画布。

<a id="free"></a>
## 4　FreeFrame　让异地同事准确复现导演指出的问题

**组件实测。** 在原划像分界组件上按 Shift 加右方向键，位置从 50% 到 60%，再按左方向键到 59%。在独立时间函数中，B 版延迟 0.5 秒时，共用时间轴的 1.5 秒对应 B 版 1 秒。总长 5 秒时，这条批注应落在 30% 处。24 fps 下从 1 秒移到下一帧，目标取帧中点 1.0625 秒。[分界组件](https://github.com/Techiebutler/freeframe/blob/v1.24.1/apps/web/components/review/compare/wipe-viewer.tsx) · [时间换算](https://github.com/Techiebutler/freeframe/blob/v1.24.1/apps/web/lib/compare-time.ts)

- **先对齐，再判断。** [同步对比](https://github.com/Techiebutler/freeframe/releases/tag/v1.24.0)让并排与划像共享位置。建议织光默认并排，单一播放键，左右音轨择一，支持首尾留白、单侧偏移和复位。滑杆获焦时方向键只移动分界，输入意见时不触发播放快捷键。画批先限于单画面或明确选中的一侧。
- **把审片现场传给下一人。** [对比链接](https://github.com/Techiebutler/freeframe/releases/tag/v1.21.0)固定版本组合。织光应记录左右版本 ID、当前时刻、偏移、画面模式和问题 ID。后来上传 V3，旧链接仍落到 V1/V2，换一对版本后不能沿用旧偏移。
- **分开记录每个人的判断。** [多人审批](https://github.com/Techiebutler/freeframe/releases/tag/v1.23.0)提供每人对每版的意见。织光可把导演、美术和客户意见区分为阻塞、建议与已复核。客户通过仅记录客户判断，签发权留在项目内部。
- **移动端给画面留空间。** [移动审阅](https://github.com/Techiebutler/freeframe/releases/tag/v1.14.0)用可伸缩的评论区。织光竖屏优先一版全宽、下方问题抽屉，横屏才并排。正在输入时保留草稿与暂停位置。
- **把意见带到剪辑台。** [导出格式](https://github.com/Techiebutler/freeframe/blob/v1.24.1/docs/comment-export.md)覆盖 CSV、EDL 和剪辑工程交换文件。[时码更新](https://github.com/Techiebutler/freeframe/releases/tag/v1.16.0)优先读源时码。织光先导出逐版 CSV 与交付清单，再用带帧号样片验证目标软件。恒定帧率与可变帧率分别验收。

**取舍。** 参考[权限架构](https://github.com/Techiebutler/freeframe/blob/v1.24.1/docs/architecture.md)做反向测试。织光对客发布固定版本，默认限时、只读、关闭原片下载。恢复回收站或旧备份时，外链保持停用。已被下载的文件无法通过撤权收回，必须提前限制下载。

<a id="iv"></a>
## 5　IV Studio　让导演在昂贵的制作开始前做选择

**组件实测。** 在[确认弹窗](https://github.com/hollisorg/iv-studio/blob/v1.2.7/src/renderer/src/components/PaidConfirm.jsx)传入两笔模拟任务。B03 报价 5 美元、对应余额 9 美元，B05 需要 30 点、对应余额 20 点。界面只请求批准一镜，确认调用只含 B03。另一次按 Esc，两个模拟队列项均收到移除调用。见[确认流程](https://github.com/hollisorg/iv-studio/blob/v1.2.7/src/renderer/src/paidConfirm.js)与[分组算法](https://github.com/hollisorg/iv-studio/blob/v1.2.7/src/service/queuemath.js)。这只证明前端如何作决定，不证明服务端对账或多人预算一致性。

1. [六步创作](https://github.com/hollisorg/iv-studio/blob/v1.2.7/README.md#projects-a-short-film-in-six-steps)把故事、选角、拍摄准备和制作分开。草图配台词先连播，再判断是否值得精做。织光可先用已有首尾帧、临时音轨、净帧和镜号做一条可跳转的预演，缺片用等时占位，避免节奏被压缩。
2. [候选与资料库](https://github.com/hollisorg/iv-studio/blob/v1.2.7/README.md#library)让人能从结果回查生成设置。建议把同一轮低清试拍放在一组，只有明确选中的候选才进入精制任务。保留原模型版本、种子、参考图、耗时和费用来源，不保证不同供应商能逐像素复现。
3. [近期版本](https://github.com/hollisorg/iv-studio/releases/tag/v1.2.7)强调失败定位和保护使用中的文件。织光在镜头上展示失败步骤、可重试动作和原始任务编号。供应商已接单但回执不明时先查单，不能一键再付一次。
4. [本地 Agent](https://github.com/hollisorg/iv-studio/blob/v1.2.7/README.md#agents-mcp)贴近制作现场。团队场景还需补执行身份、项目和任务边界、预算预留、人工签发以及审计。外部生成器只上报产物时，费用标注来源与可信度，不把未知值记成零。

**取舍。** 第一阶段兼容多种外部工具交片。后续只接一个可查询状态、可对账的执行器试点。原生剪辑器、训练平台和大规模供应商目录暂缓。

<a id="decisions"></a>
## 6　把四种设计合并到同一条生产线

| 决策 | 能借鉴的交互 | 织光应保持的边界 | 看什么结果 |
| --- | --- | --- | --- |
| 一镜能开工吗 | Kitsu 工序格 + 水母明确选用 | 资产存在与指定版本获批分开 | 开工后才发现缺参考的镜数 |
| AI 可以做什么 | 水母待确认 + IV 逐项报价 | 方案同意、花钱、提交、采用分四次授权 | 错误覆盖数、重复收费数 |
| 导演该看哪版 | Kitsu 待审列表 + FreeFrame 固定对比 | 未就绪原片可受限预览，签发必须有可校验原片 | 交片至首次有效反馈的时长 |
| 返工是否解决 | FreeFrame 定位 + 织光已有重交关联 | 逐项复核，重交本身不算解决 | 复审后同一问题再次退回比例 |
| 发给谁、发哪版 | Kitsu 播放列表 + FreeFrame 对外审阅 | 收件人、固定版本集合和下载权限独立，工作采用不能改变已签发包 | 错版、越权、丢失交付件均为零 |

<a id="method"></a>
## 7　怎样复测

- 基于上方织光提交导出干净副本，使用独立数据库、媒体目录和空导入目录。[浏览器脚本](../../scripts/test-studio.py)自建合成媒体并跑 MCP、演示、团队和双语用例。排除真实 V10 项目，禁止将演示截图或测试数据库上传到公共仓库。
- 扩展验证用管理员、制片、制作、审核、只读五个会话。导入演示后，两人先读取同一版队列，同时向 B03、A01 提交不同意见。再通过 B03 V2，另建视频任务直至验收。由制作尝试切换采用，在 A01 提交越界时间，退回但留空负责人，最后移除制作成员并复取同一素材片段。
- Kitsu 使用一次性 ARM64 官方试用镜像，摘要前缀 07d5e5989c6a，浏览器仅访问回环端口。另三款的测试在 Chromium 内挂载所列原组件，外部服务调用由本地测试替身接收。组件测试不包含原站整体样式、导航、服务端鉴权或真实结算。
- 结果是产品调研记录。试点准入、指标和回退动作见[路线图](production-roadmap.zh-CN.md)，每轮在[验收清单](pilot-checklist.zh-CN.md)副本填入环境、证据和结论。
