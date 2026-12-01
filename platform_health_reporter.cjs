// Reports automated platform verification results to the RM Backend:
//   PUT /api/platform-health/{platform_id}    summary row shown on the user dashboard
//   PUT /api/platform-reports/{platform_id}   full report of the latest run (steps, error, screenshots)
//                                             shown to admins in Admin > Platform Tests
// Authenticated via X-Automation-Key: <PLATFORM_HEALTH_AUTOMATION_KEY>

const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const https = require('https');

// Must match the backend limits in Sutra-AI-APP/backend/app/api/platform_reports.py.
const MAX_SCREENSHOTS = 12;
const MAX_SCREENSHOT_BYTES = 4 * 1024 * 1024;
const MAX_TOTAL_SCREENSHOT_BYTES = 20 * 1024 * 1024;
const IMAGE_EXT = /\.(png|jpe?g|webp)$/i;

function backendConfig() {
  const baseUrl = (process.env.PLATFORM_HEALTH_URL || '').trim().replace(/\/+$/, '');
  const apiKey = (process.env.PLATFORM_HEALTH_AUTOMATION_KEY || '').trim();
  return baseUrl && apiKey ? { baseUrl, apiKey } : null;
}

function putJson(endpoint, apiKey, payloadObj, timeoutMs) {
  const payload = JSON.stringify(payloadObj);
  return new Promise((resolve) => {
    try {
      const u = new URL(endpoint);
      const lib = u.protocol === 'https:' ? https : http;
      const req = lib.request({
        hostname: u.hostname,
        port: u.port || (u.protocol === 'https:' ? 443 : 80),
        path: u.pathname + u.search,
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(payload),
          'X-Automation-Key': apiKey,
        },
        timeout: timeoutMs,
      }, (res) => {
        let body = '';
        res.on('data', (c) => { body += c; });
        res.on('end', () => resolve({ ok: res.statusCode >= 200 && res.statusCode < 300, statusCode: res.statusCode, body }));
      });
      req.on('error', (err) => resolve({ ok: false, error: err.message }));
      req.on('timeout', () => { req.destroy(); resolve({ ok: false, error: 'timeout' }); });
      req.write(payload);
      req.end();
    } catch (e) {
      resolve({ ok: false, error: `Invalid URL '${endpoint}': ${e.message}` });
    }
  });
}

const clip = (v, n) => (v == null || v === '' ? undefined : String(v).slice(0, n));

async function reportPlatformHealth(platformId, { status, result, latencyMs, error, troubleshooting }) {
  const cfg = backendConfig();
  if (!cfg) {
    console.log(`[PLATFORM-HEALTH] Skipped reporting '${platformId}' (PLATFORM_HEALTH_URL or PLATFORM_HEALTH_AUTOMATION_KEY not set).`);
    return { skipped: true };
  }
  const endpoint = `${cfg.baseUrl}/api/platform-health/${encodeURIComponent(platformId)}`;
  const res = await putJson(endpoint, cfg.apiKey, {
    status,
    checkedAt: status === 'testing' ? undefined : new Date().toISOString(),
    result: clip(result, 1000),
    latencyMs: typeof latencyMs === 'number' ? Math.max(0, Math.min(600000, Math.round(latencyMs))) : undefined,
    error: clip(error, 1000),
    troubleshooting: clip(troubleshooting, 1000),
  }, 10000);
  if (res.ok) console.log(`[PLATFORM-HEALTH] Reported '${platformId}' -> ${status} (HTTP ${res.statusCode})`);
  else console.warn(`[PLATFORM-HEALTH] Failed to report '${platformId}': ${res.error || `HTTP ${res.statusCode} ${res.body}`}`);
  return res;
}

/** "3-zoom-top-panel-preview.png" -> "Zoom top panel preview" */
function captionFromFile(file) {
  const base = path.basename(file).replace(IMAGE_EXT, '').replace(/^\d+[-_]/, '').replace(/[-_]+/g, ' ').trim();
  return base ? base[0].toUpperCase() + base.slice(1) : path.basename(file);
}

/** Image files in a directory, sorted by name, optionally filtered. */
function listScreenshots(dir, filter) {
  try {
    return fs.readdirSync(dir)
      .filter((f) => IMAGE_EXT.test(f) && (!filter || filter(f)))
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
      .map((f) => path.join(dir, f));
  } catch {
    return [];
  }
}

/**
 * Uploads the full report of this run for one platform. It replaces the platform's previous
 * report on the backend, so admins always see the latest run, whether it passed, failed or aborted.
 *
 * @param {string} platformId  e.g. 'zoom', 'google-meet', 'hackerrank'
 * @param {object} run
 * @param {'operational'|'warning'|'failed'} [run.status]  defaults to failed if error or any FAIL step
 * @param {Array}  run.results       record() rows: { section, name, expected, actual, status: PASS|FAIL, details }
 * @param {Array<string|{path:string,caption?:string}>} [run.screenshots]  image files to attach
 * @param {number} [run.startedAt]   Date.now() at the start of the run
 * @param {string} [run.summary]
 * @param {string} [run.error]       fatal error / abort reason, if any
 */
async function uploadPlatformReport(platformId, { status, results = [], screenshots = [], startedAt, summary, error }) {
  const cfg = backendConfig();
  if (!cfg) {
    console.log(`[PLATFORM-REPORT] Skipped uploading '${platformId}' report (PLATFORM_HEALTH_URL or PLATFORM_HEALTH_AUTOMATION_KEY not set).`);
    return { skipped: true };
  }

  const failedSteps = results.filter((r) => r.status === 'FAIL');
  const finalStatus = status || (error || failedSteps.length ? 'failed' : 'operational');
  const finishedAt = Date.now();

  const shots = [];
  let total = 0;
  for (const s of screenshots.slice(0, MAX_SCREENSHOTS)) {
    const file = typeof s === 'string' ? s : s.path;
    let data;
    try { data = fs.readFileSync(file); } catch { continue; } // never captured (e.g. run aborted first)
    if (!data.length) continue;
    if (data.length > MAX_SCREENSHOT_BYTES || total + data.length > MAX_TOTAL_SCREENSHOT_BYTES) {
      console.warn(`[PLATFORM-REPORT] Skipping screenshot '${path.basename(file)}' (${Math.round(data.length / 1024)} KB): over size limit.`);
      continue;
    }
    total += data.length;
    shots.push({
      name: path.basename(file),
      caption: clip((typeof s === 'object' && s.caption) || captionFromFile(file), 500),
      data: data.toString('base64'),
    });
  }

  const payload = {
    status: finalStatus,
    startedAt: startedAt ? new Date(startedAt).toISOString() : undefined,
    finishedAt: new Date(finishedAt).toISOString(),
    durationMs: startedAt ? Math.max(0, finishedAt - startedAt) : undefined,
    summary: clip(summary || `${results.length - failedSteps.length}/${results.length} checks passed`, 4000),
    error: clip(error || (failedSteps.length ? failedSteps.map((f) => `${f.name}: ${f.actual}`).join('; ') : undefined), 4000),
    host: clip(os.hostname(), 255),
    steps: results.slice(0, 200).map((r) => ({
      section: clip(r.section, 200),
      name: clip(r.name, 1000) || 'Unnamed step',
      expected: clip(r.expected, 1000),
      actual: clip(r.actual, 1000),
      status: r.status === 'PASS' || r.status === 'FAIL' || r.status === 'SKIP' ? r.status : 'FAIL',
      details: clip(r.details, 1000),
    })),
    screenshots: shots,
  };

  const endpoint = `${cfg.baseUrl}/api/platform-reports/${encodeURIComponent(platformId)}`;
  const res = await putJson(endpoint, cfg.apiKey, payload, 60000);
  if (res.ok) console.log(`[PLATFORM-REPORT] Uploaded '${platformId}' report -> ${finalStatus} (${payload.steps.length} steps, ${shots.length} screenshots)`);
  else console.warn(`[PLATFORM-REPORT] Failed to upload '${platformId}' report: ${res.error || `HTTP ${res.statusCode} ${res.body}`}`);
  return res;
}

/** Thrown to stop a run early (meeting didn't start, share failed…). Lets `finally` cleanup run. */
class RunAborted extends Error {}

/**
 * Final reporting for a run that aborted or crashed: marks the platform failed on the dashboard
 * and uploads the partial report (steps so far + whatever screenshots were captured).
 */
async function publishFailedRun(platformId, { err, results = [], screenshots = [], startedAt }) {
  const reason = err instanceof RunAborted
    ? `Run aborted: ${err.message}`
    : `Run crashed: ${(err && err.message) || String(err)}`;
  const passed = results.filter((r) => r.status === 'PASS').length;
  await reportPlatformHealth(platformId, {
    status: 'failed',
    latencyMs: startedAt ? Date.now() - startedAt : undefined,
    result: `Stopped after ${passed}/${results.length} checks passed`,
    error: reason,
  });
  await uploadPlatformReport(platformId, {
    status: 'failed', results, screenshots, startedAt, error: reason,
    summary: `Stopped after ${passed}/${results.length} checks passed`,
  });
}

module.exports = { reportPlatformHealth, uploadPlatformReport, listScreenshots, RunAborted, publishFailedRun };
