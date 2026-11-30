// Reports automated platform verification results to the RM Backend:
// PUT /api/platform-health/{platform_id}
// Authenticated via X-Automation-Key: <PLATFORM_HEALTH_AUTOMATION_KEY>

const http = require('http');
const https = require('https');

async function reportPlatformHealth(platformId, { status, result, latencyMs, error, troubleshooting }) {
  const baseUrl = (process.env.PLATFORM_HEALTH_URL || '').trim().replace(/\/+$/, '');
  const apiKey = (process.env.PLATFORM_HEALTH_AUTOMATION_KEY || '').trim();

  if (!baseUrl || !apiKey) {
    console.log(`[PLATFORM-HEALTH] Skipped reporting '${platformId}' (PLATFORM_HEALTH_URL or PLATFORM_HEALTH_AUTOMATION_KEY not set).`);
    return { skipped: true };
  }

  const endpoint = `${baseUrl}/api/platform-health/${encodeURIComponent(platformId)}`;
  const payload = JSON.stringify({
    status,
    checkedAt: status === 'testing' ? undefined : new Date().toISOString(),
    result: result ? String(result).slice(0, 1000) : undefined,
    latencyMs: typeof latencyMs === 'number' ? Math.max(0, Math.min(600000, Math.round(latencyMs))) : undefined,
    error: error ? String(error).slice(0, 1000) : undefined,
    troubleshooting: troubleshooting ? String(troubleshooting).slice(0, 1000) : undefined,
  });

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
        timeout: 10000,
      }, (res) => {
        let body = '';
        res.on('data', (c) => { body += c; });
        res.on('end', () => {
          if (res.statusCode >= 200 && res.statusCode < 300) {
            console.log(`[PLATFORM-HEALTH] Reported '${platformId}' -> ${status} (HTTP ${res.statusCode})`);
            resolve({ ok: true, statusCode: res.statusCode, body });
          } else {
            console.warn(`[PLATFORM-HEALTH] Failed to report '${platformId}' (HTTP ${res.statusCode}): ${body}`);
            resolve({ ok: false, statusCode: res.statusCode, body });
          }
        });
      });
      req.on('error', (err) => {
        console.warn(`[PLATFORM-HEALTH] Request error for '${platformId}': ${err.message}`);
        resolve({ ok: false, error: err.message });
      });
      req.on('timeout', () => {
        req.destroy();
        console.warn(`[PLATFORM-HEALTH] Request timed out for '${platformId}'`);
        resolve({ ok: false, error: 'timeout' });
      });
      req.write(payload);
      req.end();
    } catch (e) {
      console.warn(`[PLATFORM-HEALTH] Invalid URL '${endpoint}': ${e.message}`);
      resolve({ ok: false, error: e.message });
    }
  });
}

module.exports = { reportPlatformHealth };
