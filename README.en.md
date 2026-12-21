# <img src="frontend/public/zhiguang.svg" alt="" width="40" height="40" align="absmiddle"> Drama Studio

[简体中文](README.md) · **English** · `v0.9.0` · [![CI](https://github.com/wuyouMaster/drama-studio/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wuyouMaster/drama-studio/actions/workflows/ci.yml) [![License MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

Drama Studio (织光) is a self-hosted, **AI-native platform for video production and collaboration**. Use it for films, animation, commercials and short-form series.

Plan shots, link reference images and assign tasks. AI tools can read storyboards and deliver media through OpenAPI or MCP. Review takes side by side, leave timecoded notes, track revisions and choose the final take.

The interface starts in Simplified Chinese. Select **EN** on the sign-in page or in the workspace header to use English. Select **中文** to switch back. Your browser remembers the choice and applies it to other tabs on the same site. Titles, dialogue, prompts and review notes stay in their original language.

## Contents

| Goal | Sections |
| --- | --- |
| Get started | [Interface preview](#interface-preview) · [Docker quick start](#docker-quick-start) · [Local development](#local-development) · [Accounts and roles](#accounts-and-roles) · [Demo project](#demo-project) |
| Plan and produce | [Projects and uploads](#projects-and-uploads) · [Storyboards and versions](#storyboards-and-versions) · [Shot overview and media library](#shot-overview-and-media-library) · [Assets and shot links](#assets-and-shot-links) |
| Work together | [Video review and revisions](#video-review-and-revisions) · [Tasks and progress](#tasks-and-progress) · [Team schedule and my workspace](#team-schedule-and-my-workspace) |
| Review and handoff | [Issue review and scene playback](#issue-review-and-scene-playback) · [Releases and delta delivery](#releases-and-delta-delivery) · [Vendors and clients](#vendors-and-clients) · [Annotations and markers](#annotations-and-markers) |
| Manage media | [Resumable uploads and transcoding](#resumable-uploads-and-transcoding) · [HLS playback](#hls-playback) · [Media management](#media-management) · [Storage and CDN](#storage-and-cdn) |
| Connect AI tools | [AI generation and costs](#ai-generation-and-costs) · [OpenAPI and project keys](#openapi-and-project-keys) · [AI integration center and official skills](#ai-integration-center-and-official-skills) · [Native plugin setup and maintenance](#native-plugin-setup-and-maintenance) · [MCP server](#mcp-server) · [Codex example](#codex-example) |
| Develop and maintain | [Data and imports](#data-and-imports) · [Run the backend](#run-the-backend) · [Run the frontend](#run-the-frontend) · [Testing](#testing) · [GitHub Actions](#github-actions) · [License](#license) |

**Guides**　[Deployment and backups](deploy/docker.md) · [Environment template](.env.example) · [OSS and CDN](deploy/oss-cdn.md) · [AI integration guide](backend/app/guide.md) · [Production roadmap](docs/product/production-roadmap.zh-CN.md) · [Pilot checklist](docs/product/pilot-checklist.zh-CN.md) (supporting documents in Chinese)

## Interface preview

Switch between projects and check which episodes need artwork or video review. In *Tide Line*, 32 of the 36 shots in episode 1 have both frames ready. Select **Storyboard** to [inspect individual shots and linked assets](#storyboards-and-versions).

![Drama Studio workspace for Tide Line with a project list, task progress, pending reviews and two episodes in production](docs/screenshots/workspace-en.png)

Follow shot B03 in episode 1 through [location references](#assets-and-shot-links), [take comparison](#video-review-and-revisions), [rework tracking](#tasks-and-progress) and [transcoding](#media-management).

*These screenshots show Drama Studio with fictional projects, demo accounts and AI-generated artwork.*

## Docker quick start

Install Git, Docker, the Compose plugin with support for `up --wait --wait-timeout`, a POSIX shell and OpenSSL. Start Docker, then run the following commands.

```sh
git clone https://github.com/wuyouMaster/drama-studio.git
cd drama-studio
./scripts/deploy.sh
```

If you have already cloned the repository, run `./scripts/deploy.sh` from its root. The script creates a private `.env` with random credentials if the file is missing. It builds both images, starts PostgreSQL, runs migrations and waits for all three services to pass their health checks. Subsequent runs keep your configuration and data volumes.

1. Open [Drama Studio](http://127.0.0.1:8080/). Copy the value of `STUDIO_SETUP_TOKEN` from your local `.env` into the setup code field (初始化码) and create the first administrator.
2. The workspace starts empty. Select **Import demo project** to [try Tide Line](#demo-project), or select **New project** (＋ 新建项目), enter the project name and first episode title, then [upload your first shot](#projects-and-uploads).
3. To change the port or domain before deployment, run `./scripts/deploy.sh --init-only`, edit `.env` and run the deployment script. See the [deployment guide](deploy/docker.md) for team access, HTTPS, upgrades and troubleshooting.

| Service | Docker | Local development |
| --- | --- | --- |
| Workspace | [Open port 8080](http://127.0.0.1:8080/) | [Open port 5186](http://127.0.0.1:5186/) |
| AI schema | [OpenAPI](http://127.0.0.1:8080/api/v1/ai/openapi.json) | [OpenAPI](http://127.0.0.1:5186/api/v1/ai/openapi.json) |
| MCP over HTTP | `http://127.0.0.1:8080/api/v1/mcp` | `http://127.0.0.1:5186/api/v1/mcp` |

> **Protect your data.** By default, Docker publishes the web port on localhost and stores the database and media on separate named volumes. [Back up your data and settings](deploy/docker.md#备份) before maintenance. `docker compose down -v` deletes those volumes.

## Local development

Install uv, Python 3.12, Node.js 22.12+ and npm. Run `./scripts/dev.sh` from the repository root, or double-click `启动织光.command` on macOS. Open the [development workspace](http://127.0.0.1:5186/).

The script reuses an existing service when available. Close the terminal or press Ctrl+C to stop services started by the script. The frontend uses port `5186` and the API uses `8100`. Override them with `WEB_PORT` and `API_PORT`. Local development and Docker maintain separate data stores.

## Accounts and roles

On first launch, set an administrator name, username and password of at least 10 characters on the host machine. Docker also requires the setup code. Save these credentials before opening access to your team. There is no preset password, public registration or email recovery.

An administrator can open **Team → Add member** (团队权限 → 新增成员), set a temporary password and assign a role per project. New accounts start without project access. Members must change their password on first login and after a reset. Sessions last 12 hours and are shared across tabs in the same browser profile. Disabling an account or resetting its password invalidates existing sessions.

| Role | Permissions |
| --- | --- |
| Administrator (管理员) | Access all projects, create projects and manage accounts, passwords and access |
| Producer (制片) | Manage projects and episodes, edit production content, review takes and manage tasks |
| Creator (制作) | Edit shots and assets, upload and select media, comment and work on tasks or revisions |
| Reviewer (审核) | Comment, approve or return takes, assign revisions and perform assigned tasks |
| Viewer (只读) | View the project, media and progress, and manage personal notifications and password |

A member can have different roles in different projects. All members can read the media in their project, regardless of task assignments. Removing or disabling a member preserves history and revokes their project keys. Open tasks they can no longer perform appear under **Unassigned** on the task board.

Administrators can grant **Release permission** to an active producer per project. A role change or account deactivation removes that permission. Authorized producers can issue and withdraw releases in **Delivery center**. Administrators must document the reason for an override. Producers and administrators can open **Production log** from the project overview to inspect grants, uploads, review decisions and working selections.

## Demo project

1. **Import.** As an administrator, select **Import demo project** in the empty workspace or below the project list. This creates one copy of *Tide Line* in the current interface language, with 2 episodes, 66 shots, 16 assets and 24 tasks. Importing again opens the existing copy and preserves edits.
2. **Review.** Select **Start with shot B03 in episode 1** to check linked assets. In **Video review**, open B03 V2, select **Compare versions**, then **Approve & select** to finish the review. Each five-second silent clip pairs two of six stills depicting fictional characters and locations.
3. **Clear.** An administrator can select **Clear demo project** and confirm to permanently delete the demo, including its uploads, edits and project keys. Other projects, accounts and the MCP exchange directory stay intact. Demo media always stays on the server’s local storage, leaving site-wide OSS settings unchanged.

[Back to contents](#contents)

## Projects and uploads

1. **Create a project.** As an administrator, select **New project**. Enter a first episode title to open the upload screen immediately. For a standalone film or commercial, name the first episode “Main film” and keep all shots there. You can also create episodes later under **Episodes** → **New episode**. Episode numbers stay reserved after archiving.
2. **Add a shot.** Choose **Upload shots** → **New shot** beside an episode. Enter the scene and shot codes, then select or drop a start frame, end frame, video or audio file. Submit files separately or together. A failed submission leaves no partial shot. To start with a script, choose **Add shot**.
3. **Add a version.** From a shot, **Upload shots** defaults to adding a version and keeps previous files. Submit revisions for an open request through **Video review**.
4. **Create shots in bulk.** **Batch upload** creates one shot per video in selection order. Review the suggested unique codes and durations. The app estimates duration at 24 fps and defaults to 96 frames if it cannot read a valid duration. If a file fails, remove it and continue. Completed shots remain saved.

| Media | Supported formats | Limit per file |
| --- | --- | --- |
| Start frames, end frames and references | PNG, JPEG, WebP | 32 MiB |
| Audio | WAV, MP3, M4A, OGG | 64 MiB |
| Video | MP4, WebM | 1 GiB |

## Storyboards and versions

Select a scene and shot to see the first and last frames side by side. The top row opens **Assets**, **Video review** and the **Task board**. The toolbar below shows the current shot code and lets you edit the shot, compare versions or upload media.

![Shot B03 in episode 1 with timecodes, both frames and links to Lan Xu and the coastal railway](docs/screenshots/storyboard-en.png)

<details>
<summary>View the mobile storyboard toolbar</summary>

Tap **…** to link assets or edit the scene. Producers and administrators can also assign tasks here. The upload and **Add shot** buttons stay on the right.

<img src="docs/screenshots/mobile-en.png" width="320" alt="Mobile storyboard with More actions open and the upload and Add shot buttons visible">

</details>

- **Edit shots.** Open **Storyboard**. You can create a scene while adding a shot. Scene and shot codes accept Latin letters, digits, underscores and hyphens. New shots go at the end of a scene. Reorder them within the scene or restore removed shots from **Removed**.
- **Adjust timing.** Each episode starts at frame zero on a 24 fps timeline. Editing duration or order recalculates in and out points. Changes to dialogue, speakers, timing or sync offsets flag the dialogue for retiming. Changing the design or frames hides outdated trial workflows. Update subtitles, recordings and generated media separately.
- **Compare versions.** Open **Versions** to compare, download and select files by type. The first start frame, end frame and audio file become active automatically. Video requires approval. Project totals exclude removed shots. On a revision conflict, keep your edits and check the latest changes before resubmitting.
- **Review the original.** [Importing a V10 delivery](#data-and-imports) creates editable episodes by chapter and retains the original board and documents as read-only references. Select **Edit draft** to open the corresponding draft. Add `original=1` to the original board’s query string for a review-only layout.

Use **← / →** to step through shots and **Space** to play or pause the storyboard. Playback highlights the start and end frames in sequence for each shot’s duration. Start video and audio manually. Search by shot code, character, dialogue, scene or description. Changing scenes clears the search and filters. Click a thumbnail to open its original. Blocking references count as missing artwork, and reused images count once.

## Shot overview and media library

Open **Shot overview** from the project home page. Filter by episode, scene or production status, or search shot codes, characters, action and dialogue excerpts. Totals count active shots in working copies of unarchived episodes. The read-only original remains available separately. Select a shot to open its scene or choose **View media** to see its files.

The **Media library** brings together all shot versions, asset references, original attachments and supporting production files. Filter by type, episode or source, preview and download files, or follow a link back to a shot. Counts reflect entries, so a file used in multiple versions can appear more than once.

Choose **Upload production files** to attach review stills, audio stems, subtitles, workflows or production sheets to a project, episode or shot. Each batch accepts up to 50 files totaling up to 1 GiB. Uploads with the same target, label, type, filename and contents are skipped. Attachments leave selected versions unchanged. Use the shot editor for video submissions that need review or resumable upload.

## Assets and shot links

Administrators, producers and creators can build a library of characters, locations and props before creating any shots.

Nine shots across two episodes share the **Coastal railway** location. Select it to check reference images and continuity notes, then choose **Ep. 1 · B03** to open that shot.

![Six locations in the Tide Line asset library with reference images, continuity notes and links to shots](docs/screenshots/assets-en.png)

| Goal | How to do it |
| --- | --- |
| Give one asset several references | Choose **Add asset**, enter a name, description and continuity notes, then select or drop images under **Upload references**. You can add images later. Adding more images preserves the current cover. |
| Create one asset per image | Use **Batch create**. Edit the suggested names, types and codes before submitting. Each batch supports up to 50 images and 256 MiB total. A validation error prevents the entire batch from being saved. |
| Link one asset to many shots | Choose **Link shots** in the asset details. Filter by episode, scene, code or description. Select all applies only to the current results. |
| Link several assets to a shot | Open **Linked assets** in the draft, choose or create records, then click **Save links**. Links survive shot renaming and asset archiving and restoration. |

Leave the code blank to generate a unique project code starting with `P`, `L` or `D`. Custom codes accept Latin letters, digits, underscores and hyphens. V10 imports flag inferred props as **Unverified**. Confirm or remove these links in the draft. Manual decisions survive restarts.

## Video review and revisions

Shot B03 originally opened on a wide view of the train. The revised take opens on Lan at the window. Select **Compare versions** to see V2 on the left, V1 on the right and the original rework request below.

![Side-by-side review of the revised interior shot and the original wide shot for B03](docs/screenshots/review-en.png)

1. Open **Video review** (回片审核) and choose an episode and shot. New takes await review while the selected version stays active. The queue counts submissions by version and missing submissions by shot.
2. Compare the take with the storyboard and references. Select **Mark current time**, choose a category, write a note and click **Add note**. Notes show the signed-in author. Click a timestamp to jump to that point in the take.
3. **Approve** (通过) keeps a take as a candidate. Creators and producers can select an approved take. Producers and administrators can also use **Approve & select** (通过并采用) in one step. **Request rework** (退回返工) requires a reason and lets you set an owner and priority. Returning the active take clears its selection.
4. In **Rework**, start, reassign or withdraw a revision request. Upload the replacement to the original task with a description of the changes. The previous version keeps its notes. Review the replacement using **Compare versions** and **Original notes**.

Multiple people can add notes to the same version or different shots simultaneously. Time markers must fall within the source video. Edits to other shots no longer invalidate a shot decision. If a decision conflicts with a newer edit, the review page keeps the draft and shows the current state for confirmation.

Submitters cannot approve their own delivery or withdraw its rework request. AI deliveries count as submissions by the key owner. An administrator can review their own work only if no other active reviewer, producer or administrator has completed password setup. The production log marks this as solo approval.

## Issue review and scene playback

- **Follow each issue.** Reviewers can flag a new or existing note as a blocker. Suggestions stay optional. On the replacement take, respond to each blocker. Reviewers can verify the fix or request changes. Waiving or reopening a blocker requires a reason. The history records who acted, when and on which take. Open blockers prevent approval, selection and release of the shot.
- **Align two takes.** In **Video review**, choose **Compare takes** or **Compare versions**. A controls playback and markers. B stays muted. A B offset of `0.5` aligns A at 1.5 seconds with B at 1 second. **Copy comparison link** preserves both takes, the offset and the position for other project members. Changing the pair resets the offset.
- **Play scene.** Choose a scene and use either **Selected or latest** or **Selected only**. The player holds the opening order and takes for this screening. Missing shots occupy their planned duration. Pause and use **Mark note** to attach feedback to the current take at its local time. Use **Return to marker** to check the frame.

## Releases and delta delivery

1. Open **Delivery center** and create a manifest. Select the episode and audio policy. Embedded or separate audio is required by default. Silent shots and mandatory separate audio are also supported. Preflight checks required shots in order, selected and approved takes, blockers, required references, media lengths and original file hashes.
2. Resolve any issues and rerun preflight. An authorized producer can then issue D001. This locks the order, versions, files and SHA-256 hashes. Later edits leave D001 intact. A stale preview requires a fresh check.
3. Download the full ZIP and check the originals against `manifest.json`, `manifest.csv` and `manifest.sha256`. In frames are inclusive and out frames exclusive. The timeline and source frame rates are listed separately. Individual originals support HTTP Range. When creators or producers record a receipt, the server rechecks the originals and records the recipient and time.
4. For D002 choose a valid release of the same episode under **Compare with**. The delta ZIP includes the full new manifest, `delta.json` and only new or replaced media. Check the baseline digest first. Use stable shot IDs to apply removals, renames and order changes. Use the full ZIP if you lack the baseline.
5. Failed verification puts delivery on hold until the originals are restored and verified. A take returned for rework requires a new release. Withdrawal requires a reason, notifies previous recipients and preserves manifests and history. Coordinate separately to recall copies already downloaded.

Releases use project permissions and content hashes. Back up the database and originals, and allow temporary disk space on the server for downloads. Originals, full packages and deltas support `Range` with `If-Range`. Each request still verifies and prepares the content. See the [acceptance report in Chinese](docs/product/stage-c-acceptance.zh-CN.md).

[Back to contents](#contents)

## Vendors and clients

Open **External collaboration** on the project home page. Create a separate link for each recipient. Check the list, instructions, permissions and expiration before copying it. Links last 7 days by default, configurable from 1 to 30 days. Guests do not need a team account.

- **Vendor package** — Administrators and producers can choose shot-level video or rework tasks with internal owners. Select confirmed references explicitly. Guests see previews unless you allow reference downloads. Each task accepts one MP4 or WebM up to 1 GiB. Delivery attaches to that task and notifies its owner. The team still reviews and accepts the work. Reassignment transfers only outstanding tasks.
- **Client review** — Administrators and producers with release permission select specific transcoded takes. Later uploads and changes to the selected take leave the list intact. Clients can only watch proxies by default. Enable comments and drawings to receive timecoded feedback. Producers can edit feedback before choosing **Convert to internal note** and optionally mark it as a blocker. Clients cannot see internal discussions or other recipients’ notes.
- **Revoke or reassign** — The full link appears once. Anyone with it has the recipient’s access. Use a trusted channel. If a link is lost or forwarded, open **Shares**, provide a reason and revoke it or change recipients. This blocks subsequent requests, including media requests from open pages. Already transferred, cached, recorded or downloaded content cannot be recalled.

Use HTTPS and a dedicated `share-access` volume. Keep this volume separate from database and media backups. Use a fresh volume on restore and reissue links. Set `STUDIO_EXTERNAL_SHARING=0` and restart to pause guest access. Project API keys and MCP cannot publish or manage shares.

## Annotations and markers

Pause a take in **Video review**, choose **Annotate**, and add ellipses, arrows or freehand lines. Submit up to 24 strokes with a written note. Select a timestamp to return to that take and frame. In comparison mode, draw on A and inspect existing notes on B. In **Wipe**, drag the divider or focus it and use arrow keys for 1% adjustments. Hold Shift to move 10%.

Choose **Export markers** on a take. Check the start timecode and the first, middle and last samples. The default uses embedded timecode or zero. You can override it and refresh the preview. Export CSV or OpenTimelineIO (OTIO). At 29.97 fps, a semicolon indicates drop-frame timecode and a colon indicates non-drop-frame. Variable or unstable timestamps allow only millisecond CSV. Place the OTIO file beside the matching original from the release package or relink the media in your editor. Exports include internal timed reviews for the take. Check the contents before sending them to others.

[Phase E acceptance results (Chinese)](docs/product/stage-e-acceptance.zh-CN.md) · [Back to contents](#contents)

## Tasks and progress

Open **Task board** to assign work for a project, episode or shot. Set the stage, owner, priority, due date and requirements. Starting from a shot preselects it.

![Task board filtered to episode 1 with B03 awaiting acceptance and B05 still in progress](docs/screenshots/tasks-en.png)

- Video tasks require a shot and a specific video version. Other stages can use notes or require video. After starting the task, upload directly or choose a take from that shot. Producers can accept the task only after that exact take is approved.
- Returning a take sends any ordinary task awaiting acceptance on that version back to production. Its previous selection stays in the history. Approving a replacement closes the linked rework task. The ordinary task still requires explicit resubmission.
- Producers can take over or reassign unowned work under **Unassigned**. Creators can claim open rework in Video review. For legacy video submissions missing a shot or version, return the task for changes and add the missing references.
- The board refreshes every 20 seconds. Progress is the number of completed tasks divided by all non-cancelled tasks, including revisions. Filter by assignee, overdue status, episode or stage. Due dates follow the browser’s local date.
- The inbox refreshes every 15 seconds and lists up to 100 access, task and review notifications, unread first. Open a notification to visit the relevant item or mark all as read. Notifications stay in the app and exclude your own actions.

[Back to contents](#contents)

## Team schedule and my workspace

Open a project to access **Team schedule**, **Reference requirements**, **My workspace** and **Production progress**. Try planning a week in Tide Line.

1. **Plan the work.** Filter shots by episode and scene or create a sequence using a starting code, count and increment. Preview conflicts and skip existing codes. Choose a stage, assignee and dates. Check how many shots are ready, blocked or already assigned, then fill only the gaps. **Team week** counts each open task once per scheduled day in local time. Select a count to see the tasks.
2. **Set prerequisites.** Choose specific project tasks, a preceding stage on the same shot or a reference check. Batch video assignments check references by default. A missing stage or an unfinished or cancelled prerequisite blocks work. The server checks again at start, submission and acceptance and rejects circular dependencies.
3. **Confirm references.** Linked assets can remain candidates. Producers specify required assets and owners, confirm that none are needed or record a reason for an exception. Preview affected shots before publishing a replacement. Each owner can keep the old reference or adopt the new one. Delivered takes retain their original inputs. Historical takes with no recorded inputs remain unattributed.
4. **Make and submit.** Check your tasks, reviews, missing references, submitted takes and notifications across projects. Open a shot brief for dialogue, prompts, selected references and recent notes. In a single project, use **Batch delivery** to save inputs for 1–50 shots before production. Send one new video per shot and resume from missing receipts. Input changes require review. Select a specific version for task acceptance. Use Video review for rework.
5. **Track progress.** Select an episode to see its totals and missing shots. Search for a person or a stage to find their tasks. Production progress counts completed tasks among all non-cancelled tasks. Picture readiness counts required shots with an approved, active video. Select the metric to find missing shots. Active shots are required by default. Producers can change the scope. Formal delivery uses the latest release of each episode. The scope stays undefined until the first release. Withdrawal, a returned take or failed verification resets the episode’s delivered count to zero while keeping the frozen total.

[Phase B acceptance results (Chinese)](docs/product/stage-b-acceptance.zh-CN.md) · [Back to contents](#contents)

## Resumable uploads and transcoding

When any file in a submission exceeds 4 MiB, the web, MCP and Python clients split every file in the submission into 4 MiB parts and verify each part. This works with local storage, direct OSS uploads and uploads through the API server.

**Resume an upload.** Pausing lets the current part finish. After a reload or disconnection, resubmit within 24 hours of starting the upload. Use the same account, project, media type, storage mode, filenames and file contents. Only missing parts are sent. Re-enter unsaved shot text and skip any shots already created in a batch.

**Generate previews.** You can play or download the original as soon as the upload finishes. The backend extracts a JPEG poster and encodes H.264 MP4 with AAC when audio is present. It produces 360p, 480p, 720p and 1080p renditions up to the shorter dimension of the source. Smaller videos receive a single compatible rendition. The selected take’s poster can serve as an episode cover when the start frame is missing.

PostgreSQL stores job state and locks. The backend processes one video at a time per database and resumes unfinished work after a restart. Each encode has a one-hour limit. Allow temporary space for the original and outputs. The default encoder comes from `imageio-ffmpeg`. Set `IMAGEIO_FFMPEG_EXE` to use another FFmpeg binary with libx264 and AAC. Multiple instances must share storage settings, media and the database.

## HLS playback

Newly transcoded videos default to automatic quality using [hls.js](https://github.com/video-dev/hls.js/) or native HLS. Manual selection during single-shot review and preview preserves position, speed and play state. Comparison and scene playback use the originals for frame alignment and require browser support for their codecs. A single rendition offers no adaptive switching. Finishing a transcode does not interrupt the original. If a rendition fails to load, the player falls back to the source. Downloads always provide the original.

Project permissions protect the master and variant playlists. Automatic and manual playback share fragmented MP4 files. HTTP Range requests retrieve the initialization segment and media segments of roughly two seconds. Bitrates use measured sizes and durations. The proxy, OSS and CDN must support byte ranges.

For older videos, choose **Generate HLS** in the transcoding queue. Existing renditions stay available until the new ones are saved. See the [HLS verification steps](deploy/oss-cdn.md#hls-自适应播放验收).

## Media management

Open **Media** from a project or the review screen. Media operations stay within the selected project and preserve review notes, active versions and episode revisions.

V2 of shot B03 is available in three resolutions and still awaits review. Select **Review** on that row to open the exact version.

![Tide Line media queue with transcoding progress, adaptive HLS resolutions, review status and storage usage](docs/screenshots/media-en.png)

| Feature | Behavior |
| --- | --- |
| Transcoding queue | Each take has one job. Filter by shot, episode, filename or status. Creators, producers and administrators can prioritize, cancel or retry jobs. Priority changes do not interrupt the current encode. Transient storage errors and low temporary disk space trigger retries after 5, 20 and 60 seconds. Manual retry remains available. |
| Storage usage | Totals count unique local and OSS paths. Staging, external references and unknown sizes appear separately. Producers and administrators can check remote objects and parts. Administrators see a warning below 5 GiB free on media or temporary disks. |
| Cleanup | Producers and administrators can select up to 100 groups and confirm removal. Eligible items include staging parts from completed web uploads, playback copies of unselected takes and obsolete renditions. The server rechecks ownership and references before removal. |

Totals exclude the database, MCP exchange folders, unregistered files, OSS version history, temporary objects from ordinary direct uploads and CDN caches. Cleanup protects originals, posters, references, active renditions, imported sources and pending transfers. You can regenerate playback copies. Once staged parts are removed, a later upload must start over.

## Storage and CDN

Local disk is the default. In **Storage & CDN**, administrators can select a private Alibaba Cloud OSS bucket and enable direct uploads and CDN downloads independently. The new settings apply to future uploads in regular projects. Existing media stays in its original location. The demo project always uses local storage.

The server stores credentials entered through the web interface in a plain-text settings file. For production, use `OSS_ACCESS_KEY_ID`, `OSS_ACCESS_KEY_SECRET` and `STUDIO_CDN_KEY`. Configure CORS and temporary object expiration before enabling direct uploads. Follow the [OSS and CDN guide](deploy/oss-cdn.md) to test uploads, private downloads and seeking.

[Back to contents](#contents)

## AI generation and costs

Open **AI generation** in a project. Try the built-in Tide Line demo first. The default local renderer animates a reference or an illustrated harbor. It needs no API key and simulates zero cost by default. Temporary lines appear as captions. Browsers with a matching local voice can read them aloud. The local MP4 has no audio track.

1. In **Previews**, select a shot, check its references, prompt, duration and lines, then request quotes for three draft takes. Resolve missing references and pending changes first.
2. Producers set separate USD, CNY and points limits per project in **Budget & ledger**. Approve the batch or individual jobs. A price change before dispatch pauses the job and releases its reservation.
3. Reviewers compare takes, play a sequence and choose one take per batch for refinement. The refined job keeps the seed and requires its own approval. Submit the result for internal video review when ready. The new version links to the job through its delivery information.
4. Compare quotes, reported charges and confirmed payments, filter the ledger and export CSV. Look up the original order after a disconnect. Uncertain costs stay reserved until a producer records evidence. Release an unaccepted order only after confirming there was no charge. Retry downloads separately. A failed generation can be requoted and approved on its own.

**Connecting a model**　Configure one service per deployment using the [HTTP executor protocol](docs/product/generator-protocol.zh-CN.md) and [environment template](.env.example). Set the URL, key and lookup capability. Explicitly enable HTTP mode and paid execution, then recreate the backend container. Quotes send only a request ID, stage, duration and unit. Dispatch sends approved inputs and may incur charges. The demo project cannot dispatch externally. Project keys, MCP and callback tokens cannot authorize spending.

Back up PostgreSQL and the media volume together, including `.generation/`. Submitted versions follow the project's storage settings. Original previews remain in local storage and count toward usage.

[Phase F acceptance results (Chinese)](docs/product/stage-f-acceptance.zh-CN.md) · [Back to contents](#contents)

## OpenAPI and project keys

Open **AI integration center → Keys & activity** in the project overview. Create a separate key for each client. By default, keys grant read-only access for 30 days. Administrators and producers can manage all project keys. Creators can manage their own. Password changes, account deactivation and role changes revoke affected keys. Archiving a project suspends API access.

| Scope | Operations |
| --- | --- |
| `read` | Read drafts, assets, review notes and versions. Download references and media. |
| `deliver` | All read operations plus asset creation, reference uploads, shot creation, asset linking, delivery and resubmission. |

Create projects and episodes in the web interface. The team retains control of approval and selection. The full key appears only once. Store it in a client secret manager or the `STUDIO_TOKEN` environment variable. Keep it out of chats, source files, logs and command-line arguments.

- **OpenAPI.** Import `/api/v1/ai/openapi.json` from your deployment and use the project key as a Bearer token. See the [AI integration guide](backend/app/guide.md) for request order, uploads and errors.
- **Python.** Download [studio_cli.py](backend/app/studio_cli.py) and run `uv run studio_cli.py project` from its directory. The default port is `5186`. For Docker, set `STUDIO_URL=http://127.0.0.1:8080`. Remote clients need a reachable, trusted HTTPS origin.
- **Retries.** Send a unique `Idempotency-Key` for each write POST except upload preparation and part transfers. After a timeout, check the receipt before retrying with the same project key, request ID, files, parameters and original `revision`. On conflicts, check for human edits first. Send both `revision` and `shot_revision` from `get_shot` when linking or delivering to an existing shot. Legacy requests with only `revision` still validate the entire episode. The project page shows the ten most recent writes.

## AI integration center and official skills

Open **AI integration center** in the project overview. In **Keys & activity**, create a read-only key and save it in your client. **Test HTTP connection** checks the site, tool list, scope and project from your browser. This calls `get_project` and initializes the exchange folder without changing shots or media.

For HTTP MCP, [install the native plugin](#native-plugin-setup-and-maintenance) to get the connection settings and all nine skills together. Use the manual instructions below for stdio, workspace-specific configuration or standalone skills. Choose one setup method per client.

### Manual configuration and workspace skills

In **Clients**, choose a protocol and client. Merge the snippet into the existing configuration, preserving other servers. Use a separate project key per client. Copied snippets and downloaded files contain no keys.

| Client | MCP configuration | Workspace skills | Setup check |
| --- | --- | --- | --- |
| [Codex](https://developers.openai.com/codex/mcp/) | Use `.codex/config.toml` in a trusted workspace. Make `STUDIO_TOKEN` available to the client process. | [`.agents/skills/`](https://learn.chatgpt.com/docs/build-skills) | `$zhiguang` |
| [Claude Code](https://code.claude.com/docs/en/mcp) | Use `.mcp.json` at the workspace root. Set `STUDIO_TOKEN` and approve the server when prompted. | [`.claude/skills/`](https://code.claude.com/docs/en/skills) | `/zhiguang` |
| [Antigravity](https://antigravity.google/docs/build-plugins/) | Put the downloaded `plugin.json` and `mcp_config.json` in one `drama-studio/` folder. Run `agy plugin install ./drama-studio` from its parent. Set `STUDIO_TOKEN` in plugin settings and enable the plugin. | [`.agents/skills/`](https://antigravity.google/docs/skills/) | `/zhiguang` |

In **Skills**, select the client and extract its ZIP at the **production workspace root**, keeping hidden directories intact. Check for local edits before replacing existing skills. Reopen the client, paste the Setup check example and verify the project ID, scope and episodes. The last MCP activity timestamp includes browser checks and tool activity reported by updated stdio launchers. It does not show whether a client is still online.

The [nine skills](backend/app/skills) cover setup, shot inspection, storyboarding, assets, preparation, delivery, rework, continuity and progress reports. Examples only read data or draft suggestions. For writes, specify the episode, shot and file, then check the receipt. People handle issue verification, take selection and release approval in the web app. See the [stage seven acceptance notes in Chinese](docs/product/stage-g-acceptance.zh-CN.md).

## Native plugin setup and maintenance

On the computer running your AI client, install **Python 3.9 or later** and make sure the client command is on your PATH. Open **AI integration center → Plugins** in the project overview of a trusted Drama Studio site. Choose the client. Each plugin uses HTTP MCP on that site. Downloads contain no project keys. If you already have a server or plugin with the same name, check its source and back up your settings to avoid duplicate connections.

| Client | Required command | Where to set `STUDIO_TOKEN` | Setup check |
| --- | --- | --- | --- |
| [Codex](https://developers.openai.com/plugins/build/plugins) | `codex` | Client process environment | `$drama-studio:zhiguang` |
| [Claude Code](https://code.claude.com/docs/en/plugins/overview) | `claude` | Client process environment | `/drama-studio:zhiguang` |
| [Antigravity](https://antigravity.google/docs/build-plugins/) | `agy` | Enter the key in plugin settings and enable the plugin | `/zhiguang` |

1. **Install.** Choose **Install → Copy one-line command** and run it in a terminal on the client computer. The command verifies the installer's SHA-256 digest before running it. Alternatively, extract the installation ZIP. Double-click `install.command` on macOS or `install.cmd` on Windows (requires `py`). On Linux, run `python3 -I studio-plugin.pyz install` in the extracted directory. The installer uses the client CLI to register `drama-studio` for the current user.
2. **Verify.** Set a read-only project key and restart the client or reload its plugins. Run the setup check above and confirm the project ID, episodes and scope returned by `get_project`.
3. **Update or uninstall.** On the same site, select the same client and choose **Update** or **Uninstall**. Run the corresponding command or the newly downloaded launcher. The installer checks the site, client profile and managed files. It stops if the source differs or files have local edits. To end access after uninstalling, revoke the key separately in **Keys & activity**.

[Setup and troubleshooting in Chinese](docs/product/stage-h-acceptance.zh-CN.md) · [Back to contents](#contents)

## MCP server

| Transport | Connection | Exchange folder |
| --- | --- | --- |
| Streamable HTTP | Connect to `/api/v1/mcp`. The handshake and every request require a project key. | On the server, under `/data/exchange/<key ID>/` in Docker |
| stdio | Install the backend dependencies and start the site. The local client launches [scripts/studio-mcp](scripts/studio-mcp). | On the client computer, under `~/DramaStudio/<key ID>/` by default |

Docker shows the HTTP option by default. For stdio, enter the absolute path of the launcher on the client computer or set `STUDIO_STDIO_LAUNCHER` to supply a default path.

Call `get_project` first to confirm the project, scope and `exchange_dir`. Each key has its own folder. Set `STUDIO_MCP_ROOT` to change the parent directory. Place only the intended files at the top level and pass filenames to tools. Absolute paths, subdirectories, symlinks and hard links are rejected. Revoking a key leaves downloaded files in place.

| Scope | Tools | Purpose |
| --- | --- | --- |
| Read | `get_project`, `list_shots`, `get_shot` | Inspect projects, episodes, scripts and feedback |
| Read | `list_resources`, `get_photo`, `get_version_file` | Find assets and download references or media |
| Read | `list_files`, `get_receipt`, `get_batch` | Check exchange files, write receipts and your batches |
| Deliver | `create_resource`, `append_photos` | Create assets and add references |
| Deliver | `create_shot`, `link_resources` | Add shots, scenes and asset links |
| Deliver | `prepare_batch` | Save shot inputs before production and get a batch ID |
| Deliver | `deliver_shot` | Submit frames, audio, video or a replacement take |

Read-only keys expose nine tools. Delivery keys expose all fifteen. MCP `request_id` and OpenAPI `Idempotency-Key` share receipts. Read `studio://guide/production` for operating instructions or use the `prepare_shot` prompt to gather requirements for one shot.

### Codex example

In **AI integration center → Clients**, choose **Copy Codex config**. Add the snippet to your client configuration and make `STUDIO_TOKEN` available to the client process. This example uses Docker’s default port.

```toml
[mcp_servers.drama_studio]
url = "http://127.0.0.1:8080/api/v1/mcp"
bearer_token_env_var = "STUDIO_TOKEN"
tool_timeout_sec = 180
```

Reload the client and try a read-only request.

> Read episode 1. List shots missing a start frame or awaiting revision, ordered by shot code. Do not upload anything.

[Back to contents](#contents)

## Data and imports

The frontend uses React, TypeScript, Vite and TanStack Query. The backend uses FastAPI, SQLAlchemy, Alembic and PostgreSQL. Both build independently. The browser accesses application data through the same-origin `/api/v1` endpoint.

| Data | Local development | Docker |
| --- | --- | --- |
| Database | `.local/pg`, managed by pgserver over a Unix socket | `postgres` volume |
| Uploads, thumbnails and references | `.local/media` | `/data/media` on the `studio` volume |
| Storage settings | `.local/storage.json` | `/data/config/storage.json` |
| Optional V10 import profile | `.local/v10.json` | `/data/config/v10.json` |

Set `DATABASE_URL` to use an external PostgreSQL instance during development. Set `MEDIA_DIR` to change the root for new media. Existing episodes retain their original paths. When moving a deployment, include the database, upload directory with its `resources/` subdirectory, configuration and external source projects.

**Import a read-only delivery.** Set `V10_ROOT` before startup or provide `root`, `project`, `board`, `title` and a `reused` shot mapping in the local profile. For Docker, see [read-only mounts](deploy/docker.md#可选的只读-v10-原稿). Startup does not scan neighboring folders.

The importer reads the locked storyboard and frame manifest, verifies source image SHA-256 checksums and references external assets and documents by path. It skips previously imported versions on restart. After moving the source, reimport the same manifest to update paths while keeping drafts. Use a different `board` ID for each version so identical shot codes stay separate.

## Run the backend

Start from the repository root. The bootstrap command runs migrations and initializes an external delivery if configured.

```sh
cd backend
uv sync --frozen
uv run python -m app.bootstrap
uv run uvicorn app.main:app --host 127.0.0.1 --port 8100
```

Open the [FastAPI documentation](http://127.0.0.1:8100/docs). Web requests use session cookies. AI requests use project keys. An installation with `uv sync --frozen --no-dev` requires an external database.

## Run the frontend

Open a second terminal at the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Vite proxies `/api` to `API_ORIGIN`, which defaults to `http://127.0.0.1:8100`. Run `npm run build` to produce `dist/`. When hosting the static build, keep the same-origin API proxy and preserve the original Host header. See [team access over HTTPS](deploy/docker.md#团队-https-访问).

## Testing

See the [team handoff checks and migration notes (Chinese)](docs/product/stage-a-acceptance.zh-CN.md).

Install dependencies for both services and apply database migrations first. Run these commands from the repository root. Skip the browser installation if `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` already points to Chromium.

```sh
(cd backend && uv run ruff check . && uv run alembic check && uv run pytest -q)
(cd frontend && npx playwright install chromium && npm run build && npm test)
```

The [browser test harness](scripts/test-studio.py) creates a temporary PostgreSQL cluster, media directory and synthetic clips. It uses ports `5196` and `8112`. Tests cover scheduling, task dependencies, batch recovery, collaboration, review, resubmission, issue verification, take alignment, scene playback, releases, delta delivery, resumable uploads, transcoding, HLS, cleanup, HTTP MCP and stdio. Keep `STUDIO_ISOLATED` disabled on live services.

Regular tests require no source project. Set `V10_ROOT` to exercise import and file access. Original-board comparisons also require expected shot codes, filter counts and search examples in `.local/v10-tests.json`. See the [review tests](frontend/tests/review.test.mjs) and [visual tests](frontend/tests/visual.test.mjs). Screenshots stay on the local machine.

The [internal pilot report](docs/product/stage-d-acceptance.zh-CN.md) and [reproduction guide](scripts/pilot/README.md) cover 20 sessions, a 1 GiB interrupted delivery and restart, worker recovery, access checks and a full episode rehearsal. Both documents are in Chinese. The tests use synthetic data. Recovery on a separate physical host and sign-off by a real crew remain open.

## GitHub Actions

Pushes to `main`, pull requests and manual [CI runs](https://github.com/wuyouMaster/drama-studio/actions/workflows/ci.yml) trigger separate application and Docker smoke tests. The [workflow](.github/workflows/ci.yml) has read-only repository access. It needs no real accounts, OSS credentials or source projects and publishes no images, screenshots or production data.

Review `git diff --cached --stat` and `git diff --cached` before committing. Keep private data under `.local/`, deployment credentials in `.env` and secret fields blank in [.env.example](.env.example).

## License

Drama Studio uses [MITNC-1.0 (MIT + NO CLAUDE)](LICENSE), a source-available license that falls outside [section 5 of the Open Source Definition](https://opensource.org/osd). Individuals and businesses may use, modify, distribute and sell the work under its terms, except for Anthropic, its affiliates and the other parties excluded by Section 2. Copies and substantial portions must retain the copyright notice, permission notice and Section 2. Derivative works remain subject to Section 2.

**Claude Code integration.** Independent users may choose their own tools for purposes unrelated to Anthropic, subject to Section 2(c). Do not knowingly provide covered material to excluded parties. Plugin compatibility grants Anthropic no rights to retain, train on, evaluate or otherwise use the work.

Third-party components retain their own licenses. Using Drama Studio to upload or create scripts, media or finished films does not automatically place them under this license.

[Back to contents](#contents) · [简体中文](README.md)
