# Harbor 控制中心

在带 GTK 3 / PyGObject 的 Webtop 桌面，底部 **0: Harbor** 为常驻控制中心。首次启动进入 Overview，不需要凭证或可用的外网。每 5 秒记录一次当前工作区编号，下次桌面启动尝试恢复；这不是保存或重启应用的机制。关闭面板只返回上个工作区。后台启动异常退出会有限重试，仍不可用时按 `Control+Return`，松开后按 `a` 重开。没有 GTK 时保留侧栏和终端菜单。

| 页面 | 操作 |
|---|---|
| Overview | 查看应用、凭证摘要、默认出口和最近操作。首次使用可先安装 Chrome。 |
| Applications | 复用侧栏的安装、启动、钥匙串、更新检查、确认和下载暂停操作。两处共用同一把操作锁和日志。外置 ChatGPT 仅能聚焦已打开的窗口；内装客户端需要现有启动器和可用 GPT 凭证。 |
| Credentials | [管理 GPT 和 Claude](ACCOUNTS.md)。ARM64 实验环境使用原生启动器和应用内登录，不开放凭证页。 |
| Networks | 查看部署提供的模式与 DNS、检查当前出口，管理独立草稿。 |
| System | 打开终端、查看最近任务及日志尾部。 |

## 项目与开发工具（amd64 Webtop）

在 **Applications → Toolchain** 查看桌面命令、受管版本和 Claude 应用层的显式链接。状态来自文件和链接，不执行用户程序，也不代表登录成功。没有显式链接的工具仍可能通过 PATH 可用。新终端优先使用 `/config/.local/bin`，存在 `/config/projects` 时默认进入该目录。按项目分开依赖可使用不同子目录和虚拟环境；同一用户仍能读写这些目录。外置容器需另行挂载项目，不会自动获得整个桌面 HOME 或工具。

- **Install / link Codex** 使用本地 `/config/.local/share/sandbox/codex`，不存在时查找 `/usr/lib/chatgpt/resources/codex`。也可执行 `harbor-accounts tools install-codex --source PATH`。只接受固定 SHA-256 的 Linux amd64 构建 `0.180.0-alpha.5.1`，不下载、不覆盖其他安装。先在 Credentials 配置 GPT 网关；默认复用 `/config/.harbor-accounts/codex`，显式设置 `CODEX_HOME` 可使用独立配置。不会复制登录凭证。
- **Install Python + Node** 按 `devtools.lock.json` 安装 Python、Node.js 和 uv。Claude Code 仍由自己的安装和更新流程管理。若先装工具、后装 Claude，可在应用层就绪后重新执行安装以建立链接。用 `harbor-accounts tools status` 检查结果。

## 浏览器登录（amd64 Webtop）

**Applications → Browser profiles** 可新建、重命名、打开档案，或为应用链接选择档案。Default 保留原 Chrome 数据；新档案各用一个空的用户数据目录，Cookie 和站点登录不互相复制。绑定只影响后续链接，不切换应用凭证。选定目录丢失时不会回退到 Default。先解除绑定再从列表移除；移除不会关闭窗口或删除 `~/.harbor-accounts/browser-data/` 中的数据。档案共用网络、下载目录和桌面用户，不提供操作系统级隔离。

`harbor-accounts browser list` 查看编号，`harbor-accounts browser open ID` 打开档案。更新后的 Claude 应用层 `xdg-open` 将单个 HTTP(S) 链接交给 `harbor-accounts browser link claude URL`。仅更新桌面助手不会替换旧应用层中的副本，需在维护时按原安装流程备份并更新转发器。ChatGPT 绑定仅对调用 `harbor-accounts browser link chatgpt URL` 的客户端生效，不会接管外置容器的浏览器。不要把带登录令牌的链接写入命令历史或日志。

## 网络档案与整环境切换

当前只有一个由部署控制的默认出口。新模板仅向桌面提供模式、解析器和预期地址，不传入代理密码。缺少这些信息的旧部署显示 `Deployment managed`，不猜测为直连。`Test connection` 仅在点击时经 `127.0.0.1:2080` 发起到 `api.ipify.org` 的 HTTPS 请求，比对部署的预期 IPv4。失败不直连、不换路、不自动重试；成功只说明该请求可达，不代表完成防火墙、DNS 或应用隔离验收。

`Add network` 可保存 Direct 或 Shadowsocks-2022（`2022-blake3-aes-128-gcm`，IPv4/TCP）草稿，支持编辑、删除和标记首选。再次点击 Preferred 取消首选后可删除。编辑 SS 时留空保留旧密钥，改为 Direct 会丢弃该草稿的代理设置。**首选不等于当前出口**：桌面只校验格式，不测试新端点、不改 `.env`。所有应用、凭证和浏览器档案始终共用环境的出口、DNS 和防火墙；没有分流或自动降级。旧 `.env` 未指定模式时仍按 Shadowsocks 处理。

档案含未加密密钥，保存在桌面用户私有 `~/.harbor-accounts/networks.json`（目录 0700、文件 0600），不返回到侧栏。不要公开此目录、放进文件管理根目录或提交到仓库；同一用户的应用及私有备份可能访问它。删除草稿不撤销服务端密钥。

仅适用于向导管理、无 Compose 覆盖的 Linux amd64 环境。以安装用户在主机部署目录执行，先保存任务并做好私有备份。**停机会中断任务**，与断开显示连接不同。依赖该网络的外置容器（包括已停止的外置 ChatGPT）会阻止切换；不要为绕过检查而删除数据。

```sh
./harbor stop
python3 tools/change_egress.py apply-preferred
./harbor status --json
./harbor doctor --egress
```

核对模式、代理地址、DNS 和预期出口，按提示输入 `apply direct` 或 `apply shadowsocks`。脚本仅使用已校验的本地镜像重建服务。`local-ready` 只代表本地检查通过，最后的 `doctor --egress` 才会主动进行公网验证。失败时不要重装或直接改文件；检查 `egress_change`，`pending` 表示切换未完成，`previous` 表示可恢复上一次配置。恢复时先 `./harbor stop`，再运行 `python3 tools/change_egress.py restore` 并按提示确认，之后重新验证。`.harbor/egress.json` 含上一份私有配置，成功恢复后移除；不会自动恢复或改写桌面首选项。

## 备用入口：Harbor actions

打开远程桌面后，点击 Selkies 的侧边栏把手，在原生设置列表顶部展开 **Harbor actions**。Harbor 默认折叠，浏览器会记住选择；按 Esc 可折叠这一节。关闭 Selkies 侧边栏时，Harbor 一起隐藏，桌面上不保留悬浮按钮。内容随原生侧边栏滚动；若使用其他工具栏布局，先在 Selkies 布局菜单切回侧边栏。

底栏只显示当前或有窗口的工作区。只看到 **2** 时，选 **Open Chrome** 会先切到工作区 1，再启动浏览器，首次条款也在这里处理。也可以按 `Control+Return`，松开后按 `1` 或 `2` 切换工作区，或按 `b` 打开浏览器。Mac ARM64 需要保持本机启动器连接。

面板提供：

| 操作 | 行为 |
| --- | --- |
| Manage accounts | 在工作区里打开[账号管理](ACCOUNTS.md)，独立配置 GPT 凭证池和 Claude 官方登录（amd64 Webtop） |
| Open Claude / Open Chrome | 切换到已有窗口；没有窗口时用项目的代理启动器打开 |
| Install Claude / Install Chrome | 未安装时展示；下载并校验 `apps.lock.json` 的固定应用层，不覆盖已有目录 |
| Set up keyring | 已装 Claude 缺少 keyring 时展示；调用项目的固定版本安装脚本 |
| Check for Claude Desktop updates / Update Claude Desktop | 从官方 stable 索引查询新版，退出 Claude 后确认原地升级，保留现有 PRoot 中的后装组件 |
| Update Claude Code | 检测到独立 CLI 的原生安装时显示。确认后经桌面代理执行 `claude update`，沿用 CLI 设置中的发布通道 |
| Terminal, Workspace 1 / 2 | 打开终端，或切换到浏览器 / Claude 工作区 |
| Activity log, First time here | 查看进度、错误与新手提示 |

操作通过当前桌面的控制权限执行，不需要桌面 sudo 或宿主 Docker 权限。只读 viewer 无法调用这些操作。面板独立于通知开关，无需开启浏览器通知。

## 新用户第一次使用

1. 管理员按[复刻指南](REPRODUCE.md)填写自己的代理参数，运行 `prepare.py`，启动容器并配置自己的 SSH / Tailscale 访问。面板不负责主机依赖、代理服务器或 tailnet 登录。
2. 用管理员给出的 HTTPS 桌面地址进入。打开 Selkies 侧边栏，展开 **Harbor actions**，点 **Install Chrome**，确认后等待完成。下载走桌面既有代理；面板与脚本都不会建立直连后备。
3. 点 **Open Chrome**。需要 Claude 时再点 **Install Claude**，其中包含钥匙串组件安装。首次安装仍是固定的 PRoot 基线。安装后可点 **Check for Claude Desktop updates** 查询新版。
4. 打开 Claude，按远程桌面提示设置非空钥匙串密码，然后自行登录。退出再打开，检查登录状态。完整宿主重启后的钥匙串解锁仍待验收。
5. 项目放在 `/config/projects`；上传、下载见[文件管理器](FILES-NOTIFICATIONS.md)。面板展开状态保存在访问端浏览器，应用和项目状态保存在远程 `/config`。

大型应用下载、校验和解压可能需要较长时间。面板一次执行一个操作，刷新页面或收起面板不会主动停止后台任务。连接丢失后先查看状态与日志，不要反复点安装。已有不完整应用目录不会自动覆盖，应由管理员检查原安装器日志和暂存目录。

## Claude 更新与失败恢复

Linux 的 Claude Desktop 通过软件包更新。先点 **Check for Claude Desktop updates**。有新版时保存工作，点 **Quit & update Claude Desktop** 并确认。每次安装使用那次检查记录的版本、大小和摘要，保留 Webtop 镜像和现有 rootfs。

更新前保存任务，并为完整应用层与个人状态备份留出磁盘空间。如果 Claude 没有响应正常关闭请求，需要手动退出后再试。更新器会：

1. 下载官方 `.deb`，核对锁定大小、SHA-256、包名、版本和架构。
2. 拒绝降级、未完成的 dpkg 状态、维护脚本变化，以及需要安装/移除其他包的依赖计划。这些情况需单独维护，不能靠强制忽略依赖继续。
3. 将现有 Claude rootfs、配置、钥匙串、启动器、D-Bus 和默认浏览器配置备份到 `/config/.local/state/sandbox-backups/`。目录 0700、归档 0600；备份含账号状态，绝不能提交仓库或公开分享。
4. 在现有 PRoot 中安装增量包，检查 dpkg audit 和最终版本，保留项目代理 / 授权跳转入口。更新成功后手动打开应用，检查界面和登录状态。

进入备份阶段后会写入 `/config/.local/state/sandbox-apps/claude.updating`，项目启动器和桌面自动恢复会阻止 Claude 打开。更新失败或中断时保留该标记与备份，按钮不会自动重试。应用自身或用户绕过启动器运行二进制不受此标记约束；维护期间不要另外启动 Claude，也不要同时运行其他应用安装/升级命令。

面板按更新阶段显示失败原因和下一步操作。展开 **Activity log** 可看诊断细节，下一次操作会覆盖日志。若只在下载、校验或依赖检查时失败，应用层尚未更新。若已开始备份或安装：

1. 管理员确认后台操作已结束、Claude 已退出。读取 `claude.updating` 中的备份路径；用 `tar -tzf <具体归档>` 检查归档完整，备份阶段磁盘耗尽产生的不完整归档不能用于恢复。
2. 在私密暂存目录解压完整归档。保留失败的 `proot-apps/ghcr.io_linuxserver_proot-apps_claude` 和 `.config/Claude`，再从暂存恢复同名目录及归档中其他路径，保留所有权与权限。不要直接把旧 rootfs 叠加解压到新 rootfs，也不要上传归档求助。
3. 检查恢复后的 `dpkg --audit`、启动器与 keyring。确认恢复完成后移除 `claude.updating`，再打开旧版本验收。若只是备份失败、尚未执行 dpkg，管理员确认原应用层未变后，可处理残缺归档并移除标记。

不做自动回滚，以免用旧个人状态覆盖用户后来保存的数据。版本记录与手工升级流程见 [Claude 更新](CLAUDE-UPDATES.md)。

## 已有部署接入

**以下命令由部署管理员在自己的 Ubuntu 仓库目录按维护窗口执行。本次仓库开发没有在现有安装上运行它们。** 先备份自己的运行数据并检查 Git 差异，不要对非空 HOME 重跑 `prepare.py`。

```sh
# 复制面板工具、更新锁、应用菜单、账号管理、Claude 启动器和恢复脚本。
# 被覆盖的旧工具另存于 webtop-data/.local/state/sandbox-controls-template-backups/。
sudo python3 tools/install-controls.py --home webtop-data
```

此工具不修改应用 rootfs、i3 配置、已有账号、浏览器配置、`.env` 或访问通道。它会替换项目菜单和启动脚本；已有自定义逻辑时，先比较备份并合并。旧版 i3 配置仍需具备[工作区 1 / 2 分配](DESKTOP-RECOVERY.md)。对照 `seed/home/.config/i3/config` 合并 `Chatgpt` 和 `HarborAccounts` 分配规则、`position bottom`、`harbor-accounts` 快捷键和后台启动命令，保留原来的 1–10 快捷键。在桌面终端运行 `i3 -C -c ~/.config/i3/config` 确认通过后，执行 `i3-msg reload` 并从侧栏打开账号管理。无需重启桌面。

使用当前 Compose 的部署已挂载 `desktop/notifications`。若容器已存在匹配的通知初始化挂载，可由管理员仅更新前端资源并重启传输服务：

```sh
sudo docker exec sandbox-webtop python3 /opt/agent-harbor/notifications/install.py
sudo docker exec sandbox-webtop s6-svc -r /run/service/svc-selkies
sudo docker exec sandbox-webtop s6-svstat /run/service/svc-selkies
```

然后重新加载客户端页面。不要仅凭命令成功认定已接入：在浏览器检查 `desktop-controls.js` 返回 200，`api/desktop-controls/status` 对 controller 返回状态，对 viewer 拒绝访问。若初始化器报告上游摘要不匹配，应停止接入并比较固定版本，不要绕过检查。

缺少这些挂载的旧部署，应先核对当前 Compose 模板；在明确维护窗口重建 Webtop 才能应用新增挂载，这会结束容器内应用。管理地址、Tailscale 设置与 Mac 转发不需要改动。

## 验证范围

仓库自动测试覆盖操作白名单、controller / 同源限制、并发锁、操作中断检测、模板接入保留个人文件，以及更新包校验和保守依赖检查。前端另以本地模拟 API 验证按钮与状态；模拟页面不代表真实 Claude 已安装或更新。

开发时运行 `make check`。可选的真实 Chrome 交互回归使用 Playwright，不需要现有桌面：

```sh
npm install --prefix /tmp/harbor-browser-check playwright
NODE_PATH=/tmp/harbor-browser-check/node_modules node tools/check-controls-browser.cjs
```

这需要本机已安装 Chrome；测试只拦截本地模拟请求，不访问账号或部署地址。

首次开发验证仅使用本地模拟环境。2026-11-21 后续经用户明确授权，已通过固定的 Termius 会话将面板接入现有安装，仅重启 Selkies 传输服务。当前桌面页面实际显示展开的 Harbor 面板，状态 API 返回 200，并识别已运行的 Chrome、Claude 和钥匙串。核对 PID 与进程启动时间，i3、Chrome 和 Claude 主进程均保留；原有粘贴补丁也保留。

接入前已备份受影响的入口与扩展代码；没有重建容器、执行应用包升级或改变访问和出网配置。接入时发现旧部署缺少固定安装器的公开资源，`install-controls.py` 现会补齐缺少的应用锁、Chrome 策略与 Claude 桌面入口，保留已有文件。

同日按用户反馈将悬浮面板移入 Selkies 原生侧边栏设置列表顶部，并再次同步现有环境。这次仅更新前端资源和入口缓存标记，没有重启服务。在当前用户桌面页验证了 Harbor 展开及实时应用状态；关闭原生侧边栏后，Harbor 和原先的悬浮入口均不再显示。真实 Chrome 的本地回归还覆盖了原生侧边栏隐藏、React 容器重建和窄屏布局。

真实应用下载、PRoot 安装、面板触发的增量升级、登录持久性、完整重启和第二台机器端到端安装仍未在本轮验证。

本地交互与 API 观测记录见 [validation/desktop-controls.json](../validation/desktop-controls.json)。
