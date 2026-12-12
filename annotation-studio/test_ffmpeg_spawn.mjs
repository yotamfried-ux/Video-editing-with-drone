
import { spawnSync } from 'node:child_process';

const r = spawnSync('ffmpeg', ['-version'], { encoding: 'utf8' });
console.log('status:', r.status);
console.log('error:', r.error);
console.log('stdout:', r.stdout ? r.stdout.split('\n')[0] : null);
