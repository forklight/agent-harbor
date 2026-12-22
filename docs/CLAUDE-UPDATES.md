# Claude Desktop 原地升级

在 amd64 PRoot 桌面，先点 **Check for Claude Desktop updates**。面板通过现有工作区代理请求 Anthropic 的 HTTPS stable 软件包索引，记录新版的版本、大小和 SHA-256。发现新版后，先保存工作，再点 **Quit & update Claude Desktop**。面板先校验安装包和依赖，再请求 Claude 正常退出，随后备份并原地安装。若应用没有退出，升级会停止。手动调用更新脚本且不传参数时仍使用仓库锁定的版本。面板接入、进度和恢复说明见 [常用操作面板](DESKTOP-CONTROLS.md)。

维护已有沙盒时，优先更新现有 Debian PRoot 内的官方 `claude-desktop` 包。不要直接运行 `proot-apps update claude`：上游流程会先删除应用 rootfs，再下载新层，可能丢失后装的 Secret Service、开发工具入口和 `xdg-open` 修补。固定安装器的 `--replace` 也不是查找新版；它仍安装 `apps.lock.json` 中指定的层。

## 维护步骤

面板会显示部分下载、已下载和等待管理员审核。下载时可以点 **Pause download**；暂停或中断后，点 **Resume Claude Desktop update**，会尝试从已保存的位置续传，且仍校验完整安装包的大小和 SHA-256。审核受阻时，面板会隐藏安装入口，避免重复点击。

如果代理下载太慢，管理员可先在面板检查新版并等待当前下载结束，再在部署宿主机明确执行 `python3 tools/update-claude.py --stage-on-host /path/to/webtop-data`。此命令使用宿主机的网络设置，校验完整包并写入专用缓存，不会安装软件或修改工作区代理。随后刷新面板即可看到已下载状态。维护脚本复核通过后，可运行更新器的 `--preflight` 重新校验已检查的版本；命令会在工作区内执行安装前检查，不退出或安装 Claude。

1. 从 [Anthropic stable amd64 Packages](https://downloads.claude.ai/claude-desktop/apt/stable/dists/stable/main/binary-amd64/Packages) 选择明确版本，记录 `Filename`、`Size` 和 `SHA256`。可经沙盒既有代理下载对应 `.deb`，也可在管理端下载后经 SSH 传入。将与版本锁一致的安装包预传为 `/config/.cache/sandbox-claude-update/<SHA256>.deb`，面板便会使用它。安装前会在沙盒内重新核对大小和 SHA-256。
2. 在普通 Webtop 用户的桌面终端，用现有 PRoot 执行 `apt-get -s --no-install-recommends install /config/…/claude-desktop.deb`，检查依赖计划。比较新包的维护脚本与已装版本；出现意外系统更改时先检查原因。
3. 正常退出 Claude，确认主进程退出。私下备份完整 Claude rootfs、`/config/.config/Claude/`、`/config/.local/share/keyrings/`、启动器、DBus 激活服务和默认浏览器配置。备份含账号状态，目录应为 0700，归档应为 0600，不能提交仓库。
4. 依赖已满足时，在普通桌面用户下执行下列命令；`DEB` 必须指向刚刚校验的具体制品：

   ```sh
   ROOT=/config/proot-apps/ghcr.io_linuxserver_proot-apps_claude
   DEB=/config/path/to/verified/claude-desktop.deb
   export DEBIAN_FRONTEND=noninteractive
   /config/.local/bin/proot -0 -R "$ROOT" \
     /usr/bin/dpkg --force-confold -i "$DEB"
   /config/.local/bin/proot -R "$ROOT" /usr/bin/dpkg --audit
   /config/.local/bin/proot -R "$ROOT" \
     /usr/bin/dpkg-query -W claude-desktop
   ```

   `-0` 只在用户可写 rootfs 中模拟 UID 0；不需要向桌面提供真实 sudo、Docker socket 或宿主权限。若依赖未满足，先处理模拟安装报告的问题，不要强制忽略依赖。
5. 对比更新前后的 `usr/bin/xdg-open` 和 `/config/.local/bin/sandbox-claude-desktop`，检查钥匙串、DBus 服务与开发工具。软件包可能恢复原生 `.desktop` 文件；日常仍使用 `sandbox-claude-desktop` 的代理与钥匙串入口。
6. 在桌面会话中运行 `sandbox-claude-desktop`，确认界面、登录状态和版本。额外验收授权跳转与通知时，不自动授权连接器、不发送真实模型任务。失败则关闭新进程，恢复先前备份的 rootfs 和个人状态，再用原启动器打开。

## 版本记录

- `18.19841.1 → 19.39161.7`（amd64）：核对 `postinst` 和 `postrm` 后，在禁网容器的 PRoot 副本中完成原地安装，`dpkg --audit` 无输出。更新器只接受这个安装包摘要及两份脚本各自准确的前后摘要。隔离验证未登录或启动图形应用。

2026-12-04 将面板目标设为 **18.19841.1 / amd64**。已核对 Anthropic 软件源签名、安装包大小和 SHA-256。在源机的 **6.28899.2** 应用层上，维护脚本一致，`dpkg --audit` 无输出，模拟安装只升级 Claude Desktop。实际安装和登录仍待验证。

2026-11-21 在现有实例将 Claude Desktop 从 **5.11492.5** 升级到 **6.28899.2**。

| 项目 | 值 |
| --- | --- |
| 官方相对路径 | `pool/main/c/claude-desktop/claude-desktop_6.28899.2_amd64.deb` |
| 包大小 | `191801640` 字节 |
| SHA-256 | `b7cbcc47a8c37cfe409eb146885b0196ffcd9b1f29be1642eb78a894d89ef6b1` |

模拟安装只升级 Claude Desktop。新旧包的 `postinst` 和 `postrm` 一致。升级前备份了应用层、个人配置和钥匙串。安装后 `dpkg --audit` 通过，代理启动器与 `xdg-open` 脚本校验一致，GNOME keyring 和 Python、Node 入口仍可用。新版打开在工作区 2，原账号保持登录，历史会话可见。

2026-11-14 对已有源机执行增量包升级：

| 项目 | 值 |
| --- | --- |
| 旧版 | 5.1231.0 |
| 新版 | 5.11492.5 / amd64 |
| 官方相对路径 | `pool/main/c/claude-desktop/claude-desktop_5.11492.5_amd64.deb` |
| SHA-256 | `b96208b207e450b740f7dbe304f6077fed80e7f3d37ddd545991c4e8201564cf` |

安装前依赖模拟仅升级一个包，没有新装或移除其他包；新旧 `postinst` 相同。已备份完整应用环境、个人配置和钥匙串。安装成功，`dpkg --audit` 无输出，授权跳转 shim 与外层启动器校验保持一致，GNOME keyring、Python、Node 入口仍在。已从新版正常打开界面，并观察到原账号保持登录。未发送模型任务；本轮未重新完成 Notion 授权、真实任务通知或 Passkey 登录验收。

`apps.lock.json` 继续描述原始 PRoot 层；增量 `.deb` 是独立版本记录，不能把其 SHA-256 写成 rootfs 层摘要。克隆仓库仍会安装基线版本，需按上述步骤另行应用增量包。没有重建 Webtop、改动出站隔离或验证完整宿主机重启。
