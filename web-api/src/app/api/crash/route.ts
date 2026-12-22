import { NextRequest, NextResponse } from 'next/server';
import { enforceRateLimit } from '@/lib/ratelimit';

// POST /api/crash: error reports from the web app. No auth, because a crashing page has no session; rate-limited.
export async function POST(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'crash', 20, 60);
  if (limited) return limited;

  const raw = (await req.text()).slice(0, 50_000);
  if (!raw.trim()) return NextResponse.json({ error: 'Empty report' }, { status: 400 });

  try {
    const r = JSON.parse(raw);
    const ts = r.timestamp ?? new Date().toISOString();
    const msg = r.error?.message?.slice(0, 200) ?? '(no message)';
    // Exception type first so it's visible even in truncated log views
    console.error(`[JS-CRASH] ${r.type} | ${msg}`);
    console.error(
      `[CRASH-META] ts=${ts} platform=${r.device?.platform} os=${r.device?.osVersion} ` +
      `app=${r.device?.appVersion} build=${r.device?.buildNumber} ` +
      `user=${r.user?.userId ?? 'anon'} screen=${r.screen?.screen ?? '?'} ` +
      `action=${r.action?.action ?? '?'} network=${r.appState?.network ?? '?'}`
    );
    if (r.error?.stack) {
      const lines: string[] = r.error.stack.split('\n');
      for (let i = 0; i < lines.length; i += 15) {
        const chunk = lines.slice(i, i + 15).join('\n');
        if (chunk.trim()) console.error(`[JS-STACK+${i}]\n${chunk}`);
      }
    }
  } catch {
    console.error(`[JS-CRASH] parse-failed | ${new Date().toISOString()}`);
  }

  return NextResponse.json({ ok: true });
}
