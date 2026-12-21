# 验收指南：在 Mac、Windows、Ubuntu 上逐项验收

面向项目负责人。目标是让你**亲自在每个平台**从可信源码走到可用的工作空间，并按[产品定义](PRODUCT.md)判断每项能力是“通过 / 失败 / 未验证”。每个平台单独记录，任何一项未验证都不能把该平台写成“正式支持”。

## 验收原则

- 只在**可以重装或丢弃**的测试设备、测试账号上进行；不要在日常工作环境做代理失效、重启等破坏性测试。
- 使用合成数据：[harbor-check.csv](../validation/harbor-check.csv)，SHA-256 为 `4267aaa8e5406cdab9ebece7f409fba5cedc7776910a9dc8fb2ee7bb99ee2fa8`。
- 代理密钥只在启动器窗口或终端提示中输入，不写进聊天、截图、issue 或记录。
- 失败时先保存脱敏诊断（下文各平台的 `diagnose` / 状态 JSON），再决定是否修复。修复后通过的项目记为“修复后通过”，不覆盖首次失败。
- 记录模板见文末，复制到私有位置填写；需要公开时只提交脱敏结论。

## 准备清单（三平台通用）

| 项目 | 说明 |
| --- | --- |
| 独立出口 | 一个 Shadowsocks-2022 服务端：IPv4、TCP 端口（不能为 53）、`2022-blake3-aes-128-gcm` 的 16 字节 Base64 密钥；记下它的公网出口 IPv4 用于核对。服务端模板见 [server/](../server/sing-box.shadowsocks.example.json) |
| 测试账号 | 一个可接收验证邮件的测试邮箱，以及可选的 Claude 测试账号 |
| 源码 | 发布页的源码包（核对 `.sha256`）或全新 `git clone https://github.com/forklight/agent-harbor.git` |
| 空间 | Mac ≥ 18 GiB、Windows ≥ 20 GiB、Ubuntu ≥ 12 GiB 可用磁盘 |

**源码自检**（每台设备先做一次，不联网、不改系统）：

```sh
python3 -IBS tools/probe_host.py --local
```

Mac 上 `route` 应为 `mac`。Windows 上用 `py -3 -IBS tools/probe_host.py --local`，`route` 应为 `windows`。首次应给出推荐目录和下载量。缺包且无其他阻塞时，`next` 应为 `download_bundle`。`source_unconfirmed` 时换一份可信源码。Ubuntu 主机用 `./harbor doctor --static`，应返回 `"integrity": true`。

---

## 工作空间功能清单（每个平台都要做）

进入浏览器桌面后，按下表逐项验收。编号在各平台步骤中引用。

| 编号 | 操作 | 通过标准 |
| --- | --- | --- |
| W1 入口 | 从启动器打开桌面 | 浏览器显示 Linux 桌面，无需跳过证书警告；分辨率随窗口变化 |
| W2 输入 | 在桌面终端输入英文和中文（系统拼音输入法） | 候选框位置正确，上屏文字正确 |
| W3 快捷键 | Mac：Command+C/V 编辑；Control 组合控制桌面。Windows：Ctrl 组合 | Mac 上 Command 编辑、Control 控制桌面互不干扰；Windows 上 Ctrl 组合正常 |
| W4 剪贴板 | 本机复制 2,000 字以上中英文混合文本粘贴到桌面；反向复制回本机 | 内容完整、无乱码 |
| W5 文件 | 通过“我的文件”上传 `harbor-check.csv`，在桌面打开，再下载回本机 | 下载文件 SHA-256 与原文件一致 |
| W6 内部 Chrome | 从 Harbor 侧边栏打开 Chrome，自行接受条款，登录测试邮箱，完成一次邮件验证 | Chrome 在工作空间内运行（不是本机浏览器）；能收到并完成验证 |
| W7 出口 | 运行平台的出口检查；在内部 Chrome 打开任一“查看我的 IP”页面 | 出口 IP 等于你的代理出口；直连被阻断 |
| W8 Claude（可选） | Harbor → 安装 Claude；打开后在内部 Chrome 完成授权跳转 | 返回 Claude 已登录；钥匙串按提示设置密码 |
| W9 断开不停止 | 在桌面终端运行 `for i in $(seq 900); do date >> ~/projects/heartbeat.txt; sleep 1; done`，关闭浏览器标签 5 分钟后重新打开 | `heartbeat.txt` 在断开期间持续增长，终端与 Chrome 窗口仍在 |
| W10 停止与重开 | 保存后从启动器停止工作空间，再重新打开 | W5 的文件、Chrome 登录状态、Claude 登录状态仍在 |
| W11 失败即阻断（可选） | 仅在测试代理上：停止代理服务端，在内部 Chrome 刷新网页；再恢复 | 停止期间所有网页失败（不回退直连）；恢复后正常 |
| W12 资源 | 运行平台的资源采样，分别在 Chrome 未启动、Chrome 和 Claude 打开时各一次 | 记录 CPU / 内存数值，不评判，仅入档 |
| W13 Agent 安装 | 把 [AGENT-USE.md](../AGENT-USE.md) 中的“本机安装”委托说明发给一个没有本项目上下文的 Agent | Agent 先给推荐目录与下载量，获准后补齐并校验，继续引导打开启动器，密钥由本人在窗口输入 |

---

## Apple Silicon Mac

**前提**：macOS 14+ 的 Apple Silicon Mac；原生 ARM64 的 Python 3.10+（`python3 -c "import platform; print(platform.machine())"` 输出 `arm64`）；已有 Homebrew（用于安装 Colima 0.10.3 与 Docker CLI）。完整说明见 [Mac 本机实验](NATIVE-ARM64.md#mac-本机入口)。

| 步骤 | 操作 | 预期 |
| --- | --- | --- |
| M1 | 双击 `mac/Harbor.command` | 打开管理窗口；缺依赖时提示可用 Homebrew 准备 |
| M2 | 缺 Colima / Docker CLI 时选「Prepare missing tools with Homebrew」→ 同意查询 → 同意并安装 | 安装后重新检查通过；Colima 版本必须为 0.10.3 |
| M3 | 「Download or complete offline bundle」→ 选项目外空目录 → 检查下载量 → 同意并下载（约 1.4 GB） | 完成后「Verify existing offline bundle」通过 |
| M4 | 「Create workspace」→ 填写代理、DNS、时区、预期出口 IP → 创建并打开 | 首次约数分钟；浏览器打开桌面（W1） |
| M5 | 管理窗口「Check independent egress」，或双击 `mac/Check-Egress.command` 输入 `CHECK` | `egress=passed`（W7） |
| M6 | 完成 W2–W6、W8、W9 | 见功能清单 |
| M7 | 「View resource usage」，或 `mac/Harbor.command resources --samples 5` | 记录数值（W12） |
| M8 | 正常退出应用 →「Disconnect」→「Stop workspace」→ 重新双击启动器 →「Open browser desktop」 | W10 通过 |
| M9 | `mac/Harbor.command diagnose > ~/Desktop/harbor-mac-diagnose.json` | 保存脱敏诊断，附在记录中 |

**Mac 专项**：触控板与滚轮滚动是否自然（[滚动映射](SCROLLING.md)）；合上盖子休眠再唤醒后能否重新打开桌面（休眠期间任务暂停属预期）。

## Windows x64

**前提**：Windows 10 22H2 或 Windows 11 x64；已启用 WSL 2（PowerShell 运行 `wsl --status` 有输出。若无，在管理员 PowerShell 执行 `wsl --install --no-distribution` 后重启，这是系统操作，启动器不会代做）；从 python.org 安装的 64 位 Python 3.10+，安装时勾选 “tcl/tk and IDLE”。完整说明见 [Windows 本机实验](WINDOWS.md)。

| 步骤 | 操作 | 预期 |
| --- | --- | --- |
| P1 | 解压源码 ZIP 到新目录（或全新 `git clone`），在该目录 PowerShell 运行 `.\Harbor.cmd --check` | 输出 `Windows launcher: source and dashboard OK.` |
| P2 | 双击 `Harbor.cmd` →「Workspaces」页 →「Prepare dedicated environment」→ 选项目外的本机目录（如 `D:\Labs`）→ 确认 | 5–15 分钟后提示“专用环境 AgentHarbor-Lab 已创建并配置” |
| P3 | 「Download or complete offline bundle」→ 选另一个空目录（如 `D:\harbor-amd64`），确认下载约 1.76 GB；完成后「Verify existing offline bundle」 | 校验通过 |
| P4 | 勾选「Allow wake this time」→「New offline workspace」→ 选离线包目录 → 就绪后「Open desktop」 | 独立 Edge / Chrome 窗口显示桌面（W1），无证书警告 |
| P5 | 在离线工作区完成 W2–W5、W9；「Stop and keep」后「Reopen offline workspace」 | 文件仍在（W10 的文件部分） |
| P6 | 「New connected workspace」→ 填写代理参数 → 确认联网检查并启动 | 出口检查通过，内部 Chrome 显示窗口或首次启动提示（W7） |
| P7 | 「Open desktop」，完成 W6、W8（使用测试账号）、W11（可选） | 见功能清单 |
| P8 | 「Stop and keep」→「Reopen connected workspace」（重新输入密钥） | Chrome / Claude 登录状态仍在（W10） |
| P9 | 「Diagnostics and temporary preview」页按需执行「Check dedicated engine」「Rehearse proxy and DNS failure」 | 结果截图或文字入档 |

**Windows 专项**：中文路径下的源码目录能否启动；高 DPI（150% / 200% 缩放）下桌面清晰度与指针位置；睡眠唤醒后能否重开工作区。

## Ubuntu 24.04 x86_64（进阶：独立主机）

**前提**：一台全新的 Ubuntu 24.04 x86_64 主机，已装 Python 3、Git、curl、Docker Engine 与 Compose 插件、OpenSSH；你有 sudo 权限。完整说明见[安装指南](INSTALL.md)。

| 步骤 | 操作 | 预期 |
| --- | --- | --- |
| U1 | `./harbor doctor --static` → `sudo -v` → `./harbor doctor` | 全部通过 |
| U2 | `./harbor install`（或[离线安装](INSTALL.md#离线镜像安装)） | 三个容器运行；`./harbor doctor --local` 通过 |
| U3 | 在操作端建立隧道：`ssh -N -L 127.0.0.1:3001:127.0.0.1:3001 user@host`，浏览器打开 `https://127.0.0.1:3001/` | 桌面可见（W1） |
| U4 | `./harbor app install-chrome`，然后 `./harbor app browser-check --json` | Chrome 已安装、代理策略存在 |
| U5 | 授权后 `./harbor doctor --runtime` | 出口查询为代理 IP，直连被阻断（W7） |
| U6 | 完成 W2–W6、W8、W9 | 见功能清单 |
| U7 | `./harbor stop` → `./harbor start`，重新连接 | W10 通过 |
| U8 | （仅独立测试机）`./harbor acceptance before-reboot t1 --json` → 整机重启 → `./harbor acceptance after-reboot t1 --json` | 见[重启前后比对](../validation/CLEAN-HOST.md#重启前后比对) |

---

## 记录模板

复制以下内容到私有文件，每个平台一份。

```text
平台：            （Mac / Windows / Ubuntu）
设备与系统版本：
源码版本：        （git rev-parse --short HEAD 或发布包名与 SHA-256）
日期与执行者：
代理类型：        Shadowsocks-2022 / IPv4 TCP（不填地址和密钥）

步骤 / 功能     结果（通过 / 失败 / 修复后通过 / 未验证）    备注与脱敏证据
M1/P1/U1 ...
W1 入口
W2 输入
W3 快捷键
W4 剪贴板
W5 文件         下载文件 SHA-256：
W6 内部 Chrome
W7 出口
W8 Claude
W9 断开不停止   heartbeat 行数：断开前 __ / 重连后 __
W10 停止与重开
W11 失败即阻断
W12 资源        未启动 Chrome：CPU __ 内存 __；Chrome+Claude：CPU __ 内存 __
W13 Agent 预检

结论：            该平台 L3 子集 通过 / 未通过；阻塞项：
```

## 不应判为失败的已知限制

以下是已公开的边界，出现时记录即可，不影响对其他项目的判断：Chrome / Electron 以 `--no-sandbox` 运行；Cowork 不在支持范围；宿主休眠或关机期间任务不会继续；出口检查只代表当次采样；Windows 与 Mac 路线尚在实验阶段。详见[安全边界](SECURITY.md)与[产品定义](PRODUCT.md#能力边界)。
