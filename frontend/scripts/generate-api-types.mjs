import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = path.dirname(fileURLToPath(import.meta.url));
const input = process.env.TRACEPOINT_OPENAPI_FILE || process.env.TRACEPOINT_OPENAPI_URL || 'http://127.0.0.1:8000/openapi.json';
const bin = process.platform === 'win32' ? 'openapi-typescript.cmd' : 'openapi-typescript';
const result = spawnSync(bin, [input, '-o', path.join(root, '..', 'types', 'openapi.d.ts')], {
  cwd: path.join(root, '..'), stdio: 'inherit', shell: process.platform === 'win32'
});
if (result.error) throw result.error;
process.exit(result.status ?? 1);
