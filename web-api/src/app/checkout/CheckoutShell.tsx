import type { ReactNode } from 'react';

const css = `
  body { margin: 0; background: #0A0E1A; }
  .shell { min-height: 100vh; min-height: 100dvh; box-sizing: border-box; display: grid; place-items: center; padding: 24px;
    background: #0A0E1A; color: #fff; font-family: 'Plus Jakarta Sans', system-ui, -apple-system, 'Segoe UI', sans-serif; line-height: 1.5; }
  .shell-card { width: 100%; max-width: 440px; box-sizing: border-box; padding: 32px 24px; text-align: center;
    background: #1E293B; border: 1px solid #2D3F55; border-radius: 16px; }
  .shell-card h1 { font-size: 24px; line-height: 1.3; margin: 16px 0 8px; }
  .shell-card p { color: #B6C2D3; margin: 0 0 24px; }
  .shell-icon { width: 64px; height: 64px; border-radius: 50%; margin: 0 auto; display: grid; place-items: center; background: #0A0E1A; }
  .shell-actions { display: grid; gap: 12px; }
  .shell-actions a, .shell-actions button { display: flex; align-items: center; justify-content: center; min-height: 52px; padding: 0 16px;
    border-radius: 16px; font: inherit; font-weight: 600; text-decoration: none; cursor: pointer; }
  .shell-actions .primary { background: #00E5FF; color: #0A0E1A; border: 0; }
  .shell-actions .secondary { background: transparent; color: #fff; border: 1px solid #4A6080; }
  .shell-actions :focus-visible { outline: 3px solid #fff; outline-offset: 2px; }
  .spin { animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation-duration: 6s; } }
`;

const ICONS = {
  wait: { color: '#00E5FF', path: 'M12 3a9 9 0 1 0 9 9' },
  ok: { color: '#22C55E', path: 'M5 12.5l4.5 4.5L19 7.5' },
  info: { color: '#94A3B8', path: 'M12 8v5M12 16.5v.01' },
  error: { color: '#F87171', path: 'M7 7l10 10M17 7L7 17' },
} as const;

export type ShellIcon = keyof typeof ICONS;

export function CheckoutShell({ icon, title, children, actions }: {
  icon: ShellIcon; title: string; children: ReactNode; actions: ReactNode;
}) {
  const { color, path } = ICONS[icon];
  return (
    <main className="shell">
      <style>{css}</style>
      <div className="shell-card">
        <div className="shell-icon" aria-hidden="true">
          <svg className={icon === 'wait' ? 'spin' : undefined} width="32" height="32" viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><path d={path} /></svg>
        </div>
        <div role="status" aria-live="polite">
          <h1>{title}</h1>
          <p>{children}</p>
        </div>
        <div className="shell-actions">{actions}</div>
      </div>
    </main>
  );
}
