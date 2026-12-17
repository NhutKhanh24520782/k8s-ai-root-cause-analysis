const http = require('http');

let requests = 0;
let failures = 0;
const leakedBuffers = [];
const MAX_LEAK_MB = 160;

function recordCharge(success) {
  requests += 1;
  if (!success) {
    failures += 1;
  }
}

function maybeInjectCpuStress() {
  if (process.env.SIMULATE_CPU_STRESS !== 'true') {
    return;
  }

  const durationMs = Number(process.env.CPU_STRESS_MS || 3000);
  if (!Number.isInteger(durationMs) || durationMs < 1 || durationMs > 10000) {
    throw new Error('CPU_STRESS_MS must be between 1 and 10000');
  }

  const deadline = Date.now() + durationMs;
  while (Date.now() < deadline) {
    Math.sqrt(Math.random());
  }
}

function maybeInjectMemoryLeak() {
  if (process.env.SIMULATE_MEMORY_LEAK !== 'true') {
    return;
  }

  const rateMb = Number(process.env.MEMORY_LEAK_RATE_MB || 5);
  if (!Number.isInteger(rateMb) || rateMb < 1 || rateMb > 20) {
    throw new Error('MEMORY_LEAK_RATE_MB must be between 1 and 20');
  }

  const retainedMb = leakedBuffers.length * rateMb;
  const allocationMb = Math.min(rateMb, MAX_LEAK_MB - retainedMb);
  if (allocationMb > 0) {
    leakedBuffers.push(Buffer.alloc(allocationMb * 1024 * 1024, 1));
  }
}

function escapeLabel(value) {
  return String(value).replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\n/g, '\\n');
}

function renderMetrics(namespace = process.env.POD_NAMESPACE || 'unknown') {
  const labels = `namespace="${escapeLabel(namespace)}",service="paymentservice"`;
  return [
    '# HELP payment_requests_total Total payment charge requests.',
    '# TYPE payment_requests_total counter',
    `payment_requests_total{${labels}} ${requests}`,
    '# HELP payment_failures_total Failed payment charge requests.',
    '# TYPE payment_failures_total counter',
    `payment_failures_total{${labels}} ${failures}`,
    '',
  ].join('\n');
}

function startMetricsServer(port = Number(process.env.METRICS_PORT || 9464)) {
  const server = http.createServer((request, response) => {
    if (request.url !== '/metrics') {
      response.writeHead(404);
      response.end();
      return;
    }

    response.writeHead(200, { 'Content-Type': 'text/plain; version=0.0.4; charset=utf-8' });
    response.end(renderMetrics());
  });

  server.listen(port, '0.0.0.0', () => {
    console.log(`Payment metrics server listening on port ${port}`);
  });

  server.on('error', (error) => {
    console.error(`Payment metrics server failed: ${error.message}`);
    process.exitCode = 1;
  });
  return server;
}

module.exports = {
  maybeInjectCpuStress,
  maybeInjectMemoryLeak,
  recordCharge,
  renderMetrics,
  startMetricsServer,
};
