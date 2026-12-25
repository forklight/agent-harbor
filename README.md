# Agent Harbor

**An isolated, persistent desktop for AI agents, on your own machine, in your browser.** Agent Harbor runs a full Linux desktop on your Mac or Windows computer and opens it in a browser tab. Agents get their own Chrome, files and accounts, away from yours. No Docker, Linux or server experience required.

- **Local first**: double-click launchers for Mac and Windows; a dedicated server is an advanced option.
- **Your choice of egress**: by default the desktop uses your own internet connection, while your LAN, the host and other private networks stay unreachable from it. Optionally, send all of its traffic through your own Shadowsocks-2022 server instead. Then it fails closed: if the proxy goes down, traffic is blocked, never sent directly.
- **Full graphical environment**: a Linux desktop in the browser with its own Chrome, so you can finish email verification and agent sign-in yourself.
- **Persistent**: closing the tab does not stop tasks; accounts, files and settings are kept.
- **Agent native**: an agent with no project context can install, diagnose and recover a workspace from the public docs.

No accounts, subscriptions or proxy service are provided.

**What it is not:** a sandbox for running untrusted or malicious code. Agent Harbor is a separate working desktop. It keeps an agent's accounts and sign-ins away from yours, keeps the desktop alive between visits, and lets you step in for logins, email codes and 2FA. Chrome runs with `--no-sandbox`; see [Security](docs/SECURITY.en.md).

[Website](https://harbor.stillmatrix.dev/) · [中文](README.zh-CN.md) · [Product definition](docs/PRODUCT.en.md) · [Acceptance guide](docs/ACCEPTANCE.md) · [Installation](docs/INSTALL.md) · [Agent-assisted install](AGENT-USE.en.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Security](docs/SECURITY.en.md)

The product definition, architecture rules, roadmap, security notes, agent instructions, resource baseline and the Mac and Windows guides are in English. Other documents, such as the Ubuntu install guide and troubleshooting, are in Chinese for now.

## Getting started

Start from a [trusted source bundle](docs/RELEASE.md) or this repository and pick your device. **Trying it locally needs no remote server or inbound tunnel.**

| Device | Where to start | Current scope |
| --- | --- | --- |
| [Apple Silicon Mac](docs/NATIVE-ARM64.en.md#mac-launcher) | Double-click `mac/Harbor.command` and follow the prompts to prepare dependencies and the offline bundle, then choose direct or proxy egress | Local experiment; the desktop runs in a dedicated Linux guest. [Real sign-in not yet validated](validation/APPLE-SILICON.md) |
| [Windows x64](docs/WINDOWS.en.md) | Double-click `Harbor.cmd`; needs 64-bit Python 3.10+ with Tk and WSL 2 enabled | The launcher can [prepare a dedicated WSL environment](docs/WINDOWS.en.md#preparing-the-dedicated-environment), then create offline or [connected workspaces](docs/WINDOWS.en.md#connected-workspace-experiment). Not validated on hardware; use test accounts |
| [Ubuntu 24.04 x86_64](docs/INSTALL.md) | Run `./harbor doctor` on a dedicated host | Fresh CPU install template, for users who want it always on or reachable from several devices |

For a first local try you can [let an agent help](AGENT-USE.en.md). It starts with a read-only preflight (`python3 -IBS tools/probe_host.py --local` on Apple Silicon, `py -3 -IBS tools/probe_host.py --local` on Windows), recommends an offline bundle folder, estimates the download, and continues only after you confirm.

### Advanced: deploy on a dedicated Ubuntu host

1. Prepare Docker Engine with Compose and Python 3. For proxy egress, also prepare your own Shadowsocks-2022 IPv4 TCP endpoint; direct egress needs nothing else. SSH-only access does not need Tailscale. On this route the Mac is a client, not the installation target.
2. On the host, as its administrator:

   ```sh
   git clone https://github.com/forklight/agent-harbor.git
   cd agent-harbor
   ./harbor doctor --static
   sudo -v
   ./harbor doctor
   ./harbor install
   ```

   The prompts ask for the egress mode (`direct` by default, or `shadowsocks`), then the DNS resolver address and port, display timezone, optional expected public IPv4, and the non-root desktop UID/GID. With `shadowsocks` they also ask for the proxy IPv4, port and hidden Base64 key. Never paste a secret into chat. If registries are unreachable, use the [offline image install](docs/INSTALL.md#离线镜像安装). This only creates new CPU deployments; it does not take over an existing desktop.
3. Configure private access, [install and open Chrome](docs/INSTALL.md#应用管理) inside the workspace, and complete email verification and app sign-in yourself. Upload test files following the [file guide](docs/FILES-NOTIFICATIONS.md) and confirm they are still there after reconnecting.

Egress mode, proxy server, DNS resolver and timezone are deployment parameters. Tokyo was the first running instance and is an optional preset, not a dependency. Two egress modes exist: `direct` and Shadowsocks-2022 / IPv4 TCP. Other proxy types (WireGuard, SOCKS5, Tailscale exit nodes) are not implemented.

**Status: experimental reproduction baseline.** A running instance and isolated startup checks exist; the full flow has not been replayed on a second clean machine. Chrome / Electron `--no-sandbox` is a known gap: do not treat this as a complete browser process sandbox or a multi-tenant system.

[Full reproduction guide](docs/REPRODUCE.md) · [Validation records](validation/DELIVERY-VALIDATION.md) · [Architecture rules](docs/ARCHITECTURE.en.md) · [Roadmap](docs/ROADMAP.en.md) · [Contributing](CONTRIBUTING.md)

[App management](docs/INSTALL.md#应用管理) · [Offline backup and restore](docs/BACKUP.md) · [Host job API](docs/CONTROL.md) · [Alpha delivery process](docs/RELEASE.md)

## Desktop controls

Start in **0: Harbor** on the bottom workspace bar. The [Control Center](docs/DESKTOP-CONTROLS.md) opens even without accounts. On amd64 Webtop, Applications manages shared developer tools and separate Chrome profiles. Use Credentials for provider settings and System for the terminal and latest job log. All apps and profiles share one exit, DNS policy and firewall. Networks can save a preferred exit; only an administrator can apply it after stopping the managed environment. The sidebar remains available as a fallback.

Open the Selkies sidebar and expand **Harbor** to open Claude, the browser and a terminal, switch workspaces, and see install status and logs. Apps that are not installed show an install button. Before updating Claude, quit it normally; the panel verifies the package, takes a backup, and updates to the version pinned in this repository.

Harbor is collapsed by default and the browser remembers its state. Closing the Selkies sidebar hides Harbor too; no floating button is left on the desktop.

The screenshots below are frames from the real demo recording, made with a test account and a public example page. See [desktop controls](docs/DESKTOP-CONTROLS.md).

**Harbor actions**: at the top of the native Selkies settings list, with app launchers, workspaces and the activity log in one place.

![Harbor actions expanded in the Selkies sidebar, with Open Claude, Open Chrome, Terminal and workspace buttons beside the workspace Chrome](docs/images/harbor-sidebar-expanded.png)

**Sidebar closed**: Harbor hides with the sidebar; only the native Selkies handle remains.

![Workspace Chrome with the Selkies sidebar closed and no extra Harbor button](docs/images/harbor-sidebar-hidden.png)

## What works today

| Area | Implementation |
| --- | --- |
| Desktop | Webtop / Selkies / i3; user data persisted in the project directory |
| Egress | Three containers share a firewall namespace. `direct`: new TCP connections to public IPv4 only; private, LAN, Tailscale and host addresses are rejected. `shadowsocks`: only the configured proxy (IPv4/TCP) is allowed. Both modes deny UDP, IPv6 and direct DNS |
| DNS | Configured TCP DNS resolver, the only DNS server allowed. With `shadowsocks` it is reached through the encrypted proxy, with no local fallback |
| Access | Ubuntu publishes on loopback only; persistent HTTPS via Tailscale Serve; persistent SSH tunnel via Mac launchd |
| Reproducibility | Pinned image digests and PRoot app layers, clean HOME seed, install and read-only acceptance tools |
| Input | Dynamic resolution, Mac Pinyin with candidate window, long-text paste, Command for editing separate from Control for the desktop |
| Apps | Chrome, optional Claude Desktop (Linux beta) and standalone Claude Code CLI |
| Controls | Collapsible Harbor panel in the Selkies sidebar: open apps, install browser / Claude, update Claude, switch workspaces, see progress |
| Dev tools / GPU | Optional persistent Python / uv / Node / PDF tools; native NVIDIA CDI passthrough with CUDA compute check |
| Session restore | After desktop start, reopen installed apps (Chrome on workspace 1, Claude on workspace 2), skipping ones already running |
| Files | Built-in web file manager; defaults to `/config/projects`, upload/download inside subfolders |
| Notifications | Linux desktop notifications forwarded as browser notifications while the page is open; opt-in per site |

Tailscale is the management path into the desktop; internet egress uses the configured egress mode. The two paths are configured separately. There is no graphical installer yet, no automatic timezone switching by egress location, no generic proxy subscription management, and no full VM isolation.

More: [files and notifications](docs/FILES-NOTIFICATIONS.md), [dev tools and GPU](docs/DEVTOOLS-GPU.md), [desktop controls](docs/DESKTOP-CONTROLS.md), [scroll mapping](docs/SCROLLING.md), [1Password passkeys in the remote Chrome](docs/PASSKEYS.md).

## Claude Desktop

Anthropic publishes an official Linux beta for Debian and Ubuntu. Agent Harbor runs it in a Debian PRoot inside Webtop. See the [official Linux notes](https://code.claude.com/docs/en/desktop-linux) and [desktop startup and recovery](docs/DESKTOP-RECOVERY.md).

New deployments can install the pinned app layer and GNOME Keyring from **Harbor → Install Claude**, or run these two steps **from the repository directory on the Ubuntu host**. Persisting sign-in, SSH passwords and Environment credentials needs a working, unlocked keyring.

```sh
sudo docker exec -u abc sandbox-webtop \
  python3 /config/.local/lib/sandbox/install-proot-app.py claude
sudo docker exec -u abc -i sandbox-webtop /bin/bash -s < tools/install-secret-service.sh
```

Then run `sandbox-claude-desktop` from the Webtop desktop (app menu: `Control+Return`, `d`, `4`). On first keyring use, set a non-empty password in the remote desktop prompt, sign in, then quit and reopen to verify. If Claude is already installed and only shows **No system keyring is available**, start from the second command. See [keyring setup and troubleshooting](docs/SECRET-SERVICE.md#安装与启动).

| Version | Meaning |
| --- | --- |
| **5.1231.0** | PRoot app layer pinned in [`apps.lock.json`](apps.lock.json), the reproduction baseline for new deployments |
| **6.28899.2** | Official `amd64` package verified after an in-place upgrade on 2026-11-21 |

When an existing instance prompts for an upgrade, back up the app layer, personal config and keyring first, then install the SHA-256-verified official `.deb` inside the existing PRoot. `proot-apps update claude` rebuilds the app layer, and the installer's `--replace` reinstalls the pinned baseline. See [upgrade steps and version history](docs/CLAUDE-UPDATES.md).

Validated on the source machine: the new version starts, the existing account stays signed in and history is visible. Keyring unlock after a full host reboot is still pending. Cowork on Linux additionally needs QEMU and KVM and has not been validated here. Computer Use and dictation follow the [official Linux beta scope](https://code.claude.com/docs/en/desktop-linux#whats-not-in-the-linux-beta-yet).

## Manual configuration (advanced, instead of the installer)

Target: Ubuntu 24.04 / x86_64, with a Mac as a validated client. Needs Docker Compose and Python 3; your own compatible proxy server only for `shadowsocks` egress; Tailscale if you use Serve.

```bash
git clone https://github.com/forklight/agent-harbor.git
cd agent-harbor
python3 tools/verify.py --static
cp .env.example .env
chmod 600 .env
# Edit .env: egress mode (and proxy address/key for shadowsocks), DNS, timezone, UID/GID.
python3 tools/prepare.py
sudo docker compose config --quiet
```

This only prepares configuration. For startup, Tailscale Serve, the Mac tunnel and app installation see the [reproduction guide](docs/REPRODUCE.md). Do not start the historical Compose files under `reference/`.

Defaults are `SANDBOX_TZ=Etc/UTC` and `DNS_UPSTREAM_IP=1.1.1.1`. With `shadowsocks`, DNS queries travel through the proxy; confirm the resolver's location for your deployment. For AWS Tokyo, merge the [optional preset](examples/aws-tokyo.env.example) by hand; do not use AWS link-local DNS on an ordinary VPS.

## Repository layout

- `compose.yaml`, `firewall/`, `config/`: parameterized network and desktop services.
- `tools/`: configuration, pinned app-layer installs, Mac services, integrity and runtime checks.
- `desktop/`, `seed/`, `policies/`: version-bound desktop patches, clean home directory and browser policies.
- `server/`, `examples/`: server protocol reference and optional presets.
- `validation/`, `CURRENT-ENVIRONMENT.md`: what was actually validated and the original instance's versions.
- `docs/`: reproduction steps, related projects and roadmap.
- `site/`: the static project website (English at `/`, Chinese at `/zh/`), deployed to Cloudflare Workers at https://harbor.stillmatrix.dev/ by `.github/workflows/pages.yml` on every change to `main` (config in `wrangler.jsonc`). GitHub Pages only redirects old github.io links.

The repository contains no real proxy keys, browser cookies, Claude sign-in state, SSH private keys or Tailscale node identity. Never upload a runtime `.env`, `config/sing-box.json` or `webtop-data/`.

## Related projects and licensing

[Claude-Cage](https://github.com/Lee-xeo/Claude-Cage) is a reference for the future workbench and deployment experience; this repository independently packages an existing Webtop setup and includes none of its code. See [related projects](docs/RELATED-PROJECTS.md).

Original tools and docs are [MIT](LICENSE). Third-party sources and patches keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
