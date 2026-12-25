# 工作区账号管理

适用：Linux amd64 Webtop。点击桌面底部最左侧的 **0: Harbor**，或打开 **Harbor actions → Manage accounts**。快捷键是 `Control+Return`，松开后按 `a`（原 `d`、`5` 也可用）。旧工作区先按[已有部署接入](DESKTOP-CONTROLS.md#已有部署接入)更新工具和 i3 配置。侧栏只发送打开面板的固定动作，凭证在远程桌面内输入，不经侧栏任务 API。桌面有控制权限的人都能操作账号。

首次使用进入 **0: Harbor → Credentials**。不需要先有账号。重复打开 `harbor-accounts panel` 会回到同一个控制中心，关闭主窗口会切回上一工作区。底栏可切到浏览器、Claude 和 ChatGPT。点 **Add credential** 后填写非敏感别名和密钥或单行 OAuth JSON；点 **Pin** 指定一个账号，点 **Unpin** 恢复新会话轮换。橙线表示当前路由设置，不表示上游已验证。调整 GPT 账号不会自动启动网关。没有 GTK 3 / PyGObject 时手动入口回退到终端菜单。下文的数字和字母是 `harbor-accounts menu` 的终端按键。

| 入口 | 凭证归谁管理 | 实际行为 |
| --- | --- | --- |
| GPT / API key | Harbor | 多把 OpenAI API Key 通过原有 `127.0.0.1:2080` 代理建立到 `api.openai.com:443` 的 TLS 隧道，不依赖 CLIProxyAPI。 |
| GPT / Codex OAuth | Harbor 管理别名与选择；可选适配器负责协议和刷新 | 每份授权独立目录、独立按需进程。不能把一份授权当作另一个人的席位，也不用于绕过配额。 |
| Claude / Official OAuth | 官方 Claude Desktop 和它的钥匙串 | 按 `c` 打开客户端，从应用内完成登录、切换或退出。`p` 暂停 Harbor 后续启动和自动恢复，`r` 恢复。不会终止现有进程、注销或吊销授权。 |

## Claude 连接设置

点 **Claude Desktop → Connection settings**。默认是 **Official only**。**Official + local proxy** 只为单独配置的 API 客户端提供服务，不读取 Claude Desktop 登录，不改变它的出网、会话或钥匙串。首次填写别名和独立的 Anthropic API key，点击 **Save and enable proxy** 后会保存并启动；启动失败时密钥仍保留。选择 **Official only** 并确认后停止该代理，不清除密钥。通过 **Saved keys** 可管理已保存的密钥；再次启动请点 **Start proxy**。Gemini 和添加新提供商尚未实现。

- **Copy endpoint** 只复制 `http://127.0.0.1:8319`，不复制密钥。仅向同一隔离工作区的可信客户端提供 `~/.harbor-accounts/anthropic/client-token` 中的本地令牌，通过 `x-api-key` 或 `Authorization: Bearer` 二选一发送。不要把令牌发到其他地址。GPT 的本地令牌不能访问此服务。
- 仅接受 `POST /v1/messages`、`POST /v1/messages/count_tokens` 和相应 SSE；不支持任意路径、查询参数、beta 标头或模型列表。只通过 `127.0.0.1:2080` 隧道连接 `api.anthropic.com:443`。同 GPT 的会话绑定规则；没有会话标识时按请求轮换。只合并数据权限相同、允许互换的密钥。
- 本地密钥未加密，独立存放于 `~/.harbor-accounts/anthropic/`。添加时可在工作区内执行 `harbor-accounts anthropic add studio api-key`，交互式隐藏输入。`harbor-accounts anthropic start` 和 `harbor-accounts anthropic stop` 不控制 GPT 网关或 Claude Desktop。工作区重启后代理需手动启动。

## 使用 GPT 凭证池

1. 按 `1`，输入非敏感别名，例如 `personal`、`team`，选择类型并输入密钥。每份凭证重复一次。使用 OAuth 前先安装下方可选适配器。只把**允许互相替代且具有相同数据权限**的凭证放入同一个池；客户、组织之间须用独立工作空间。
2. `7` 选择池模式，`6` 指定固定别名。按 `8` 启动。面板的 `enabled` 是本地选择，并不表示上游验证过授权或余额。
3. 已在 Webtop 内安装官方 Linux ChatGPT 的用户可按 `g` 请求打开独立配置。程序路径为 `/usr/lib/chatgpt/codex-launcher`。本功能不安装 ChatGPT，也不降低 Electron 隔离；若系统不支持原生启动，使用同一工作区内的 Codex 客户端。它不接管 ChatGPT 网页、云端功能或普通账户登录。
4. `2` 替换、`3` 启用、`4` 停用、`5` 本地移除。替换或删除使用中的 OAuth 前先停用，等请求结束。固定账号不可直接删除。CLI 操作示例（在**工作区终端**内运行）：

```sh
harbor-accounts gpt add personal api-key
harbor-accounts gpt add team api-key
harbor-accounts gpt pool
harbor-accounts gpt start
harbor-accounts status
CODEX_HOME="$HOME/.harbor-accounts/codex" codex
```

切换与维护不需要重启桌面：

```sh
harbor-accounts gpt pin team
harbor-accounts gpt disable personal
harbor-accounts gpt replace personal api-key
harbor-accounts gpt enable personal
harbor-accounts gpt pool
harbor-accounts claude open
```

GPT 客户端仅使用生成的本地访问令牌，原 `~/.codex` 不变。对于已独立运行的应用容器，由管理员在维护窗口将 **`codex/config.toml` 这一份客户端配置**挂载到该客户端独立的 `CODEX_HOME`（先备份旧配置），不要挂载整个账号目录。必须共用受保护的 firewall 网络空间。旧客户端不会因安装工具而自动改道。若原来有独立 8317 服务，核对使用者后再决定是否停用，不要让两个服务同时刷新同一份 OAuth。

## 可选 Codex OAuth 适配器

在可信设备取得 `router-for-me/CLIProxyAPI` 的 `v8.1.3` 原始发行归档 `CLIProxyAPI_8.1.3_linux_amd64_no-plugin.tar.gz`。在工作区内从标准输入安装；程序校验固定的归档与二进制 SHA-256，不运行下载脚本、不启用管理页面、插件或远程监听。只用 API Key 和 Claude 不需要此步骤。

```sh
harbor-accounts gpt install-adapter < CLIProxyAPI_8.1.3_linux_amd64_no-plugin.tar.gz
harbor-accounts gpt add account1 codex-oauth < "$HOME/private/authorized-codex.json"
```

仅导入本人有权使用、主动提供的单份 `type=codex` 记录，必需 `account_id`、`access_token`、`refresh_token`，可保留 `id_token`、`email`、`last_refresh`、`expired`。不接受停用的记录，不继承单账号代理、任意上游地址或其他供应商设置。大文件或多行 JSON 使用标准输入，不粘贴到命令行。源文件由用户另行妥善处理。不扫描宿主机凭证、不读取 Claude 令牌、不代替用户授权。

## 路由、存储和回退

- GPT 客户端入口仅为 `127.0.0.1:8318`。支持 `GET /v1/models`、`POST /v1/responses`、`POST /v1/responses/compact` 和 SSE，不代理任意 URL、WebSocket、文件或管理接口。模型列表取固定或首个启用账号，不代表所有账号均可用。
- 池模式按新会话轮换。优先使用 `session_id`、`X-Session-ID`、`conversation_id` 或 `prompt_cache_key`，缺失时按请求轮换。最近 4096 个绑定保留在内存；网关重启或淘汰后重新分配。固定模式覆盖池选择。停用已绑定凭证会拒绝该会话的新请求；恢复原凭证或新建会话。上游报错、限额、适配器或代理不可用时不跨身份重放，不直连。
- `~/.harbor-accounts` 为单用户私有目录（0700），GPT 密钥与授权是**未加密的本地文件**（0600），不属于 Claude 钥匙串。同一桌面用户的其他应用也可能读取它们。注意剪贴板、录屏和私有备份的访问权限，使用加密磁盘。不得提交、上传至项目目录或把它作为文件管理根目录。Claude 官方登录、钥匙串解锁及冷启动保持仍需用户在客户端验证。
- 控制中心在桌面常驻，不自动启动网关和适配器。启动后断开浏览器不停止网关。OAuth 适配器每个被使用的账号至多一个进程，停用后等在途请求结束再退出。内存随使用的账号数增加；未在 Linux 实测完整资源成本，不默认启用。工作区停止后，下一次使用时手动启动网关。
- `harbor-accounts gpt stop` 停止接受新请求并等待在途请求结束，`status` 显示 `stopped` 后可恢复原客户端配置。若暂停过 Claude，回退前执行 `harbor-accounts claude resume`。删除本地凭证不会撤销上游授权；撤销须到对应服务完成。私有快照包含账号目录，恢复旧副本后可能要重新授权。
