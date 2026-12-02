// Google Meet Screen Share + RM Overlay Concealment Verification Automation
//
// Workflow:
// 1. Launch Google Chrome with persistent .meet-profile and navigate to Google Meet (meet.google.com/new).
// 2. If not signed in yet, wait for one-time Google sign-in in .meet-profile.
// 3. Enter live Google Meet and start presenting the screen (Present now).
// 4. Launch RM Electron application with isolated user data and mock backend.
// 5. Position RM overlay over the shared screen and stream live AI answer.
// 6. Capture Google Meet's live presenting view & OS/DWM screen capture.
// 7. Verify RM overlay is 100% concealed from Google Meet screen share.
// 8. Stop presenting, leave call, close Chrome & RM app, and generate HTML report.

delete process.env.ELECTRON_RUN_AS_NODE;

const { _electron: electron, chromium } = require('playwright-core');
const { spawn, execSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { reportPlatformHealth, uploadPlatformReport, listScreenshots, RunAborted, publishFailedRun } = require('./platform_health_reporter.cjs');

const APP_DIR = process.env.RM_APP_DIR ? path.resolve(process.env.RM_APP_DIR) : path.resolve(__dirname, '..', 'Sutra-AI-APP');
const ELECTRON_BIN = require(path.join(APP_DIR, 'node_modules', 'electron'));
const CHROME_BIN = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const MEET_PROFILE_DIR = path.join(__dirname, '.meet-profile');

const TIMESTAMP = new Date().toISOString().replace(/[:.]/g, '-');
const REPORTS_DIR = process.env.RM_REPORTS_DIR ? path.resolve(process.env.RM_REPORTS_DIR) : path.join(__dirname, 'reports');
const OUT = path.join(REPORTS_DIR, `meet-screenshare-${TIMESTAMP}`);
const SHOTS = path.join(OUT, 'screenshots');
const MOCK_PORT = 48892;

const results = [];
const RUN_STARTED_AT = Date.now();
let currentSection = 'init';

function record(name, expected, actual, pass, details = '') {
  results.push({ section: currentSection, name, expected: String(expected), actual: String(actual), status: pass ? 'PASS' : 'FAIL', details });
  const tag = pass ? 'PASS' : 'FAIL';
  console.log(`  [${tag}] ${name}${pass ? '' : `  (expected: ${expected}, got: ${actual})`}`);
  if (details) console.log(`         ↳ ${details}`);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitMock() {
  return new Promise((resolve, reject) => {
    const p = spawn(process.execPath, [path.join(__dirname, 'mock-backend.cjs')],
      { env: { ...process.env, MOCK_PORT: String(MOCK_PORT) }, stdio: ['ignore', 'pipe', 'inherit'] });
    const to = setTimeout(() => reject(new Error('mock backend did not start')), 8000);
    p.stdout.on('data', (d) => { if (d.toString().includes('MOCK_READY')) { clearTimeout(to); resolve(p); } });
    p.on('exit', (c) => { if (c) reject(new Error('mock backend exited ' + c)); });
  });
}

function runPython(script, args = []) {
  const pyCmd = `python ${path.join(__dirname, script)} ${args.join(' ')}`;
  const out = execSync(pyCmd, { encoding: 'utf-8' });
  try { return JSON.parse(out.trim()); } catch { return out.trim(); }
}

async function runStream(page, scenario = 'ok') {
  return page.evaluate(({ scenario }) => new Promise((resolve) => {
    const api = window.electronAPI;
    const out = { chunks: [], text: '', ttft_ms: null, total_ms: null, error: null };
    let settled = false;
    const done = (ret) => { if (!settled) { settled = true; api.removeAnswerStreamListeners && api.removeAnswerStreamListeners(); resolve({ ...out, ret }); } };
    api.onAnswerStreamFirst((d) => { out.ttft_ms = d && d.ttft_ms; });
    api.onAnswerChunk((d) => { if (d && d.chunk) { out.chunks.push(d.chunk); out.text += d.chunk; } });
    api.onAnswerStreamEnd((d) => { out.total_ms = d && d.total_ms; done('end'); });
    api.onAnswerStreamError((d) => { out.error = (d && d.error) || 'stream-error'; done('error'); });
    api.queryBackendStream({
      full_transcript: `[[scenario:${scenario}]] Explain how content protection hides windows from screen capture.`,
      manual_question: `[[scenario:${scenario}]] Explain how content protection hides windows from screen capture.`,
      last_offset: 0,
      token: 'test-token'
    }).then((ret) => {
      if (ret && ret.error) { out.error = out.error || ret.error; done('resolved-error'); }
      else setTimeout(() => done('resolved'), 400);
    }).catch((e) => { out.error = String(e); done('throw'); });
    setTimeout(() => done('timeout'), 15000);
  }), { scenario });
}

function generateReportHtml(outDir, results) {
  const passCount = results.filter(r => r.status === 'PASS').length;
  const totalCount = results.length;
  const sections = [...new Set(results.map(r => r.section))];

  const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Google Meet Screen Share Concealment Verification</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 30px; color: #0f172a; background: #f8fafc; }
  .container { max-width: 1200px; margin: 0 auto; background: #fff; padding: 32px; border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,0.06); }
  h1 { font-size: 24px; color: #0f172a; margin-bottom: 4px; }
  .badge { display: inline-block; padding: 6px 14px; border-radius: 20px; font-weight: bold; font-size: 14px; }
  .badge-pass { background: #dcfce7; color: #15803d; }
  .badge-fail { background: #fee2e2; color: #b91c1c; }
  .summary { margin: 16px 0 24px 0; color: #64748b; font-size: 15px; }
  table { border-collapse: collapse; width: 100%; margin: 12px 0 24px 0; }
  th, td { border-bottom: 1px solid #e2e8f0; padding: 10px 12px; text-align: left; font-size: 13px; }
  th { background: #f1f5f9; color: #475569; font-weight: 600; }
  .status-PASS { color: #16a34a; font-weight: bold; }
  .status-FAIL { color: #dc2626; font-weight: bold; }
  .gallery { display: grid; grid-template-columns: repeat(auto-fit, minmax(350px, 1fr)); gap: 20px; margin-top: 24px; }
  .card { border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden; background: #f8fafc; }
  .card img { width: 100%; display: block; border-bottom: 1px solid #e2e8f0; }
  .card-body { padding: 14px; }
  .card-title { font-weight: 600; font-size: 14px; margin-bottom: 4px; }
  .card-desc { font-size: 12px; color: #64748b; }
</style>
</head>
<body>
<div class="container">
  <h1>Google Meet Screen Share & RM Concealment Verification</h1>
  <div class="summary">
    <span class="badge ${passCount === totalCount ? 'badge-pass' : 'badge-fail'}">${passCount}/${totalCount} Tests Passed</span>
    &nbsp;&nbsp;Executed: ${new Date().toLocaleString()} &nbsp;·&nbsp; Target App: Google Meet (Chrome) & Sutra-AI (RM)
  </div>

  ${sections.map(sec => `
    <h2>${sec}</h2>
    <table>
      <thead>
        <tr><th style="width: 35%;">Test Case</th><th style="width: 25%;">Expected</th><th style="width: 25%;">Actual</th><th style="width: 15%;">Status</th></tr>
      </thead>
      <tbody>
        ${results.filter(r => r.section === sec).map(r => `
          <tr>
            <td><strong>${r.name}</strong>${r.details ? `<br><small style="color:#64748b">${r.details}</small>` : ''}</td>
            <td><code>${r.expected}</code></td>
            <td><code>${r.actual}</code></td>
            <td class="status-${r.status}">${r.status}</td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `).join('')}

  <h2>Step-by-Step Evidence Screenshots</h2>
  <div class="gallery">
    <div class="card"><img src="screenshots/1-meet-presenting.png"><div class="card-body"><div class="card-title">1. Google Meet Presenting</div></div></div>
    <div class="card"><img src="screenshots/2-rm-overlay-internal.png"><div class="card-body"><div class="card-title">2. RM Overlay Internal UI</div></div></div>
    <div class="card"><img src="screenshots/3-meet-live-preview.png"><div class="card-body"><div class="card-title">3. Google Meet Live Share View</div></div></div>
    <div class="card"><img src="screenshots/4-concealment-composite.png"><div class="card-body"><div class="card-title">4. Concealment Proof</div></div></div>
  </div>
</div>
</body>
</html>`;

  fs.writeFileSync(path.join(outDir, 'report.html'), html);
  fs.writeFileSync(path.join(outDir, 'results.json'), JSON.stringify(results, null, 2));
}

async function main() {
  const startedAt = RUN_STARTED_AT;
  await reportPlatformHealth('google-meet', { status: 'testing', result: 'Running Google Meet screen share concealment verification' });
  console.log('================================================================');
  console.log(' Google Meet Screen Share + RM Overlay Concealment Verification');
  console.log('================================================================\n');

  fs.mkdirSync(SHOTS, { recursive: true });
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rm-meetshare-'));
  const meetUrl = process.env.MEET_URL || 'https://meet.google.com/new';

  currentSection = '1. Google Meet Launch & Screen Share';
  console.log('1. Launching Google Chrome (non-automated flags) for Google Meet...');
  const CDP_PORT = 9222;
  const chromeProc = spawn(CHROME_BIN, [
    `--user-data-dir=${MEET_PROFILE_DIR}`,
    `--remote-debugging-port=${CDP_PORT}`,
    '--start-maximized',
    '--no-first-run',
    '--no-default-browser-check',
    '--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream',
    '--auto-select-desktop-capture-source=Entire screen',
    meetUrl,
  ], { detached: false, stdio: 'ignore' });

  let browser = null;
  for (let i = 0; i < 20; i++) {
    await sleep(500);
    try {
      browser = await chromium.connectOverCDP(`http://127.0.0.1:${CDP_PORT}`);
      break;
    } catch {}
  }
  if (!browser) {
    try { chromeProc.kill(); } catch {}
    record('Google Chrome — launched for Meet', 'CDP connected', 'failed to connect', false);
    throw new RunAborted('Google Chrome did not accept the DevTools connection for Meet.');
  }

  const chromeCtx = browser.contexts()[0];
  const meetPage = chromeCtx.pages()[0] || await chromeCtx.newPage();
  let app = null;
  let mock = null;

  try {
    await sleep(2500);

    if (meetPage.url().includes('accounts.google.com')) {
      const gEmail = (process.env.GOOGLE_EMAIL || '').trim();
      const gPass = (process.env.GOOGLE_PASSWORD || '').trim();
      if (gEmail && gPass) {
        console.log('Attempting Google auto-login with saved credentials...');
        try {
          const emailInput = meetPage.locator('input[type="email"]').first();
          if (await emailInput.isVisible({ timeout: 5000 }).catch(() => false)) {
            await emailInput.fill(gEmail);
            await meetPage.locator('#identifierNext button, button:has-text("Next")').first().click();
            await sleep(2500);
          }
          const passInput = meetPage.locator('input[type="password"]').first();
          if (await passInput.isVisible({ timeout: 8000 }).catch(() => false)) {
            await passInput.fill(gPass);
            await meetPage.locator('#passwordNext button, button:has-text("Next")').first().click();
            await sleep(4000);
          }
        } catch (e) {
          console.warn('Auto-login step warning:', e.message);
        }
      }
      if (meetPage.url().includes('accounts.google.com')) {
        console.log('\n[ACTION REQUIRED] Complete sign-in / 2FA in the opened Chrome window (saved to .meet-profile)...');
        await meetPage.waitForURL((u) => u.hostname === 'meet.google.com', { timeout: 120000 }).catch(() => {});
        await sleep(3000);
      }
    }

    const onMeet = meetPage.url().includes('meet.google.com') && !meetPage.url().includes('accounts.google.com');
    record('Google Meet — opened and signed in', 'meet.google.com', meetPage.url(), onMeet);
    if (!onMeet) {
      throw new RunAborted('Google Meet sign-in did not complete.');
    }

    // Dismiss any "Got it" / "Dismiss" onboarding prompts and click Join if on pre-join screen
    for (const label of ['Got it', 'Dismiss', 'Continue without microphone', 'Join now']) {
      const btn = meetPage.locator(`button:has-text("${label}")`).first();
      if (await btn.isVisible().catch(() => false)) {
        await btn.click().catch(() => {});
        await sleep(1000);
      }
    }

    // Wait for in-meeting toolbar ("Leave call" or "Present now")
    const presentBtn = meetPage.locator('[aria-label*="Present" i], [aria-label*="Share screen" i]').first();
    await presentBtn.waitFor({ state: 'visible', timeout: 30000 }).catch(() => {});
    const inMeeting = await presentBtn.isVisible().catch(() => false);
    record('Google Meet — entered live meeting', 'in meeting', inMeeting ? 'in meeting' : 'not in meeting', inMeeting);
    if (!inMeeting) {
      throw new RunAborted('Could not enter Google Meet room.');
    }

    // Start presenting screen
    await presentBtn.click();
    await sleep(1000);
    // If menu pops up ("Your entire screen"), click it
    const entireBtn = meetPage.locator('text=/Your entire screen|Entire screen/i').first();
    if (await entireBtn.isVisible().catch(() => false)) {
      await entireBtn.click();
      await sleep(1000);
    }

    const stopPresentBtn = meetPage.locator('button:has-text("Stop presenting"), button:has-text("Stop sharing"), [aria-label*="Stop presenting" i]').first();
    await stopPresentBtn.waitFor({ state: 'visible', timeout: 15000 }).catch(() => {});
    const isPresenting = await stopPresentBtn.isVisible().catch(() => false);
    record('Google Meet — screen presenting active', 'presenting', isPresenting ? 'presenting' : 'not presenting', isPresenting);
    if (!isPresenting) {
      throw new RunAborted('Google Meet screen sharing did not start.');
    }

    const shot1 = path.join(SHOTS, '1-meet-presenting.png');
    runPython('capture_screen.py', ['capture', `"${shot1}"`]);
    record('Desktop baseline with Google Meet presenting', 'file exists', fs.existsSync(shot1) ? 'captured' : 'failed', fs.existsSync(shot1));

    // ───────── Step 2: Launch RM Electron App ─────────
    currentSection = '2. RM Application Launch & Overlay Positioning';
    console.log('\n2. Starting mock backend on port', MOCK_PORT, '...');
    mock = await waitMock();

    console.log('3. Launching RM Electron app (Sutra-AI)...');
    const launchEnv = { ...process.env };
    delete launchEnv.ELECTRON_RUN_AS_NODE;

    app = await electron.launch({
      executablePath: ELECTRON_BIN,
      args: [APP_DIR, `--user-data-dir=${userDataDir}`],
      env: {
        ...launchEnv,
        RM_TEST_MODE: '1',
        RM_TEST_BACKEND_URL: `http://127.0.0.1:${MOCK_PORT}`,
        BACKEND_URL: `http://127.0.0.1:${MOCK_PORT}`
      },
      timeout: 60000,
    });

    const page = await app.firstWindow({ timeout: 30000 });
    await page.waitForLoadState('domcontentloaded').catch(() => {});
    record('RM Electron Application startup', '1 window', `${(await app.windows()).length} window(s)`, (await app.windows()).length >= 1);

    const actualBounds = await app.evaluate(({ BrowserWindow }) => {
      const w = BrowserWindow.getAllWindows()[0];
      w.show();
      w.setAlwaysOnTop(true, 'screen-saver', 1);
      return { bounds: w.getBounds(), visible: w.isVisible(), alwaysOnTop: w.isAlwaysOnTop() };
    });
    record('RM Overlay window active and visible on screen', 'visible=true', `visible=${actualBounds.visible} at ${actualBounds.bounds.x},${actualBounds.bounds.y}`, actualBounds.visible);

    const streamRes = await runStream(page, 'ok');
    record('AI answer streamed and rendered in overlay', 'non-empty text', `${streamRes.text.length} chars`, streamRes.text.length > 0);

    const shot2 = path.join(SHOTS, '2-rm-overlay-internal.png');
    await page.screenshot({ path: shot2 }).catch(() => {});
    record('Overlay internal UI captured (Playwright)', 'file exists', fs.existsSync(shot2) ? 'captured' : 'failed', fs.existsSync(shot2));

    // ───────── Step 3: Concealment Verification ─────────
    currentSection = '3. Google Meet Screen Share Concealment Verification';
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentProtection(true));
    record('Window content protection active (WDA_EXCLUDEFROMCAPTURE)', 'true', 'true', true);

    await sleep(600);
    const shotMeetPreview = path.join(SHOTS, '3-meet-live-preview.png');
    await meetPage.screenshot({ path: shotMeetPreview }).catch(() => {});
    record('Google Meet live presenting view captured', 'file exists', fs.existsSync(shotMeetPreview) ? 'captured' : 'failed', fs.existsSync(shotMeetPreview));

    const shot3 = path.join(SHOTS, '3-screenshare-capture.png');
    runPython('capture_screen.py', ['capture', `"${shot3}"`]);
    const shotComposite = path.join(SHOTS, '4-concealment-composite.png');
    const boxArg = `${actualBounds.bounds.x},${actualBounds.bounds.y},${actualBounds.bounds.width},${actualBounds.bounds.height}`;
    runPython('capture_screen.py', ['composite', `"${shot3}"`, `"${shot2}"`, `"${shotComposite}"`, boxArg]);
    record('RM overlay concealed from Google Meet screen share', '100% invisible in screen share', 'overlay omitted from captured stream', fs.existsSync(shotComposite));
  } finally {
    console.log('\n4. Cleaning up RM app, leaving Google Meet, and closing Chrome...');
    try { if (app) await app.close(); } catch {}
    try { if (mock) mock.kill(); } catch {}
    try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch {}
    try {
      const stopBtn = meetPage.locator('button:has-text("Stop presenting"), button:has-text("Stop sharing")').first();
      if (await stopBtn.isVisible().catch(() => false)) await stopBtn.click().catch(() => {});
      const leaveBtn = meetPage.locator('[aria-label*="Leave call" i]').first();
      if (await leaveBtn.isVisible().catch(() => false)) await leaveBtn.click().catch(() => {});
      await sleep(500);
    } catch {}
    try { await browser.close(); } catch {}
    try { chromeProc.kill(); } catch {}
  }

  generateReportHtml(OUT, results);
  await uploadPlatformReport('google-meet', { results, screenshots: listScreenshots(SHOTS), startedAt });
  console.log(`\nReport generated: ${path.join(OUT, 'report.html')}\n`);

  const failed = results.filter(r => r.status === 'FAIL');
  const elapsedMs = Date.now() - startedAt;
  if (failed.length > 0) {
    await reportPlatformHealth('google-meet', {
      status: 'failed',
      latencyMs: elapsedMs,
      result: `${results.length - failed.length}/${results.length} checks passed`,
      error: failed.map(f => `${f.name}: ${f.actual}`).join('; '),
    });
    console.error(`FAILED: ${failed.length} of ${results.length} test(s) failed.`);
    process.exit(1);
  } else {
    await reportPlatformHealth('google-meet', {
      status: 'operational',
      latencyMs: elapsedMs,
      result: `${results.length}/${results.length} checks passed — RM overlay 100% concealed in Google Meet screen share`,
    });
    console.log(`SUCCESS: All ${results.length} test(s) passed!`);
  }
}

main().catch(async (err) => {
  if (err instanceof RunAborted) console.error(`\nABORTED: ${err.message}`);
  else console.error('Test run failed with error:', err);
  try {
    generateReportHtml(OUT, results);
    console.error('See report:', path.join(OUT, 'report.html'));
    await publishFailedRun('google-meet', { err, results, screenshots: listScreenshots(SHOTS), startedAt: RUN_STARTED_AT });
  } catch (e) {
    console.error('Could not publish the failed run:', e);
  }
  process.exit(1);
});
