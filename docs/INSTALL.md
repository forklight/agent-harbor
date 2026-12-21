# 安装第一台工作站

这是实验性 CPU 新装路径。已有桌面、数据迁移、GPU 或自定义 Compose 请走[手动指南](REPRODUCE.md)，不要在两条路径之间交替执行初始化。

以下默认流程不适用于 ARM64。[独立 ARM64 客机实验](NATIVE-ARM64.md)需要显式选择平台与离线包，尚非正式支持。

## 1. 准备

在独立 Ubuntu 24.04 x86_64 上，由宿主管理员按[依赖说明](REPRODUCE.md#41-安装宿主依赖)安装 Python 3、Git、curl、Docker Engine 和 Compose 插件、OpenSSH。仅使用 SSH 隧道时无需 Tailscale；`open`、`doctor --runtime` 和 `acceptance --runtime` 会检查 Serve，需另装 Tailscale。向导不改宿主软件、路由或访问权限。项目所在分区至少留 10 GiB（预检门槛，不是容量保证），另为 Docker 镜像、应用解压、资料和备份预留空间。

准备自己的固定代理 IPv4、TCP 端口（不能为 53）、`2022-blake3-aes-128-gcm` 的 16 字节 Base64 密钥、可经该代理访问的 TCP DNS 与显示时区。不要把真实值交给聊天工具。

## 2. 在目标机安装

```sh
git clone https://github.com/forklight/agent-harbor.git
cd agent-harbor
./harbor doctor --static
sudo -v
./harbor doctor
./harbor install
```

使用可信版本，先核对来源；摘要不能证明发布者身份。`sudo -v` 在当前终端确认管理员权限；向导只用非交互 sudo 调用本机 Docker。保留默认 UID/GID，与当前非 root 管理员一致。密钥输入不回显。默认 DNS `1.1.1.1:53` 经隧道访问，时区 `Etc/UTC`，均可调整。可先用 `./harbor init` 仅写私有 `.env`，再运行安装。

安装依次生成代理配置和干净桌面、检查 Compose、拉取固定镜像、构建防火墙并启动服务。中断后参见[恢复说明](TROUBLESHOOTING.md)。容器运行不代表可登录或网络验收通过。等待桌面首次初始化后运行 `./harbor doctor --local`，在不访问公网检测站和 Serve 的情况下检查本机运行状态。失败时先修复，不要开放访问入口。

### 离线镜像安装

**下载前估算**：选择项目外已存在的独立目录，执行 `python3 tools/bundle_check.py --arch amd64 --plan DIRECTORY`。Apple Silicon 完整包改用 `--arch arm64`。不联网、不写文件，也不返回本机路径。`missing` 按组件统计待补齐的文件数，`recoverable` 是可在本地恢复的完整残片数，`estimated_bytes` 已扣除可尝试续传的 `partial_bytes`。若服务器不支持续传，实际下载量可能更大。

`mode=plan` 的 `ok=true` 只说明完成了估算且空间初检通过，**不代表离线包校验通过**。需要下载时，下载盘可用空间须至少为估算量加 64 MiB，不包括解压和创建客机所需空间。换用其他架构时请新建目录。制品版本变更后须用通过完整校验的两套 `base` 文件更新 `tools/offline-sizes.json`，该表只用于估算，不能替代固定摘要。

传输前后可用 `python3 tools/bundle_check.py --arch amd64 DIRECTORY` 只读校验，不联网、不启动 Docker、不读取工作空间配置。默认校验底座和 Chrome；`--arch arm64` 默认校验完整 Mac 桌面包，包含 Claude 与钥匙串依赖。仅底座可显式加 `--profile base`，不能用底座检查代替完整包验收。Windows 准备机可用 `py -3 tools/bundle_check.py --arch arm64 DIRECTORY` 试验校验，尚未实机验证，不表示 Windows 可以运行工作空间。

成功返回 `ok=true`、已核验的文件数和字节数。失败退出码为 1，`error` 为 `directory`、`base`、`chrome`、`claude` 或 `keyring`，指出首先失败的部分；不输出路径或原始异常。检查只覆盖固定清单所需文件，不代表额外文件安全或镜像仓库在线。

已知大小且至少 8 MiB 的制品支持续传（[Windows 准备端](WINDOWS.md)仍待实机验证）。网络中断后先确认原进程已退出，再用相同目录和参数运行。保留私有 `.partial` 文件；仅在完整长度和 SHA-256 通过后才发布为正式制品。已完整下载但未改名的大文件也会先在本地核验，无需为这些文件请求仓库令牌。若服务器拒绝续传，`fetch_images.py` 丢弃该文件的残片并以 3 退出，确认后可重新下载。不同架构须使用不同目录；`--arch arm64` 仅供[本机研发验证](../validation/APPLE-SILICON.md)，不是正式安装目标。

目标机无法访问镜像仓库时，用此流程替代上面的 `./harbor install`。两端使用同一个可信版本。准备机只需 Python 3.10+、curl 和联网能力，不需要 Docker，可使用 Apple Silicon Mac。目标机仍需宿主依赖和 Docker 的 containerd 镜像存储。默认目录约 1.76 GB，含固定版 Chrome；仅测试底座可传 `--base-only`（约 1.12 GB，不会删除已有文件）。另为归档与解压留空间。

```sh
# 准备机：从可信源码目录运行。使用项目外专用空目录，只传输这个目录。
./harbor doctor --static
python3 tools/fetch_images.py "$HOME/harbor-images"
python3 tools/bundle_check.py --arch amd64 "$HOME/harbor-images"
scp -r "$HOME/harbor-images" user@host:~/

# 目标机：另行传入同版本源码并进入项目目录
./harbor doctor --static
sudo -v
./harbor doctor
./harbor install --offline "$HOME/harbor-images"
./harbor doctor --local
./harbor app status
# 桌面就绪、没有进行中的任务且尚未安装 Chrome 时：
./harbor app install-chrome --offline "$HOME/harbor-images"
```

下载工具选择 Linux/amd64，复用校验通过的文件。目标端从固定摘要核对索引、清单、配置、所有层和四个 Alpine 包，导入本地镜像，在无网络临时容器中安装防火墙依赖。启动禁用拉取和构建，不会切换到在线安装。中断后先检查状态，再用相同参数继续。导入会保留 `agent-harbor/` 下带随机标签的镜像，卸载不会自动清理。备份不含镜像，异机恢复需另备同版离线目录。

底座与 Chrome 分步安装；`install --offline` 本身不安装应用。Chrome 离线层由宿主核验，再通过标准输入交给非 root 桌面用户，二次校验长度和摘要后解压，不挂载整个离线目录。首次启动后服务仍会尝试使用配置的代理；Claude 下载、邮箱登录、代理出口、Serve 和公网验收不在离线范围内。不要把 `.env`、代理配置或桌面资料放进镜像目录。

## 3. 私有连接与验收

管理员确认访问名单和现有路由后，按[私有访问步骤](REPRODUCE.md#5-tailscale持久-https-入口)配置 Tailscale Serve。不要直接开放 3001。用授权设备打开节点 HTTPS 地址，在侧边栏展开 [Harbor 常用操作](DESKTOP-CONTROLS.md)，按需安装应用。用[文件管理器](FILES-NOTIFICATIONS.md)上传一份测试表，关闭网页、重新连接、下载并比对。

经授权后运行 `./harbor doctor --runtime`，会查询公网 IP、尝试一次应被拦截的直连并读取 Serve 状态。另按[验收清单](../validation/CLEAN-HOST.md)逐项实测。日常用 `./harbor status` 查看三项容器状态；保存工作后才可 `./harbor stop`，用 `./harbor start` 启动已有容器。两者不删除桌面。

独立测试主机可用 `./harbor acceptance` [比对重启前后的状态](../validation/CLEAN-HOST.md#重启前后比对)。它不是安装必需步骤，不要在已有个人工作站上为验证代码而重启。

## 应用管理

完整工作空间需要内部 Chrome，宿主浏览器仅用于进入桌面。先运行 `./harbor app status`。桌面就绪且尚无 Chrome 时，用 `./harbor app install-chrome` 在线安装，或按上节离线安装。打开工作桌面的浏览器，由用户自行处理首次启动条款。运行 `./harbor app browser-check --json` 检查本机诊断、安装版本、层标记、代理策略文件和窗口。`chrome_first_run` 表示检测到已知英文提示；其他语言或版本应人工核对。检查不证明网络、邮箱或登录成功，不读取验证码。

按需运行 `./harbor app install-claude` 安装 Claude 和钥匙串。若 Claude 应用层已装但钥匙串缺失，正常退出 Claude 后使用 `./harbor app setup-keyring`。由用户在内部 Chrome 完成邮箱验证和应用授权，确认返回应用。不要向 Agent 提供凭据或验证码。Chrome 进程沙箱仍未解决，先阅读[风险说明](SECURITY.md)，不要在运行不可信代码的桌面登录敏感邮箱。

更新前先执行[离线备份与恢复演练](BACKUP.md)。`./harbor app update-claude` 仅安装锁定增量包。CLI 与侧边栏共用操作锁；超时或断开不代表容器内任务已退出，先查看 `./harbor app status --json`，确认进程、版本和恢复状态后再决定下一步。

`./harbor update claude` 是同一更新操作的简写，不更新宿主机、镜像或工作站模板。需要退回旧应用时按[应用层回滚](BACKUP.md#仅回滚-claude-应用层)操作。

## 找回入口与移除容器

运行 `./harbor open` 核对本机工作站与 Serve 设置，显示唯一匹配回环后端的私有 HTTPS 地址。命令不打开服务器上的浏览器，不修改 Tailscale，不验证客户端访问权限。只在自己的授权设备上打开地址，不要公开粘贴节点网址。仅使用 SSH 的部署请按[手动访问说明](REPRODUCE.md)连接。

不再使用这组容器时，先保存工作、执行 `./harbor stop` 并完成[离线备份](BACKUP.md)。在确认目标目录和容器归属后执行 `./harbor uninstall --confirm`。它只移除已停止的本组容器，保留 `.env`、`.harbor/`、数据、项目网络、镜像及访问设置。在原目录重新执行 `./harbor install` 可用原数据重建服务。若永久退役，须由管理员另行检查并撤销专用 Serve 和 SSH 转发，避免入口指向后续占用同一端口的其他程序；自行处理私密文件和备份。
