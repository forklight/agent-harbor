/* Optional smoke test: npm-installed playwright + local Chrome, no live desktop. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

(async () => {
  const browser = await chromium.launch({channel: 'chrome', headless: true, chromiumSandbox: true});
  try {
    const page = await browser.newPage({viewport: {width: 1100, height: 820}});
    const failures = [], actions = [];
    page.on('pageerror', error => failures.push(error.message));
    let status = {desktop_ready: true, busy: false, keyring: true, target_version: '6.28899.2', job: null, log: '',
      apps: {claude: {installed: true, present: true, running: false, recovery: false, version: '5.1231.0'},
             chrome: {installed: true, present: true, running: false, recovery: false, version: '157.0.8103.78'}}};
    let offline = false, rejectAction = false, viewer = false;
    await page.route('http://harbor.test/**', async route => {
      const url = new URL(route.request().url());
      if (url.pathname === '/desktop-controls.js') {
        return route.fulfill({contentType: 'application/javascript', body: fs.readFileSync(path.join(__dirname, '../desktop/notifications/controls.js'), 'utf8')});
      }
      if (url.pathname.endsWith('/status')) {
        if (offline) return route.abort('failed');
        return route.fulfill({status: viewer ? 403 : 200, json: status});
      }
      if (url.pathname.endsWith('/action')) {
        assert.equal(route.request().headers()['x-harbor-action'], '1');
        actions.push(route.request().postDataJSON());
        if (rejectAction) return route.abort('failed');
        status.job = {state: 'succeeded', message: 'Simulated operation done.'};
        return route.fulfill({status: 202, json: {accepted: true}});
      }
      return route.fulfill({contentType: 'text/html', body: `<!doctype html><html lang="en"><meta charset="utf-8"><title>Harbor local interaction preview</title>
        <style>body{margin:0;background:#0d1420;color:#a8b8cf;font:14px system-ui}.sidebar{box-sizing:border-box;position:fixed;inset:0 auto 0 0;width:280px;max-width:100vw;padding:18px;background:#192334;overflow:auto;transform:translateX(-100%)}.sidebar.is-open{transform:none}.sidebar-section{border:1px solid #40516b;border-radius:8px}.sidebar-section-header{padding:10px;border:0;background:transparent}.native-toggle{position:fixed;right:16px;top:16px}</style>
        <body><p style="padding:32px 320px">Local interaction preview · simulated desktop state</p><button class="native-toggle" onclick="document.querySelector('.sidebar').classList.toggle('is-open')">Toggle sidebar</button>
        <div id="dashboard-root"><aside class="sidebar is-open"><header>Selkies</header><div class="sidebar-section">Native settings</div><footer class="sidebar-footer">Notifications</footer></aside></div><script src="/desktop-controls.js"></script></body></html>`});
    });
    const load = async () => {
      await page.goto('http://harbor.test/');
      await page.locator('#dashboard-root .sidebar #harbor-controls').waitFor();
      if (await page.locator('.harbor-toggle').getAttribute('aria-expanded') === 'false') await page.locator('.harbor-toggle').click();
      await page.getByText('Desktop connected. Choose an action to start.').waitFor();
    };
    const button = name => page.getByRole('button', {name, exact: true});
    await load();
    assert.equal(await page.locator('#harbor-controls').evaluate(el => getComputedStyle(el).position), 'static');
    await button('Toggle sidebar').click();
    const hiddenBounds = await page.locator('#harbor-controls').boundingBox();
    assert.ok(hiddenBounds.x + hiddenBounds.width <= 0, 'Native sidebar hides Harbor completely');
    assert.equal(await page.locator('body > #harbor-controls').count(), 0);
    await button('Toggle sidebar').click();
    await page.evaluate(() => document.querySelector('#dashboard-root .sidebar').remove());
    await page.waitForFunction(() => !document.querySelector('#harbor-controls'));
    assert.equal(await page.locator('body > #harbor-controls').count(), 0);
    await page.evaluate(() => { document.querySelector('#dashboard-root').innerHTML = '<aside class="sidebar is-open"><header>Selkies</header><div class="sidebar-section">Native settings</div><footer class="sidebar-footer">Notifications</footer></aside>'; });
    await page.locator('#dashboard-root .sidebar #harbor-controls').waitFor();
    if (process.env.HARBOR_PREVIEW_PATH) {
      await page.locator('#harbor-controls').screenshot({path: process.env.HARBOR_PREVIEW_PATH});
    }
    const toggle = page.locator('.harbor-toggle');
    await toggle.click();
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
    await page.reload();
    await page.locator('.harbor-toggle').waitFor();
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
    await toggle.click();
    await button('Open Chrome').click();
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'open-browser'});
    await button('Update Claude Desktop').click();
    assert.match(await page.locator('.harbor-confirm').innerText(), /6.28899.2.*quit.*backs up/s);
    await button('Cancel').click();
    assert.equal(actions.length, 1);
    await button('Update Claude Desktop').click();
    await button('Confirm').click();
    await page.locator('.harbor-confirm').waitFor({state: 'hidden'});
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'update-claude'});

    status.job = null;
    status.accounts_available = true;
    status.claude_paused = true;
    await load();
    assert.equal(await button('Open Claude').isDisabled(), true);
    await button('Manage accounts').click();
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'open-accounts'});
    status.claude_paused = false;
    status.accounts_available = false;

    status.job = null;
    status.apps.claude.running = true;
    status.apps.claude.version = status.target_version;
    status.claude_code_version = '2.1.311';
    await load();
    assert.equal(await button('Quit & update Claude Desktop').count(), 0);
    assert.equal(await button('Check for Claude Desktop updates').isEnabled(), true);
    await button('Check for Claude Desktop updates').click();
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'check-claude-update'});
    assert.equal(await button('Update Claude Code').isEnabled(), true);
    await button('Update Claude Code').click();
    assert.match(await page.locator('.harbor-confirm').innerText(), /claude update/);
    await button('Confirm').click();
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'update-claude-code'});
    status.job = null;
    status.apps.claude.version = '5.1231.0';
    await load();
    assert.equal(await button('Quit & update Claude Desktop').isEnabled(), true);
    await button('Quit & update Claude Desktop').click();
    assert.match(await page.locator('.harbor-confirm').innerText(), /Save your work/);
    await button('Cancel').click();
    status.claude_update = {state: 'partial', received: 524288, size: 1048576};
    await load();
    assert.equal(await button('Resume Claude Desktop update').isEnabled(), true);
    await page.getByText('Partial download saved · 0.5 / 1.0 MiB').waitFor();
    status.claude_update = {state: 'review', received: 1048576, size: 1048576};
    await load();
    await page.getByText(/administrator review required/).waitFor();
    assert.equal(await button('Quit & update Claude Desktop').count(), 0);
    delete status.claude_update;
    status.job = null;
    status.apps.claude.running = false;
    status.apps.claude.recovery = true;
    await load();
    assert.equal(await button('Open Claude').isDisabled(), true);
    assert.equal(await button('Update Claude Desktop').isDisabled(), true);

    status.apps.claude = {installed: false, present: false, running: false};
    status.apps.chrome = {installed: false, present: false, running: false};
    status.keyring = false;
    await load();
    await button('Install Claude').click();
    await button('Confirm').click();
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'install-claude'});
    status.job = null;
    status.apps.claude.present = true;
    await load();
    assert.equal(await button('Install Claude').isDisabled(), true);

    status.busy = true;
    await page.reload();
    if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
    await page.getByText('Operation running. You can collapse the panel or refresh the page.').waitFor();
    assert.equal(await button('Terminal').isDisabled(), true);
    status.busy = false;
    await load();
    rejectAction = true;
    const previous = actions.length;
    await button('Terminal').click();
    await page.getByText(/Submission not confirmed/).waitFor();
    assert.equal(actions.length, previous + 1);
    rejectAction = false;

    offline = true;
    await page.reload();
    if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
    await page.getByText(/Failed to fetch|Cannot connect right now/).waitFor();
    assert.equal(await button('Terminal').isDisabled(), true);
    offline = false; viewer = true;
    await page.reload();
    if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
    await page.getByText('This session needs desktop control permission.').waitFor();
    assert.equal(await button('Terminal').isDisabled(), true);
    viewer = false;
    status.native = true;
    await load();
    assert.equal(await button('Open Claude').isDisabled(), true);
    assert.equal(await button('Install Claude').count(), 0);
    status.panel = {active: [], failed: [], persistent: true, links: 'disabled'};
    await load();
    assert.equal(await button('Start link forwarding').count(), 0);
    await button('Open Claude').click();
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'open-claude'});
    status.job = null;
    status.panel.failed = ['claude', 'chrome'];
    status.panel.failures = {claude: 'keyring_start', chrome: 'untrusted-detail'};
    await load();
    await page.getByText(/Check the keyring password/).waitFor();
    await page.getByText(/did not finish; refresh the launcher window/).waitFor();
    assert.equal(await page.getByText(/untrusted-detail/).count(), 0);
    status.panel.failed = [];
    delete status.panel.failures;
    status.panel.active = ['claude', 'chrome'];
    status.panel.links = 'idle';
    status.apps.chrome.first_run = true;
    await load();
    assert.equal(await button('Open Chrome').isDisabled(), true);
    assert.equal(await button('Start link forwarding').isDisabled(), true);
    await page.getByText(/unlock the keyring in the Mac password window or launcher terminal/).waitFor();
    status.apps.chrome.first_run = false;
    status.apps.chrome.running = status.apps.claude.running = true;
    await load();
    await button('Start link forwarding').click();
    await page.getByText('Simulated operation done.').waitFor();
    assert.deepEqual(actions.at(-1), {action: 'connect-links'});
    status.job = null;
    status.panel.links = 'connecting';
    await load();
    await page.getByText(/Verifying the apps and both ends/).waitFor();
    assert.equal(await button('Start link forwarding').isVisible(), false);
    assert.equal(await button('Stop link forwarding').isEnabled(), true);
    status.panel.links = 'active';
    await load();
    await page.getByText(/Link channel connected/).waitFor();
    assert.equal(await button('Stop link forwarding').isEnabled(), true);
    status.native = false;
    status.panel = null;
    await page.setViewportSize({width: 375, height: 667});
    await load();
    const bounds = await page.locator('#harbor-controls').boundingBox();
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 375 && bounds.y >= 0);
    await toggle.focus();
    await page.keyboard.press('Escape');
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
    assert.deepEqual(failures, []);
    console.log('Chrome sidebar smoke passed: native close hides Harbor, no desktop overlay, React remount, collapse persistence, dispatch, confirmation, install states, recovery, busy, lost response, offline, viewer, narrow layout and Escape.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
