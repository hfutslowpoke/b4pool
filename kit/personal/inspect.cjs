// Read or drive the GitCode personal Notebook page with a saved Cookie.
//
// This is the browser half of the B-route renewal.  It is intentionally
// read-only unless --create or --stop is passed.  It never prints Cookie or
// Token values; the account name is redacted from page output.
//
// Modes:
//   --page (default)  open the Notebook lab and dump page state
//   --desk            open the dashboard
//   --manage          open the Notebook management page
//   --stop            stop the currently drained lease
//   --create          click the free 910B4 profile once
//   --active/--timer  inspect an active lease
//
// Required env:
//   B4_PERSONAL_SLOT   slot name, e.g. b4-example-online
//   B4_PERSONAL_STAGE  evidence directory (default: this directory)
//   B4POOL_DIR         config directory (default: ~/.config/b4pool/default)
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFileSync } = require('node:child_process');
const { chromium } = require(process.env.B4_PLAYWRIGHT_MODULE || 'playwright');
const mode = (process.argv[2] || '--page').slice(2);

const root = process.env.B4POOL_DIR || path.join(os.homedir(), '.config', 'b4pool', 'default');
const slot = process.env.B4_PERSONAL_SLOT;
if (!slot) throw new Error('B4_PERSONAL_SLOT is required');
if (!/^b4-[a-z0-9]+-online$/.test(slot)) throw new Error('Expected a personal Notebook slot.');
const stage = process.env.B4_PERSONAL_STAGE || __dirname;
const account = JSON.parse(fs.readFileSync(path.join(root, 'pool.json'), 'utf8'))
  .slots[slot].account;
const session = fs.readFileSync(path.join(root, 'accounts', account + '.cookies'), 'utf8');
const cookies = session.split(/\r?\n/).map(line => line.trim())
  .filter(line => line && !line.startsWith('#') && line.includes('='))
  .map(line => {
    const edge = line.indexOf('=');
    return { name: line.slice(0, edge), value: line.slice(edge + 1),
      domain: '.gitcode.com', path: '/', secure: true };
  });

function checkDrained() {
  const source = `
from datetime import datetime
import json,sqlite3,sys
from pathlib import Path
root=Path(sys.argv[1])
slot=sys.argv[2]
config=json.loads((root/'pool.json').read_text())['slots'][slot]
descriptor=json.loads(Path(config['env']).expanduser().read_text())
expires=datetime.fromisoformat(descriptor['created_at']).timestamp()+descriptor['ttl_minutes']*60
if not config.get('drain') and expires-datetime.now().timestamp()>900:
    raise SystemExit('Wait for drain before stopping a Notebook.')
state=Path(json.loads((root/'pool.json').read_text())['state_dir']).expanduser()
try:
    db=sqlite3.connect(f"file:{state}/jobs.sqlite?mode=ro",uri=True)
    count=db.execute("SELECT count(*) FROM jobs WHERE slot=? AND phase NOT IN ('done','failed','lost')",
                     (slot,)).fetchone()[0]
except Exception:
    count=0
if count:
    raise SystemExit('The Notebook still owns active jobs.')
print(json.dumps({'expires':expires,'provider':descriptor.get('provider_notebook_id')}))
`;
  const result = execFileSync(process.env.B4_PYTHON || 'python3', ['-c', source, root, slot], { encoding: 'utf8' });
  return JSON.parse(result);
}

(async () => {
  // Some pool hosts can only reach GitCode through the local reverse proxy.
  // Leave the default unchanged (direct), but allow opting in explicitly.
  const proxy = process.env.B4_CHROMIUM_PROXY || '';
  const launchArgs = proxy ? [`--proxy-server=${proxy}`] : ['--no-proxy-server'];
  const browser = await chromium.launch({
    args: launchArgs,
    executablePath: process.env.B4_BROWSER_PATH || undefined,
    headless: process.env.B4_HEADLESS !== '0',
  });
  try {
    const ctx = await browser.newContext({ locale: 'zh-CN' });
    await ctx.addCookies(cookies);
    const page = await ctx.newPage();
    let observed;
    if (mode === 'create' || mode === 'stop') {
      const writeLog = mode === 'create' ? 'create-responses.ndjson' : 'stop-responses.ndjson';
      const requested = path.join(stage, 'create-click.json');
      if (mode === 'create' && fs.existsSync(requested)) {
        throw new Error('Creation already requested, inspect the current UI.');
      }
      page.on('response', async response => {
        const target = new URL(response.url());
        const method = response.request().method();
        if (!target.hostname.endsWith('.gitcode.com') && target.hostname !== 'gitcode.com') return;
        if (method === 'GET' && !/online-action|notebook/i.test(target.pathname)) return;
        const contentType = response.headers()['content-type'] || '';
        if (!contentType.includes('application/json')) return;
        try {
          const payload = await response.json();
          if (method === 'GET' && payload && typeof payload === 'object' &&
              'expire_time' in payload && 'start_id' in payload) observed = payload;
          fs.appendFileSync(path.join(stage, writeLog),
            JSON.stringify({ time: new Date().toISOString(), method, path: target.pathname,
              status: response.status(), result: payload }) + '\n', { mode: 0o600 });
        } catch {}
      });
    }
    const profile = 'https://gitcode.com/user/' + encodeURIComponent(account) + '/notebook';
    const url = mode === 'desk' ? 'https://gitcode.com/dashboard' :
      (mode === 'manage' || mode === 'stop' ? profile : profile + '/lab');
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 20000 });
    const verdict = /Activate Notebook|Launch now|JupyterLab|激活\s*Notebook|立即启动|剩余时长|资源不足|Notebook 运行中|开始使用|停止运行/;
    await page.waitForFunction(pattern => new RegExp(pattern).test(document.body.innerText),
      verdict.source, { timeout: 15000 }).catch(() => {});
    if (mode === 'stop') {
      const expected = checkDrained();
      const stopped = page.getByText('Notebook 已停止', { exact: true });
      if (await stopped.isVisible()) {
        console.log('The previous lease is already stopped.');
      } else {
        const close = page.getByRole('button', { name: '关闭 Notebook', exact: true });
        await close.waitFor({ timeout: 8000 });
        const expires = Date.parse(observed?.expire_time + '+08:00') / 1000;
        if (observed?.status !== 1 || expires !== expected.expires ||
            (expected.provider && String(observed.notebook_id) !== expected.provider)) {
          throw new Error('The provider lease differs from the drained lease.');
        }
        const stamp = path.join(stage, 'stop-click.json');
        fs.writeFileSync(stamp, JSON.stringify({ time: new Date().toISOString() }) + '\n',
          { mode: 0o600, flag: 'wx' });
        await close.click();
        const dialog = page.getByRole('dialog');
        await dialog.waitFor({ timeout: 1500 }).catch(() => {});
        if (await dialog.count() && await dialog.isVisible()) {
          const confirm = dialog.getByRole('button',
            { name: /^(关闭|确定|确认|确认关闭|确定关闭|关闭 Notebook)$/ });
          await confirm.click({ timeout: 7500 });
        }
        await stopped.waitFor({ timeout: 60000 });
        console.log('The provider confirms the previous lease is stopped.');
      }
    }
    if (mode === 'create') {
      // The profile names below are the free 910B4 profile current at the time
      // of writing.  Update them if GitCode changes its catalog.
      const activate = page.getByRole('button', { name: '激活 Notebook', exact: true });
      await activate.click({ timeout: 10000 });
      const resource = 'NPU basic · 1 * NPU 910B · 4v CPU · 8GB';
      const combo = page.getByRole('combobox');
      await combo.filter({ hasText: /NPU basic/ }).click({ timeout: 6000 });
      await page.getByRole('option', { name: resource, exact: true }).click({ timeout: 6000 });
      const image = 'ubuntu22-cann9.2.1-python3.11-jupyter:v1.1.0-notebook';
      if (!(await combo.filter({ hasText: image }).count())) {
        await combo.nth(1).click({ timeout: 6000 });
        await page.getByRole('option', { name: image, exact: true }).click({ timeout: 6000 });
      }
      const selected = await combo.allInnerTexts();
      if (!selected.includes(resource) || !selected.includes(image) ||
        !selected.some(x => /限时免费.*50G/.test(x))) throw new Error('Unexpected Notebook selections.');
      const launch = page.getByRole('button', { name: '立即启动', exact: true });
      if (!(await launch.isEnabled())) throw new Error('Launch is unavailable.');
      fs.writeFileSync(path.join(stage, 'create-click.json'),
        JSON.stringify({ time: new Date().toISOString(), resource, image }) + '\n', { mode: 0o600, flag: 'wx' });
      await launch.click({ timeout: 8000 });
      console.log('Clicked the free 4v/8GB NPU profile once.');
      for (let attempt = 0; attempt < 15; attempt++) {
        const urls = await page.locator('iframe[src],a[href]')
          .evaluateAll(nodes => nodes.map(x => x.src || x.href)
            .filter(url => url.includes('aihub-run.gitcode.com/online-action/')));
        if (urls.length) {
          fs.writeFileSync(path.join(stage, 'jupyter-urls.json'), JSON.stringify(urls) + '\n',
            { mode: 0o600 });
          console.log('The page returned a personal Jupyter route.');
          break;
        }
        const body = await page.locator('body').innerText();
        if (/资源不足|无可用资源|启动失败|可用时长不足|额度不足/.test(body)) {
          console.log(body.split('\n').filter(x => x.length < 100 && /资源不足|无可用资源|启动失败|不足/.test(x)).join('\n'));
          break;
        }
        await page.waitForTimeout(5000);
      }
    }
    if (process.argv.includes('--preview') || process.argv.includes('--resources') ||
        process.argv.includes('--images')) {
      const activate = page.getByRole('button',
        { name: /^(Activate Notebook|激活\s*Notebook|激活笔记本)$/i });
      const waitForExpiry = process.argv.includes('--preview');
      for (let attempt = 0; attempt < (waitForExpiry ? 12 : 1); attempt++) {
        if (await activate.count() === 1 && await activate.isVisible()) {
          await activate.click();
          await page.getByText(/NPU\s*basic|NPU 基础型/, { exact: false })
            .first().waitFor({ timeout: 12000 }).catch(() => {});
          break;
        }
        if (waitForExpiry && attempt < 11) {
          await page.waitForTimeout(12000);
          await page.reload({ waitUntil: 'domcontentloaded', timeout: 20000 });
          await page.waitForTimeout(1500);
        }
      }
      if (process.argv.includes('--resources')) {
        const gpu = page.getByRole('combobox').filter({ hasText: /NPU basic/ });
        await gpu.click({ timeout: 5000 });
        await page.waitForTimeout(700);
      }
      if (process.argv.includes('--images')) {
        await page.getByText('请选择镜像', { exact: true }).click({ timeout: 5000 });
        await page.waitForTimeout(700);
      }
      const controls = await page.locator('button,[role=button],input,[role=option],select')
        .evaluateAll(nodes => nodes.map(x => [x.tagName, x.getAttribute('role'),
          x.getAttribute('type'), x.getAttribute('placeholder'), x.innerText?.trim()])
          .filter(row => row.some(Boolean)));
      fs.writeFileSync(path.join(stage, mode + '-controls.json'), JSON.stringify(controls, null, 2),
        { mode: 0o600 });
    }
    if (['active', 'timer', 'desk', 'manage'].includes(mode)) {
      await page.waitForTimeout(1500);
      if (mode === 'timer') {
        await page.getByText(/^\d{2}:\d{2}:\d{2}$/).first().hover({ timeout: 5000 });
        await page.waitForTimeout(1000);
      }
      const controls = await page.locator('button,[role=button],[aria-label],[title]')
        .evaluateAll(nodes => nodes.map(x => ({
          text: x.innerText?.trim(), title: x.getAttribute('title'),
          aria: x.getAttribute('aria-label'), role: x.getAttribute('role'),
          tag: x.tagName, disabled: x.disabled, tooltip: x.getAttribute('data-state')
        })));
      fs.writeFileSync(path.join(stage, 'active-controls.json'), JSON.stringify(controls, null, 2),
        { mode: 0o600 });
      const links = await page.locator('a[href]').evaluateAll(nodes => nodes
        .map(x => [x.innerText, x.href]).filter(row => /notebook|dashboard|workbench/.test(row[1])));
      fs.writeFileSync(path.join(stage, 'active-links.json'), JSON.stringify(links, null, 2), { mode: 0o600 });
      await page.screenshot({ path: path.join(stage, 'active-top.png'),
        clip: { x: 0, y: 0, width: 1280, height: 235 }, timeout: 8000 }).catch(() => {});
    }
    const body = await page.locator('body').innerText();
    fs.writeFileSync(path.join(stage, mode + '-ui.txt'), body, { mode: 0o600 });
    console.log('PAGE', new URL(page.url()).hostname);
    for (const row of body.split(/\n/)) {
      if (row.length <= 90 && /Activate|Notebook|Jupyter|启动|终止|过期|到期|时长|运行中|资源不足|登录|免费|NPU/.test(row)) {
        console.log(row.replaceAll(account, '[account]'));
      }
    }
  } finally {
    await browser.close();
  }
})().catch(e => {
  console.error(String(e.message).split('\n')[0]);
  process.exitCode = 1;
});
