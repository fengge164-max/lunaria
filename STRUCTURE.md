# 本地项目地图

本目录是项目根。门户负责小站登录；TV 在同源 `/tv/` 下经门户流式转发至本机 LibreTV，Piik 仍直接嵌入原服务，信令和共享流不经过门户。AIHOT 仍为独立站点。

| 模块 | 相对目录 | 门户入口 | 独立入口 / 配置 |
|---|---|---|---|
| 星下小站 | `apps/portal/` | `/` | `index.html`、`home.css`、`app.js` |
| 屏幕共享 / 放映室 | `apps/Piik/` | `/watch/` | 外层 `portal/index.html`；原 WebRTC/WebSocket 源码不动；服务 `127.0.0.1:8787` |
| 开源影视片库 / TV | `apps/LibreTV/` | `/tv/` | Next 应用挂载于 `/tv`；内部端口默认 8080，直连不授予访问 |
| 个人小工具 | `apps/personal-tools/` | `/tools/` | `catalog.html` 显示已上架工具，日子计算器直链 `/tools/date/` |
| AI 发展日报 | `apps/ai-daily/`（门户提示页） | `/daily/` | 本机 AIHOT 独立运行，阅读入口 `http://127.0.0.1:3000/daily` |

## 公共部分

- `shared/ui/theme.css` 定义基础颜色、字号和子页顶栏；`rooms.js` 处理 TV 和放映室的连接状态。
- `shared/ui/night-room.css`、`splash.js`、`splash-shaders.js` 是 TV、工具和日报选用的深色背景资源；屏幕分享不加载它们。修改后，用 `python -I tools/sync-night-assets.py` 同步 TV；另外传入 `--aihot <AIHOT 源码目录>` 可同步日报。独立应用重新构建后才会使用新版资源。
- `shared/assets/` 保留原始照片、字体和其他门户媒体；摄影署名在 `photo-credits.txt`。
- `tools/routes.json` 是静态入口表；`tools/portal.py` 只提供表内文件和指定公共资源。旧的 `/watch.html`、`/tv.html` 等书签会跳转到新路径；不要使用 `python -m http.server` 暴露项目根目录。
- `tools/portal-server.mjs` 兼容旧 Node 启动入口；`start-lunaria.ps1`、`启动小站.cmd` 和 `tools/prepare-preview.ps1` 用于完整启动、首次安装与构建。
- `apps/runtime/` 放原 Piik 程序；`private/` 保存运行时数据、密钥和日志，不是网站资源。

## 从项目根目录启动

| 用途 | Windows 命令 | 前置条件 |
|---|---|---|
| 门户、个人工具、日报、媒体入口 | `python -I tools/portal.py` | Python 3；访问 http://127.0.0.1:4173/ ；日报和媒体各自连接本地服务 |
| 完整启动 | `.\启动小站.cmd` | Python 3、Node.js 24.15+、npm；首次构建需要网络 |
| 单独运行共享屏幕服务 | `powershell.exe -NoProfile -File .\tools\watch-local.ps1` | 本机脚本策略允许，8787 空闲；嵌入方式要求门户使用 127.0.0.1:4173 |

## 一起看只能从 4173 打开

放映室按 `PIIK_FRAME_PARENT_ORIGIN` 只允许被 `http://127.0.0.1:4173` 嵌入，换端口访问会被浏览器的 `frame-ancestors` 拦截并显示加载失败。因此预览小站固定用 `http://127.0.0.1:4173/`；服务本身（8787）没起时，门户会提示「本地服务还没准备好」。

使用 `--night-preview` 时，日报指向示例数据端口 `4301`。片库预览默认使用内部端口 `4302`，可通过 `--tv-preview-port` 修改。门户和新版 LibreTV 必须使用同一份私有网关密钥文件；完整启动器会准备它。勿尝试把新门户接到旧共享密码版 TV。

## 账号迁移与本地配置

在项目根目录先运行 `python -I tools/migrate_site.py --preflight --csv apps/runtime/private/migration/preflight.csv`。这是只读预检，除新 CSV 外不写应用数据。检查账号来源、冲突和新旧名后，在没有写入者运行时用同一文件执行 `python -I tools/migrate_site.py --apply --csv apps/runtime/private/migration/preflight.csv`。应用先备份至 `apps/runtime/private/migration/backups/`，再导入，输出 `preflight.applied.csv`；源或目标变化需使用新的预检文件名重做。若已有旧管理员，保留其密码校验值。只有确实没有旧管理员时，才用本机交互终端运行 `python -I tools/admin_auth.py` 创建 `admin`，没有默认密码。验证登录后再切换旧服务；只用过旧共享密码的人没有独立账号可迁，需注册。

小站的新数据只写 `apps/runtime/private/lunaria.sqlite3`，含 `users`、`sessions`、`comments`、`tools`。Piik 和 AIHOT 的数据库不变。

| 配置 | 用途 |
|---|---|
| `LUNARIA_SITE_ORIGIN` | 小站浏览器访问来源（含端口、无路径）。本机默认与启动端口匹配；链接使用相对路径。 |
| `LUNARIA_SITE_DB` | 覆盖小站 SQLite 文件。验证环境用独立文件。 |
| `LUNARIA_COOKIE_SECURE` | `1` 或 `true` 开启 Secure Cookie；HTTPS 来源也会自动开启。 |
| `LUNARIA_TV_GATE_KEY_FILE` | 门户和 TV 共用的私有网关密钥文件，默认 `apps/runtime/private/tv-gate.key`。 |
| `AIHOT_ADMIN_URL` | AIHOT 自带后台的完整 HTTP(S) 地址；留空在后台显示未配置，不影响日报。 |
| `LUNARIA_TV_ACCOUNTS_FILE` | 仅迁移时用来定位旧 TV 账号文件；不再用于新版登录。 |

## AI 发展日报

首页保留 `/daily/` 入口。门户先检查本机 AIHOT 的 `/api/health`，就绪后跳转到 `http://127.0.0.1:3000/daily`；未就绪时返回可重试的站内提示，不回退到外部论文列表。AIHOT 源码单独存放在 `E:\sanmou\AIHOT`，不随星下小站启动。

Windows 上按 [AIHOT 官方部署说明](https://github.com/KKKKhazix/AIHOT/blob/a4af5ac64660284ed91c29a45bc66125fadf2b98/docs/deploy.md) 在 AIHOT 源码目录使用 Docker Compose。创建本地 `.env` 后，把 `PORT` 设为 `127.0.0.1:3000`，`SITE_URL` 设为 `http://127.0.0.1:3000`。Compose 内部 API 不映射到宿主机。仅验证阅读页时保持采集、模型调用和推送关闭；源码不包含线上历史日报，首次出刊前显示空刊。要自动生成日报，再在 AIHOT 本机配置模型和采集，密钥不要提交到 Git。

媒体服务只在本机回环地址监听。先浏览时无需 hosts、DNS、证书或代理；不要改用 `localhost` 作为嵌入站点地址（Piik 的父页面来源需精确匹配）。未来拆站时保留各应用的独立配置，另行配置 HTTPS、允许的父页面来源及 WebSocket 转发。不要部署本地预览服务到公网。
