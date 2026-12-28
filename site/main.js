const zh = document.documentElement.lang.startsWith('zh');
const text = zh
  ? {
    copied: '已复制', copyDone: '成功', manual: '请手动复制', selected: '已选中文本，请使用系统复制命令。',
    fail: '模拟代理中断', restore: '恢复代理', up: '代理正常，应用经代理出网。', down: '代理中断：应用流量被阻断，没有直连回退。',
  }
  : {
    copied: 'Copied', copyDone: ' succeeded', manual: 'Copy manually', selected: 'Text selected. Use your system copy command.',
    fail: 'Simulate proxy failure', restore: 'Restore proxy', up: 'Proxy up: apps reach the internet through it.', down: 'Proxy down: app traffic is blocked, with no direct fallback.',
  };

const theme = document.querySelector('.theme-toggle');
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
let manualTheme;

try {
  manualTheme = localStorage.getItem('harbor-site-theme');
} catch {
  manualTheme = null;
}

function applyTheme() {
  const mode = manualTheme || (systemTheme.matches ? 'dark' : 'light');
  document.documentElement.dataset.toneMode = mode;
  theme.setAttribute('aria-pressed', String(mode === 'dark'));
}

theme.addEventListener('click', () => {
  manualTheme = document.documentElement.dataset.toneMode === 'dark' ? 'light' : 'dark';
  applyTheme();
  try {
    localStorage.setItem('harbor-site-theme', manualTheme);
  } catch {
    return;
  }
});
systemTheme.addEventListener('change', applyTheme);
applyTheme();
theme.hidden = false;

function setupTabs(list, initial) {
  const tabs = [...list.querySelectorAll('[role="tab"]')];

  function select(selected) {
    for (const tab of tabs) {
      const active = tab === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      document.getElementById(tab.getAttribute('aria-controls')).hidden = !active;
    }
  }

  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener('click', () => select(tab));
    tab.addEventListener('keydown', (event) => {
      const next = {
        ArrowLeft: (index + tabs.length - 1) % tabs.length,
        ArrowRight: (index + 1) % tabs.length,
        Home: 0,
        End: tabs.length - 1,
      }[event.key];
      if (event.isComposing || next === undefined) return;
      event.preventDefault();
      select(tabs[next]);
      tabs[next].focus();
    });
  }

  select(tabs.find((tab) => tab.dataset.os === initial) || tabs[0]);
  list.hidden = false;
  list.parentElement.classList.add('is-tabbed');
}

function visitorOS() {
  const hint = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || '';
  const agent = navigator.userAgent;
  if (/win/i.test(hint) || /Windows/.test(agent)) return 'windows';
  if (/mac/i.test(hint) || /Macintosh/.test(agent)) return 'mac';
  if (/linux/i.test(hint) && !/Android/.test(agent)) return 'ubuntu';
  return 'mac';
}

document.querySelectorAll('.quickstart-tabs').forEach((list) => setupTabs(list, visitorOS()));
document.querySelectorAll('.preview-tabs').forEach((list) => setupTabs(list));

const clocks = [...document.querySelectorAll('[data-elapsed]')];
function pad(value) {
  return String(value).padStart(2, '0');
}
function render(clock, seconds) {
  clock.textContent = Math.floor(seconds / 3600) + ':' + pad(Math.floor(seconds / 60) % 60) + ':' + pad(seconds % 60);
}
for (const clock of clocks) render(clock, Number(clock.dataset.elapsed));
if (clocks.length && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
  setInterval(() => {
    for (const clock of clocks) {
      const seconds = Number(clock.dataset.elapsed) + 1;
      clock.dataset.elapsed = String(seconds);
      render(clock, seconds);
    }
  }, 1000);
}

const simButton = document.querySelector('[data-sim]');
if (simButton) {
  const route = document.querySelector('.route');
  const status = document.querySelector('[data-sim-status]');
  const counter = document.querySelector('[data-drops]');
  let drops = Number(counter.textContent);
  simButton.hidden = false;
  simButton.addEventListener('click', () => {
    const down = !route.classList.contains('down');
    route.classList.toggle('down', down);
    simButton.textContent = down ? text.restore : text.fail;
    simButton.setAttribute('aria-pressed', String(down));
    status.textContent = down ? text.down : text.up;
    for (const node of document.querySelectorAll('[data-up]')) {
      node.textContent = down ? node.dataset.down : node.dataset.up;
    }
    if (down) {
      drops += 1;
      counter.textContent = String(drops);
    }
  });
}

function openLinkedAnswer() {
  const target = window.location.hash && document.getElementById(window.location.hash.slice(1));
  if (target && target.tagName === 'DETAILS') target.open = true;
}

window.addEventListener('hashchange', openLinkedAnswer);
openLinkedAnswer();

const copyStatus = document.querySelector('#copy-status');

document.querySelectorAll('[data-copy]').forEach((button) => {
  const source = document.querySelector(button.dataset.copy);
  const label = button.textContent;
  let reset;
  button.hidden = false;
  button.addEventListener('click', async () => {
    clearTimeout(reset);
    copyStatus.textContent = '';
    try {
      await navigator.clipboard.writeText(source.textContent.trim());
      button.textContent = text.copied;
      copyStatus.textContent = button.getAttribute('aria-label') + text.copyDone;
    } catch {
      const details = source.closest('details');
      if (details) details.open = true;
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(source);
      selection.removeAllRanges();
      selection.addRange(range);
      button.textContent = text.manual;
      copyStatus.textContent = text.selected;
    }
    reset = setTimeout(() => {
      button.textContent = label;
    }, 2000);
  });
});

// Hero demo: autoplay only when motion is welcome, and only while it is on screen.
const demo = document.querySelector('[data-demo]');
if (demo) {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    demo.controls = true;
  } else if ('IntersectionObserver' in window) {
    new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) demo.play().catch(() => { demo.controls = true; });
      else demo.pause();
    }, { threshold: 0.25 }).observe(demo);
  } else {
    demo.play().catch(() => { demo.controls = true; });
  }
}
