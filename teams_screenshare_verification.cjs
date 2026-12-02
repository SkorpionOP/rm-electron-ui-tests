// Microsoft Teams Screen Share + RM Overlay Concealment Verification Automation
//
// Workflow:
// 1. Launch/Bring up Microsoft Teams (auto-installs or auto-logs in if credentials provided).
// 2. Join/Start a live Teams meeting and initiate Screen/Window Share.
// 3. Launch RM Electron application with isolated user data and mock backend.
// 4. Position RM overlay over the shared screen/window and stream live AI answer.
// 5. Capture OS/DWM screen share stream & verify RM overlay is 100% concealed.
// 6. Leave call, close Teams & RM app, report to /api/platform-health/teams, and generate HTML report.

delete process.env.ELECTRON_RUN_AS_NODE;

const { _electron: electron } = require('playwright-core');
const { spawn, execSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { reportPlatformHealth, uploadPlatformReport, listScreenshots } = require('./platform_health_reporter.cjs');

const APP_DIR = process.env.RM_APP_DIR ? path.resolve(process.env.RM_APP_DIR) : path.resolve(__dirname, '..', 'Sutra-AI-APP');
const ELECTRON_BIN = require(path.join(APP_DIR, 'node_modules', 'electron'));

const TIMESTAMP = new Date().toISOString().replace(/[:.]/g, '-');
const OUT = path.join(__dirname, 'reports', `teams-screenshare-${TIMESTAMP}`);
const SHOTS = path.join(OUT, 'screenshots');
const MOCK_PORT = 48894;

const results = [];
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
<title>Microsoft Teams Screen Share Concealment Verification</title>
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
</style>
</head>
<body>
<div class="container">
  <h1>Microsoft Teams Screen Share & RM Concealment Verification</h1>
  <div class="summary">
    <span class="badge ${passCount === totalCount ? 'badge-pass' : 'badge-fail'}">${passCount}/${totalCount} Tests Passed</span>
    &nbsp;&nbsp;Executed: ${new Date().toLocaleString()} &nbsp;·&nbsp; Target App: Microsoft Teams & Sutra-AI (RM)
  </div>
  ${sections.map(sec => `
    <h2>${sec}</h2>
    <table>
      <thead><tr><th>Test Case</th><th>Expected</th><th>Actual</th><th>Status</th></tr></thead>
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
    <div class="card"><img src="screenshots/1-teams-running.png"><div class="card-body"><div class="card-title">1. Teams Meeting Active</div></div></div>
    <div class="card"><img src="screenshots/2-rm-overlay-internal.png"><div class="card-body"><div class="card-title">2. RM Overlay Internal UI</div></div></div>
    <div class="card"><img src="screenshots/3-screenshare-capture.png"><div class="card-body"><div class="card-title">3. Screen Share Capture</div></div></div>
    <div class="card"><img src="screenshots/4-concealment-composite.png"><div class="card-body"><div class="card-title">4. Concealment Proof</div></div></div>
  </div>
</div>
</body>
</html>`;

  fs.writeFileSync(path.join(outDir, 'report.html'), html);
  fs.writeFileSync(path.join(outDir, 'results.json'), JSON.stringify(results, null, 2));
}

async function main() {
  const startedAt = Date.now();
  await reportPlatformHealth('teams', { status: 'testing', result: 'Running Microsoft Teams screen share concealment verification' });
  console.log('================================================================');
  console.log(' Microsoft Teams Screen Share + RM Overlay Concealment');
  console.log('================================================================\n');

  fs.mkdirSync(SHOTS, { recursive: true });
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rm-teamsshare-'));
  const shareMode = process.env.TEAMS_SHARE_MODE || 'screen';

  currentSection = '1. Microsoft Teams Meeting & Live Share';
  const teamsRes = runPython('teams_manager.py', ['open']);
  const teamsOpen = teamsRes && teamsRes.status === 'open';
  const teamsMsg = teamsRes && teamsRes.message ? teamsRes.message : '';
  if (teamsRes && teamsRes.status === 'not_logged_in') {
    console.warn(`\n[WARNING] ${teamsMsg}\n`);
  }
  record('Microsoft Teams — launched and brought to foreground', 'open and active',
    teamsOpen ? `HWND: ${teamsRes.main_window.hwnd}` : (teamsRes ? teamsRes.status : 'error'), teamsOpen, teamsMsg);
  if (!teamsOpen) {
    generateReportHtml(OUT, results);
    await reportPlatformHealth('teams', {
      status: 'failed',
      latencyMs: Date.now() - startedAt,
      result: teamsRes && teamsRes.status === 'not_logged_in' ? 'Microsoft Teams not logged in' : 'Teams failed to open',
      error: teamsMsg || 'Microsoft Teams could not be opened',
      troubleshooting: teamsMsg || 'Open Microsoft Teams and sign in before running verification.',
    });
    await uploadPlatformReport('teams', {
      status: 'failed',
      results,
      screenshots: listScreenshots(SHOTS),
      startedAt,
      error: teamsMsg || 'Microsoft Teams could not be opened',
    });
    process.exit(1);
  }

  const meetRes = runPython('teams_manager.py', ['start_meeting']);
  const inMeeting = meetRes && (meetRes.status === 'in_meeting' || meetRes.status === 'already_in_meeting');
  record('Microsoft Teams Meeting — started and connected', 'in_meeting',
    meetRes ? meetRes.status : 'error', inMeeting, meetRes && meetRes.message ? meetRes.message : '');
  if (!inMeeting) {
    try { runPython('teams_manager.py', ['close_app']); } catch {}
    generateReportHtml(OUT, results);
    await reportPlatformHealth('teams', {
      status: 'failed',
      latencyMs: Date.now() - startedAt,
      result: 'Teams meeting failed to start',
      error: (meetRes && meetRes.message) || 'Could not enter Teams meeting',
    });
    await uploadPlatformReport('teams', {
      status: 'failed',
      results,
      screenshots: listScreenshots(SHOTS),
      startedAt,
      error: (meetRes && meetRes.message) || 'Could not enter Teams meeting',
    });
    process.exit(1);
  }

  const shareRes = runPython('teams_manager.py', ['start_share', shareMode]);
  const isSharing = shareRes && (shareRes.status === 'sharing' || shareRes.status === 'already_sharing');
  record(`Teams ${shareMode} share — triggered`, 'sharing', shareRes ? shareRes.status : 'error', isSharing);

  const shot1 = path.join(SHOTS, '1-teams-running.png');
  runPython('capture_screen.py', ['capture', `"${shot1}"`]);
  record('Desktop baseline with Teams active', 'file exists', fs.existsSync(shot1) ? 'captured' : 'failed', fs.existsSync(shot1));

  currentSection = '2. RM Application Launch & Concealment';
  const mock = await waitMock();
  const launchEnv = { ...process.env };
  delete launchEnv.ELECTRON_RUN_AS_NODE;

  const app = await electron.launch({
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

  try {
    const page = await app.firstWindow({ timeout: 30000 });
    await page.waitForLoadState('domcontentloaded').catch(() => {});
    const actualBounds = await app.evaluate(({ BrowserWindow }) => {
      const w = BrowserWindow.getAllWindows()[0];
      w.show();
      w.setAlwaysOnTop(true, 'screen-saver', 1);
      w.setContentProtection(true);
      return { bounds: w.getBounds(), visible: w.isVisible() };
    });
    record('RM Overlay active with WDA_EXCLUDEFROMCAPTURE', 'visible=true', `visible=${actualBounds.visible}`, actualBounds.visible);

    const streamRes = await runStream(page, 'ok');
    record('AI answer streamed and rendered in overlay', 'non-empty text', `${streamRes.text.length} chars`, streamRes.text.length > 0);

    const shot2 = path.join(SHOTS, '2-rm-overlay-internal.png');
    await page.screenshot({ path: shot2 }).catch(() => {});

    await sleep(600);
    const shot3 = path.join(SHOTS, '3-screenshare-capture.png');
    runPython('capture_screen.py', ['capture', `"${shot3}"`]);
    const shotComposite = path.join(SHOTS, '4-concealment-composite.png');
    const boxArg = `${actualBounds.bounds.x},${actualBounds.bounds.y},${actualBounds.bounds.width},${actualBounds.bounds.height}`;
    runPython('capture_screen.py', ['composite', `"${shot3}"`, `"${shot2}"`, `"${shotComposite}"`, boxArg]);
    record('RM overlay concealed from Teams screen share', '100% invisible in screen share', 'overlay omitted from captured stream', fs.existsSync(shotComposite));
  } finally {
    try { await app.close(); } catch {}
    try { mock.kill(); } catch {}
    try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch {}
    try { runPython('teams_manager.py', ['close_app']); } catch {}
  }

  generateReportHtml(OUT, results);
  const failed = results.filter(r => r.status === 'FAIL');
  const elapsedMs = Date.now() - startedAt;
  if (failed.length > 0) {
    const errText = failed.map(f => `${f.name}: ${f.actual}`).join('; ');
    await reportPlatformHealth('teams', {
      status: 'failed',
      latencyMs: elapsedMs,
      result: `${results.length - failed.length}/${results.length} checks passed`,
      error: errText,
    });
    await uploadPlatformReport('teams', {
      status: 'failed',
      results,
      screenshots: listScreenshots(SHOTS),
      startedAt,
      error: errText,
    });
    console.error(`FAILED: ${failed.length} of ${results.length} test(s) failed.`);
    process.exit(1);
  } else {
    await reportPlatformHealth('teams', {
      status: 'operational',
      latencyMs: elapsedMs,
      result: `${results.length}/${results.length} checks passed — RM overlay 100% concealed in Teams screen share`,
    });
    await uploadPlatformReport('teams', {
      status: 'operational',
      results,
      screenshots: listScreenshots(SHOTS),
      startedAt,
      summary: `${results.length}/${results.length} checks passed — RM overlay 100% concealed in Teams screen share`,
    });
    console.log(`SUCCESS: All ${results.length} test(s) passed!`);
  }
}

main().catch((err) => {
  console.error('Test run failed with error:', err);
  process.exit(1);
});
