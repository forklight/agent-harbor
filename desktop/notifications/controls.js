/* Agent Harbor, MIT: fixed desktop actions inside the native Selkies sidebar. */
(() => {
  if (document.getElementById('harbor-controls')) return;
  const base = new URL('api/desktop-controls/', document.baseURI);
  const key = 'agent-harbor.controls-sidebar-collapsed';
  const root = document.createElement('section');
  root.id = 'harbor-controls';
  root.className = 'sidebar-section allow-native-input';
  root.hidden = true;
  root.setAttribute('aria-label', 'Harbor desktop actions');
  root.innerHTML = `
    <style>
      #harbor-controls{position:static;width:100%;max-width:100%;min-width:0;font:13px/1.5 system-ui,sans-serif;color:inherit;margin-bottom:10px;overflow:hidden}
      #harbor-controls *{box-sizing:border-box}#harbor-controls [hidden]{display:none!important}
      #harbor-controls button{font:inherit;cursor:pointer;color:inherit}
      #harbor-controls button:focus-visible,#harbor-controls summary:focus-visible{outline:2px solid #75d6be;outline-offset:-3px}
      #harbor-controls button:disabled{opacity:.45;cursor:default}
      #harbor-controls .harbor-toggle{display:flex;align-items:center;gap:8px;width:100%;text-align:left}
      #harbor-controls .harbor-mark{color:#7de0c4;font-weight:800}#harbor-controls .harbor-chevron{margin-left:auto}
      #harbor-controls .harbor-body{padding:10px;min-width:0}
      #harbor-controls .harbor-app h3{font-size:14px}
      #harbor-controls .harbor-product{padding-top:8px}
      #harbor-controls .harbor-product + .harbor-product{border-top:1px solid color-mix(in srgb,currentColor 17%,transparent);margin-top:10px}
      #harbor-controls .harbor-product h4{margin:0 0 2px;font-size:12px}
      #harbor-controls .harbor-available{color:#8ae5cd;margin:0 0 8px;font-size:12px}
      #harbor-controls .harbor-app{border:1px solid color-mix(in srgb,currentColor 20%,transparent);border-radius:8px;padding:9px;margin-bottom:10px}
      #harbor-controls h3{font-size:13px;margin:0 0 3px}#harbor-controls .harbor-status{font-size:12px;opacity:.8;margin-bottom:10px;overflow-wrap:anywhere}
      #harbor-controls .harbor-row{display:flex;gap:8px;flex-wrap:wrap}
      #harbor-controls .harbor-action{border:1px solid color-mix(in srgb,currentColor 25%,transparent);border-radius:6px;background:color-mix(in srgb,currentColor 8%,transparent);padding:6px 8px}
      #harbor-controls .harbor-primary{background:#8ae5cd;color:#102d2a;border-color:#8ae5cd;font-weight:650}
      #harbor-controls .harbor-note{font-size:12px;opacity:.8;margin:10px 0 0;overflow-wrap:anywhere}
      #harbor-controls .harbor-message{font-size:12px;margin:12px 0 0;white-space:pre-wrap}
      #harbor-controls details{font-size:12px;margin-top:12px}#harbor-controls summary{cursor:pointer}
      #harbor-controls pre{max-height:160px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font:11px/1.5 monospace}
      #harbor-controls .harbor-confirm{padding:12px;border:1px solid #b6a072;border-radius:10px;margin-top:12px}
      #harbor-controls .harbor-confirm p{margin:0 0 10px;font-size:12px}
    </style>
    <button type="button" class="harbor-toggle sidebar-section-header" aria-expanded="false" aria-controls="harbor-body"><span class="harbor-mark" aria-hidden="true">◈</span><strong>Harbor actions</strong><span class="harbor-chevron" aria-hidden="true">+</span></button>
    <div class="harbor-body" id="harbor-body">
      <div class="harbor-app" data-accounts hidden><h3>Accounts</h3>
        <div class="harbor-status">GPT credentials and official Claude sign-in</div>
        <button type="button" class="harbor-action" data-action="open-accounts" disabled>Manage accounts</button>
      </div>
      <div class="harbor-app"><h3>Claude</h3>
      <div class="harbor-product"><h4>Desktop</h4><div class="harbor-status" data-status="claude">Connecting to desktop…</div>
      <div class="harbor-available" data-desktop-update hidden></div><div class="harbor-row">
        <button type="button" class="harbor-action harbor-primary" data-action="open-claude" disabled>Open Claude</button>
        <button type="button" class="harbor-action" data-action="install-claude" hidden>Install Claude</button>
        <button type="button" class="harbor-action" data-action="check-claude-update" disabled>Check for Claude Desktop updates</button>
        <button type="button" class="harbor-action" data-action="update-claude" disabled>Update Claude Desktop</button>
        <button type="button" class="harbor-action" data-action="pause-claude-download" hidden>Pause download</button>
        <button type="button" class="harbor-action" data-action="setup-keyring" hidden>Set up keyring</button>
      </div></div>
      <div class="harbor-product" data-claude-code hidden><h4>Code CLI</h4><div class="harbor-status" data-status="claude-code"></div><div class="harbor-row">
        <button type="button" class="harbor-action" data-action="update-claude-code" disabled>Update Claude Code</button>
      </div></div>
      </div>
      <div class="harbor-app"><h3>Chrome</h3><div class="harbor-status" data-status="chrome">Checking install…</div><div class="harbor-row">
        <button type="button" class="harbor-action harbor-primary" data-action="open-browser" disabled>Open Chrome</button>
        <button type="button" class="harbor-action" data-action="install-chrome" hidden>Install Chrome</button>
      </div></div>
      <div class="harbor-row"><button type="button" class="harbor-action" data-action="open-terminal" disabled>Terminal</button><button type="button" class="harbor-action" data-action="workspace-browser" disabled>Workspace 1</button><button type="button" class="harbor-action" data-action="workspace-claude" disabled>Workspace 2</button></div>
      <p class="harbor-note" data-target></p>
      <div data-links hidden><p class="harbor-note" data-link-status></p><div class="harbor-row">
        <button type="button" class="harbor-action" data-action="connect-links" disabled>Start link forwarding</button>
        <button type="button" class="harbor-action" data-action="disconnect-links" disabled>Stop link forwarding</button>
      </div></div>
      <div class="harbor-confirm" hidden><p></p><div class="harbor-row"><button type="button" class="harbor-action harbor-primary" data-confirm>Confirm</button><button type="button" class="harbor-action" data-cancel>Cancel</button></div></div>
      <p class="harbor-message" role="status" aria-live="polite">Connecting…</p>
      <details><summary>Activity log</summary><pre data-log></pre></details>
      <details><summary>First time here</summary><p>Install Chrome first, then optionally Claude. Installs can take a few minutes; refresh the page to keep watching progress.</p><p>When Claude first signs in, set a non-empty keyring password on the remote desktop. Projects live in /config/projects and can be uploaded with the Selkies file manager.</p><p>Opening an app switches to its existing window. Save your work before updating Claude Desktop.</p><p>Keyboard fallback: press Control+Return, release, then d opens the menu; 1 / 2 switch workspaces.</p></details>
    </div>`;
  const $ = selector => root.querySelector(selector);
  const toggle = $('.harbor-toggle'), body = $('#harbor-body');
  const message = $('.harbor-message'), confirmation = $('.harbor-confirm');
  const buttons = [...root.querySelectorAll('[data-action]')];
  let collapsed = true, pending = null, state = null, sending = false, timer = null;
  try { collapsed = localStorage.getItem(key) !== 'false'; } catch { /* Optional preference. */ }
  function collapse(value) {
    collapsed = value;
    root.dataset.collapsed = String(value);
    body.hidden = value;
    toggle.setAttribute('aria-expanded', String(!value));
    $('.harbor-chevron').textContent = value ? '+' : '−';
    try { localStorage.setItem(key, String(value)); } catch { /* Optional preference. */ }
  }
  const failureHints = new Map([
    ['preflight', 'Launch preparation failed. Refresh the launcher window and verify local isolation'],
    ['package', 'Package verification or unpacking failed. Check the offline bundle and disk space'],
    ['keyring_input', 'Keyring input or data check failed. Keep the existing data'],
    ['keyring_start', 'Check the keyring password and app launch. Do not reset data'],
    ['container', 'Check the app container and executable'],
    ['process', 'The app session ended unexpectedly; cause not confirmed'],
    ['cancelled', 'Cancelled, or input could not be made safely. Launch again'],
    ['launcher', 'The launcher could not create the process. Check guest resources']
  ]);

  function render() {
    const busy = sending || !state || state.busy;
    for (const button of buttons) button.disabled = busy || !state?.desktop_ready;
    if (!state) return;
    $('[data-accounts]').hidden = !state.accounts_available;
    for (const name of ['chrome', 'claude']) {
      const app = state.apps[name];
      $(`[data-status="${name}"]`).textContent = app.installed
        ? `${app.running ? 'Open' : 'Installed'}${app.version ? ' · ' + app.version : ''}`
        : app.present ? 'Install incomplete. Check the log or contact the administrator' : 'Not installed · click below to start';
      const open = $(`[data-action="${name === 'chrome' ? 'open-browser' : 'open-claude'}"]`);
      const install = $(`[data-action="install-${name}"]`);
      if (state.native) {
        const active = state.panel?.active.includes(name);
        const failed = state.panel?.failed.includes(name);
        const unlock = name === 'claude' && state.panel?.persistent;
        install.hidden = true;
        open.hidden = false;
        open.disabled = busy || !state.desktop_ready || app.first_run || (!app.running && (!state.panel || active));
        $(`[data-status="${name}"]`).textContent = app.first_run ? 'Review the Chrome first-run terms on the desktop'
          : app.running ? 'Open · click to switch to its window'
          : active ? (unlock ? 'Starting · unlock the keyring in the Mac password window or launcher terminal' : 'Starting…')
          : failed ? `Last launch · ${failureHints.get(state.panel.failures?.[name]) || 'did not finish; refresh the launcher window to check status'}`
          : !state.panel ? 'Connect the native launcher in the guest first'
          : state.panel.persistent ? 'Data kept' : 'Temporary session · data discarded on exit';
        continue;
      }
      open.hidden = !app.installed; install.hidden = app.installed;
      open.disabled = busy || !state.desktop_ready || app.recovery;
      if (app.recovery) $(`[data-status="${name}"]`).textContent = 'Update incomplete. Check the log and backup, then recover';
      install.disabled = busy || !state.desktop_ready || app.present;
    }
    const claude = state.apps.claude;
    if (state.claude_paused && !claude.running && claude.installed) {
      $('[data-action="open-claude"]').disabled = true;
      $('[data-status="claude"]').textContent = 'Launch paused · resume in Accounts';
    }
    const links = state.panel?.links;
    $('[data-links]').hidden = !state.native || !links || links === 'disabled';
    $('[data-link-status]').textContent = links === 'active' ? 'Link channel connected · does not mean authorization succeeded'
      : links === 'connecting' ? 'Verifying the apps and both ends of the connection…'
      : links === 'failed' ? 'Channel not ready. Check both app windows; do not submit the link again' : 'Experimental link forwarding · synthetic data only';
    const connect = $('[data-action="connect-links"]');
    const disconnect = $('[data-action="disconnect-links"]');
    const started = links === 'active' || links === 'connecting';
    connect.hidden = started;
    disconnect.hidden = !started;
    connect.disabled = busy || !state.desktop_ready || !claude.running || !state.apps.chrome.running
      || state.apps.chrome.first_run || state.panel?.active.length !== 2;
    disconnect.disabled = busy || !started;
    $('.harbor-body details:last-child').hidden = !!state.native;
    const codeVersion = state.claude_code_version;
    $('[data-claude-code]').hidden = !codeVersion;
    $('[data-status="claude-code"]').textContent = codeVersion ? `Installed · ${codeVersion}` : '';
    $('[data-action="update-claude-code"]').disabled = busy || !state.desktop_ready || !codeVersion;
    const update = $('[data-action="update-claude"]');
    const check = $('[data-action="check-claude-update"]');
    check.hidden = state.native || !claude.installed;
    check.disabled = busy || !state.desktop_ready || claude.recovery;
    update.hidden = state.native || !claude.installed;
    const available = !!state.target_version && claude.version !== state.target_version;
    const transfer = state.claude_update;
    const review = transfer?.state === 'review';
    const installing = state.busy && state.job?.action === 'update-claude';
    const pause = $('[data-action="pause-claude-download"]');
    pause.hidden = check.hidden || !state.claude_download_pausable;
    pause.disabled = sending || !state.claude_download_pausable;
    update.hidden = check.hidden || !available || review;
    update.disabled = check.disabled || !available || review;
    update.textContent = transfer?.state === 'partial' ? 'Resume Claude Desktop update'
      : claude.running ? 'Quit & update Claude Desktop' : 'Update Claude Desktop';
    update.classList.toggle('harbor-primary', available);
    const desktopUpdate = $('[data-desktop-update]');
    desktopUpdate.hidden = check.hidden || !available;
    const progress = transfer ? `${(transfer.received / 1048576).toFixed(1)} / ${(transfer.size / 1048576).toFixed(1)} MiB` : '';
    desktopUpdate.textContent = review ? `Downloaded · ${state.target_version} · administrator review required`
      : transfer?.state === 'downloaded' ? `Downloaded · ${state.target_version}`
      : installing ? `Downloading · ${progress}`
      : transfer?.state === 'partial' ? `Partial download saved · ${progress}`
      : available ? `Desktop update available · ${state.target_version}` : '';
    const keyring = $('[data-action="setup-keyring"]');
    keyring.hidden = state.native || !claude.installed || state.keyring;
    keyring.disabled = busy || claude.running || claude.recovery || !state.desktop_ready;
    $('[data-target]').textContent = state.native ? 'Native apps are managed by the guest launcher. Do not type the keyring password into a web page.'
      : '';
    $('[data-log]').textContent = state.log || 'No activity yet.';
    const submitted = state.native && state.job?.state === 'succeeded'
      && ['open-browser', 'open-claude', 'connect-links', 'disconnect-links'].includes(state.job.action);
    if (!pending) message.textContent = state.busy ? 'Operation running. You can collapse the panel or refresh the page.'
      : submitted ? '' : state.job?.message || (state.desktop_ready ? 'Desktop connected. Choose an action to start.' : 'Desktop not ready yet; retrying automatically.');
    $('[data-confirm]').disabled = busy || !state.desktop_ready;
  }
  async function refresh() {
    clearTimeout(timer);
    try {
      const response = await fetch(new URL('status', base), {credentials: 'same-origin', cache: 'no-store'});
      if (!response.ok) throw new Error([401, 403].includes(response.status) ? 'This session needs desktop control permission.' : 'The action service is not ready yet.');
      state = await response.json(); render();
    } catch (error) {
      state = null; render();
      message.textContent = error.message || 'Cannot connect right now; retrying.';
    }
    const starting = state?.panel?.active.some(name => !state.apps[name].running && !state.apps[name].first_run);
    timer = setTimeout(refresh, state?.busy || starting ? 2000 : 10000);
  }
  async function send(action) {
    sending = true; pending = null; confirmation.hidden = true; render();
    message.textContent = 'Submitting…';
    try {
      const response = await fetch(new URL('action', base), {method: 'POST', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json', 'X-Harbor-Action': '1'}, body: JSON.stringify({action})});
      if (!response.ok) throw new Error(await response.text());
    } catch (error) {
      // A lost response may already have started the operation. Never auto-retry POST.
      message.textContent = 'Submission not confirmed. Refresh status or check the log before trying again: ' + error.message;
      sending = false;
      // Leave the message visible until the next status refresh.
      timer = setTimeout(refresh, 3000);
      return;
    }
    sending = false; await refresh();
  }
  for (const button of buttons) button.addEventListener('click', () => {
    const action = button.dataset.action;
    if (action.startsWith('install-') || action.startsWith('update-') || action === 'setup-keyring') {
      pending = action; confirmation.hidden = false;
      confirmation.querySelector('p').textContent = action === 'update-claude'
        ? `Update to ${state.target_version}: verifies the official installer, asks Claude Desktop to quit if it is open, backs up app and sign-in data, then installs. Save your work before confirming.`
        : action === 'update-claude-code' ? 'Runs the official claude update through the existing proxy, checking and installing updates from the Claude Code release channel.'
        : action === 'setup-keyring' ? 'Installs pinned keyring components inside the existing Claude app layer. Quit Claude first; the host is not changed.'
        : `Downloads the ${action === 'install-chrome' ? 'Chrome' : 'Claude and keyring components'} pinned in the repository and installs through the current proxy. Existing app folders are not overwritten.`;
      message.textContent = 'Starts after you confirm. Follow progress in the activity log.';
      $('[data-confirm]').focus();
    } else send(action);
  });
  $('[data-confirm]').addEventListener('click', () => { if (pending) send(pending); });
  $('[data-cancel]').addEventListener('click', () => { pending = null; confirmation.hidden = true; render(); });
  toggle.addEventListener('click', () => collapse(!collapsed));
  root.addEventListener('keydown', event => { if (event.key === 'Escape') { collapse(true); toggle.focus(); } });
  // Keep browser controls out of the remote X11 input stream.
  for (const type of ['pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click', 'dblclick', 'wheel', 'keydown', 'keyup', 'keypress', 'touchstart', 'touchend']) {
    root.addEventListener(type, event => event.stopPropagation());
  }
  function mount() {
    function dock() {
      const host = document.querySelector('#dashboard-root .sidebar');
      if (host) {
        const anchor = host.querySelector(':scope > .sidebar-section:not(#harbor-controls)')
          || host.querySelector(':scope > .sidebar-footer');
        if (root.parentElement !== host || root.nextElementSibling !== anchor) host.insertBefore(root, anchor);
      }
      // Never fall back to a floating desktop overlay while React changes layouts.
      root.hidden = !host;
    }
    collapse(collapsed);
    new MutationObserver(dock).observe(document.body, {childList: true, subtree: true});
    dock();
    refresh();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, {once: true});
  else mount();
  window.addEventListener('pagehide', () => clearTimeout(timer));
  window.addEventListener('pageshow', () => refresh());
})();
