# 让 Agent 协助安装

[English](AGENT-USE.en.md)

这是面向部署者的操作入口，不代替仓库维护规则。先阅读[支持范围](docs/PRODUCT.md)、[安装](docs/INSTALL.md)与[安全说明](docs/SECURITY.md)。

## 可复制的委托说明

**本机安装（Mac 或 Windows）**

> 请按 https://github.com/forklight/agent-harbor 的 AGENT-USE.md 帮我完成本机安装。先从可信源码运行只读预检。没有离线包路径时，用预检给出的推荐目录和下载量，直接问我是否开始下载，允许我改目录。确认后请补齐、校验，并继续引导到启动器。每次只告诉我当前进度和下一步。下载、创建或唤醒专用环境、部署和公网探测分别征得我的确认。密钥与登录由我在窗口处理。请使用本机专用环境和独立出口。

**独立 Ubuntu 主机**

> 请先确认我指定的 Ubuntu 主机、目录和干净安装意图，核对可信仓库版本。只做静态验证与主机预检，告诉我缺哪些依赖和输入。不要读取旧机器凭据，不要让我把密钥发到聊天里。获得我的部署确认后，让我在目标终端运行安装向导输入密钥。检查容器状态，指导我配置私有访问。另行征得网络探测授权后才运行运行时检查。不要修改现有安装、Tailscale、Mac 服务或安全策略。按通过、失败、未验证分别报告结果。

## 本机首次预检

从可信源码根目录运行对应命令。有可信的本地源码时直接使用。需要获取源码时，先请用户确认从官方仓库或发布页下载。

```sh
python3 -IBS tools/probe_host.py --local
```

```powershell
py -3 -IBS tools/probe_host.py --local
```

- 默认推荐路径由 `bundle.suggested_folder` 给出。Mac 使用 `~/Library/Application Support/AgentHarbor/bundles/arm64`，Windows 使用用户目录下的 `AppData\Local\AgentHarbor\bundles\amd64`。已有离线包或用户想换位置时加 `--folder DIRECTORY`，仍须使用项目外的本机专用目录。预检可以检查尚未创建的目录，不写文件。
- `next=download_bundle` 时简洁列出系统、实际待下载量（用 `bundle.estimated_bytes`）与目录，问「是否使用此目录并开始下载？」`estimated_bytes=0` 且 `recoverable>0` 时说明只需恢复已有文件。待准备属于进度，等到真正遇到阻塞再给排查信息。
- 退出码 1 时查看 `blockers`，优先给用户一项可执行的处理办法。`source_unconfirmed` 时换可信完整源码，清单一致仅表示文件与清单一致。`creation_disk_after_download` 表示预计下载后同盘不足 16 GiB。`wsl_missing` 不妨碍单独准备离线包。系统缺少 WSL 或 `wsl --status` 显示 WSL 未就绪时，请用户按[微软组件安装步骤](docs/WINDOWS.md#没有-wsl-时)在管理员终端执行 `wsl --install --no-distribution`，按系统提示重启后再检查。创建 `AgentHarbor-Lab` 仍需另行确认。其他平台停止，不自行切换到服务器。
- 退出码 0 表示无静态阻塞。`bundle.verified=true` 才表示离线包已核验。工具版本、客机、引擎、出口和账号需后续检查。已有工作区直接按平台指南恢复。无 `--local` 的旧命令仍面向 Ubuntu。

### 确认后继续安装

1. 下载获准后，将确认过的绝对目录代入命令，保留引号。下载工具会创建目录、复用完整文件，并有限重试临时网络错误。若仍失败，先确认原任务结束，再沿用同一目录续传；也可从另一台机器复制已校验的离线包。完成后用 `--local --folder DIRECTORY` 重新核验。

   Mac：`python3 -B tools/fetch_images.py --arch arm64 --with-claude "/absolute/path/to/bundle"`

   Windows：`py -3 -B tools/windows_workspace.py download --folder "C:\path\to\bundle" --confirm`

2. Mac 按下方「Apple Silicon 本机试验」诊断，然后打开 `mac/Harbor.command`。获准创建和部署后，请用户在安装窗口选择已核验的目录，并自行选择出口模式、输入代理参数（如选代理）。Windows 打开 `Harbor.cmd`，经确认准备 `AgentHarbor-Lab`，再经单独确认在启动器中选择「New connected workspace」并使用同一个离线包。启动器的新建联网流程会检查公网出口，使用前另行说明并取得该项授权。
3. 根据启动器的状态说明桌面是否已就绪。Mac 的公网出口检查另行确认。只用测试账号，由用户在内部 Chrome 处理提示与登录。遇到失败，简要说清当前步骤和可执行的处理办法。

## Windows 本机试验

缺少 `AgentHarbor-Lab` 时，只有在用户单独确认下载约 340 MB 官方 Ubuntu 镜像、注册专用发行版并在其中安装 Docker 后，才可请用户在窗口选择「Prepare dedicated environment」或运行 `py -3 tools/windows_workspace.py prepare-guest --folder DIRECTORY --confirm`。目录由用户指定，位于项目外的本机固定磁盘。`provision_failed` 时报告结果，不自动注销或重试；注销会删除该环境数据，须由用户决定。

先区分[专用环境缺失和已停止](docs/WINDOWS.md#专用环境与按需唤醒)。仅在用户确认已有可信的 `AgentHarbor-Lab` 且单独同意本次唤醒后，持久工作区才可勾选「Allow wake this time」或使用 `--wake`。不将授权沿用到下次。`wake` 阶段中断先查状态，不自动重试，不终止整个发行版。

工作区启动中断后先确认原任务结束。经用户单独授权，可在「Diagnostics and temporary preview」选「Recovery check」或运行 `py -3 tools/windows_workspace.py recovery --confirm`。只解释两个目录的[检查结果](docs/WINDOWS.md#启动进度与排错)，不读取密钥、不自动重试或清理。联网 `identity_present` 不证明源码或出口匹配，重开仍需用户确认。

从可信的完整源码包开始。在 Windows x64 上，先执行 `.\Harbor.cmd --check` 核对源码和隐藏窗口，成功后请用户双击 `Harbor.cmd`。此检查不进入 WSL，不代表已安装工作区。失败时先检查 Python 版本、Tk 组件及解压完整性，不重算摘要或改动系统配置。

[联网工作区实验](docs/WINDOWS.md#联网工作区实验)仅由用户在窗口自行操作，需明确同意联网、代理公网查询、直连阻断测试、内部 Chrome 安装或启动以及保留工作区。不要索要或代填密钥，不接受条款、不登录，不把临时检查授权沿用到联网工作区。不要在出口失败时擅自切换到直连；改用直连出口须由用户自己决定。

[离线工作区](docs/WINDOWS.md#离线工作区)会在 `AgentHarbor-Lab` 内保留桌面文件和设置。新建、重开及停机分别由用户确认，优先请用户在窗口操作；不得把临时预览授权当作保留数据或加载用户启动程序的授权。未确认停机时不要重试、删除目录或清理引擎。此模式不能联网登录。

[底座缓存](docs/WINDOWS.md#底座缓存)默认关闭。仅经同意使用 `--cache save` 在客机额外保留约 1.12 GB 公开制品；`resume --cache reuse` 不传 `--folder`。缓存异常不要自动删除、下载或重试。

[测试内部 Chrome](docs/WINDOWS.md#测试内部-chrome) 是独立操作。只有在用户明确允许传入完整离线包、在临时桌面内安装和启动 Chrome 后，才可运行 `desktop --folder DIRECTORY --confirm --chrome`，不可叠加预览或交互验收。仅报告窗口或首次启动提示及清理结果，不处理条款，不声称登录成功。

临时桌面不是持久安装。仅在空白专用引擎、回环 3001 空闲且用户单独授权时运行 `desktop --folder DIRECTORY --confirm`。另获打开浏览器授权后才可加 `--preview`。[开发者交互验收](docs/WINDOWS.md#可选开发者交互验收) `--interaction` 与预览互斥，须单独获准自动启动临时 Chrome、模拟输入和传输合成文件，不自动安装依赖。不要输入真实配置、登录、上传资料、接受证书例外或把页面通过当作视频可用。未确认清理时先核对实际状态，不批量删除。

「Test offline container isolation」会实际导入镜像并启动临时容器，只有用户另行授权后才可运行 `container --folder DIRECTORY --confirm`。限空白专用引擎。未确认清理完成时，保留现场，不自动重试或批量清理。

「Test shared firewall」会离线构建防火墙、启动共享网络的临时容器并在客机回环地址发布 3001 端口。必须单独授权 `firewall --folder DIRECTORY --confirm`，并确认空白专用引擎和端口空闲。不要请求代理密钥，也不要据此启动桌面。

「Rehearse proxy and DNS failure」必须另行授权 `egress-lab --folder DIRECTORY --confirm`。会在空白引擎内创建临时网络和容器，使用合成配置，不需要账号或真实出口。只报告七阶段结果和清理状态，不能作为公网出口、实际登录或桌面安装验收。

仅按 [Windows 准备与诊断](docs/WINDOWS.md)执行。使用源码 ZIP 时先确认来源、校验摘要并解压至新目录。`py -3 tools/probe_host.py` 不进入客机。`deployment=false` 不代表没有保留数据，只表示未安装常驻服务。下载、进入已运行的专用实验环境、查询引擎、演练临时传输和测试回环连接需要分别确认。`probe` 通过不等于已授权 `engine`、`trial` 或 `loopback`。不接管已有发行版、不自动安装 WSL、不切换到远程主机。失败时按[阶段和错误码](docs/WINDOWS.md#启动进度与排错)报告，不转发原始输出，不把 `profile_exists` 视为授权重开。

## Apple Silicon 本机试验

首次预检仅缺 `colima_missing` 或 `docker_missing` 时，可请用户在启动窗口选择[用 Homebrew 准备缺少的工具](docs/NATIVE-ARM64.md#mac-本机入口)。查询可能联网，安装会改变本机环境，两次确认均由用户独立操作。不可代为同意、自动升级或降级、不经确认安装 Homebrew，也不要把安装授权延伸到下载离线包或创建客机。完成后重新检查 `blockers`。

在用户指定的 Mac 上，从可信源码目录运行 `python3 tools/probe_host.py`。顶层 `next` 只对应默认 Ubuntu 路线。只有用户明确选择本机实验，才看 `experimental_mac`；字段缺失或其 `next=stop` 时不要创建客机。工具存在不等于版本正确，按[本机说明](docs/NATIVE-ARM64.md)核对依赖、可用空间和离线包。不要改用服务器或本机直连。

1. 经同意执行 `mac/Harbor.command diagnose`，只报告脱敏 JSON。此步检查 Colima 版本，不启动客机。`blockers` 非空时先报告缺项，不自动更改依赖。`vm=absent` 表示未创建，`stopped` 表示已停机，`unverified` 需要人工核对，禁止覆盖。`busy=true` 时不要重复启动或停机。已有离线包用 `python3 tools/bundle_check.py --arch arm64 DIRECTORY` 断网校验，要求 `profile=desktop` 且 `ok=true`。缺包可让用户选择「Download or complete offline bundle」，未经授权不发起下载。
2. 用户确认创建或启动后，由用户双击 `mac/Harbor.command` 并在系统窗口输入配置。首次安装中断时，只有 `installation=interrupted`、未占用且确认原操作结束，才可请用户使用原版启动器[继续首次安装](docs/NATIVE-ARM64.md#继续首次安装)。再次诊断，分别记录 `services`、`desktop`、`chrome`、`claude`。不要把命令成功、窗口出现或钥匙串可用当作账号登录。`awaiting_consent` 由用户在工作空间内处理。
3. 另行取得公网探测授权后由用户在管理窗口检查独立出口，或执行 `mac/Harbor.command check-egress --json`。仅在退出码 0、`ok=true` 且 `egress=passed` 时继续。报告[脱敏类别](docs/TROUBLESHOOTING.md#独立出口诊断)，`unspecified` 不代表已核对指定出口。`diagnose` 不保留旧结果。请用户自行完成邮箱验证，勿收集验证码。停机前请用户保存、退出应用和启动器并确认。此流程不使用下列 Linux 宿主操作。

更换出口是会中断桌面工作的独立操作，不属于安装或公网检查授权范围。先核对 `diagnose`，让用户保存并退出应用、断开连接，用户确认后按[更换与恢复指南](docs/NATIVE-ARM64.md#更换或恢复独立出口)操作。`egress_change=pending` 时不得启动或重试切换；确认原操作终止后，请用户决定是否恢复。禁止索取或上传私有恢复文件。

Mac 私有备份会停止桌面服务，必须单独征得确认。请用户先保存、退出应用、断开连接并保持客机运行，再按[导出到 Mac](docs/NATIVE-ARM64.md#导出到-mac)自行选择安全目录。若只需检查已有备份，请用户在「Verify private backup offline」中自行选择本人导出且妥善保管的原名文件，无需停机。不要收集或上传归档、路径或摘要；只报告校验状态。校验通过不等于已经恢复。

Mac [从备份创建工作空间](docs/NATIVE-ARM64.md#从备份创建工作空间)会传输私有资料到新客机并沿用原出口启动桌面，须由用户单独确认。不要删除已有工作空间来显示入口。`installation=restore_pending` 只可继续同一份备份，不要改用普通安装或请求用户贴出密钥。

## Ubuntu 自动化约定

- 首先用 Python 3.10+ 执行 `python3 tools/probe_host.py`（Windows 可用 `py -3 tools/probe_host.py`）。只检测平台、工具入口与项目磁盘，不启动运行时。`next=stop` 时报告阻塞项，不能擅自切到远端。探测成功不等于 Docker 可用。
- 只有底座运行不算完整交付。经许可准备内部 Chrome，离线使用 `./harbor app install-chrome --offline <目录> --json`。用户打开 Chrome 后执行 `./harbor app browser-check --json`；遇到 `chrome_first_run` 交由用户处理，禁止代接受条款、读取邮件或验证码。窗口就绪与用户确认授权回调分别报告。
- `./harbor resources --samples 5 --json` 只读采样运行中的工作空间，不记录窗口或网页内容。解读见[基准记录](validation/RESOURCES.md)。

- 如管理员已经开启[本机任务接口](docs/CONTROL.md)，先查询其 `/v1/capabilities`，使用同一任务 ID 查询进度或恢复断开的事件流。不擅自扩大授权，不把 `accepted` 或 `interrupted` 当作成功，也不要为绕过去重而更换任务 ID。
- `./harbor capabilities --json` 离线返回命令、应用操作、安装字段和锁定更新版本。不读取运行配置、不访问 Docker。各子命令可用 `--help` 查询参数。
- 在仓库根目录执行 `./harbor doctor --static --json`；目标主机再执行 `./harbor doctor --json`。无 `.env` 时只做主机预检，不能据此报告安装成功。
- `./harbor init --stdin --json` 从标准输入读取单个 JSON 对象，仅写配置；也可在新目录用 `./harbor install --stdin --json` 安装。输入仅来自部署者的受保护通道，不通过命令参数、聊天或日志传递。
- 所有值为字符串。`EGRESS_MODE` 为 `direct`（默认，`{}` 即可）或 `shadowsocks`；`shadowsocks` 必需 `EGRESS_SERVER_IP`、`SS_PASSWORD`，`direct` 时这两项必须为空或省略。只给代理字段而不给 `EGRESS_MODE` 时按 `shadowsocks` 处理。可选 `EGRESS_SERVER_PORT`、`DNS_UPSTREAM_IP`、`DNS_UPSTREAM_PORT`、`SANDBOX_TZ`、`EXPECTED_EGRESS_IP`、`SANDBOX_UID`、`SANDBOX_GID`。其余使用 `.env.example` 固定值。不接受 Compose 或镜像覆盖。
- `./harbor status --json` 返回 `services`；`absent` 表示未创建，不表示查询失败。只有收到明确授权才调用 `start` 或 `stop`。安装中断先确认原任务结束、目录和数据无误，再执行 `./harbor install --json`，不带 `--stdin`。
- 启动后先执行 `./harbor doctor --local --json`，仅检查本地容器、网络隔离和回环服务，不访问 Tailscale 或公网。其通过不代表出口或授权设备可用。
- `./harbor doctor --runtime --json` 包含外部 IP 查询、直连阻断与私有访问检查，需单独授权。本地或 Serve 检查失败时不发起公网探测。不自动做故障注入或重启。
- 独立新机的 `./harbor acceptance before-reboot <编号> --json` 与 `after-reboot` 用于[两次采样](validation/CLEAN-HOST.md#重启前后比对)，不代表获准重启。仅在获准时使用 `--runtime`。不能将窗口可见当作账号登录成功，也不能将两次采样替代启动过程观测。
- `./harbor app status --json` 查看应用状态。`install-chrome`、`install-claude`、`setup-keyring`、`update-claude` 需逐项确认。`busy` 或 `recovery` 为真时不要重试。
- 仅在明确授权的维护窗口，保存工作并停机后执行 `./harbor backup <新绝对路径> --json`。`./harbor restore <备份绝对路径> <新绝对路径> --json` 只恢复到独立目录。备份未加密，绝不上传。详见[恢复与回滚](docs/BACKUP.md)。
- `./harbor open --json` 返回私有 `url`，不要转存到日志。`./harbor update claude` 只更新 Claude Desktop。`./harbor app rollback-claude <快照绝对路径>` 仅停机时使用，遇到 `rollback_pending` 先人工核对，不能自动重试。卸载必须先备份并经明确授权，`./harbor uninstall --confirm` 仅移除已停止容器。
- 非交互式 `--json` 操作的进度事件按行写入 stderr，字段为 `command` 和 `step`；交互输入提示和参数解析错误不属于进度事件。
- 正常调用 stdout 为单个 JSON 对象，含 `command`、`ok`、`checks`、`steps`；失败看 `error` 与 `hint`。进度发往 stderr。退出码 0 成功、1 检查或操作失败、2 参数错误。遇到冲突、超时或结果不明确时停止并核对，不盲目重试。

按[独立验收清单](validation/CLEAN-HOST.md)交付；禁止将静态校验或模拟测试当作真实部署。
