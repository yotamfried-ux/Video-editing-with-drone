/**
 * One design for every message. The plain text is the single source: blank lines separate paragraphs, and a line
 * "label: https://…" is a link. The first link becomes the button; what follows it is secondary. Everything is inline
 * and table-based, because mail clients drop stylesheets and modern layout.
 */
const NAVY = '#0A0E1A', INK = '#0F172A', MUTED = '#475569', LINE = '#E2E8F0', PAGE = '#F1F5F9', ACCENT = '#00E5FF', LINK = '#0E7490';
const FONT = "font-family:'Plus Jakarta Sans','Segoe UI',Roboto,Arial,Helvetica,sans-serif;";

export function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char] ?? char));
}

export function renderEmailHtml({ heading, text }: { heading: string; text: string }): string {
  const html: string[] = [];
  let button = false;
  const paragraph = (lines: string[]) => {
    if (!lines.length) return;
    const style = button ? `margin:0 0 12px;${FONT}font-size:14px;line-height:1.6;color:${MUTED};` : `margin:0 0 16px;${FONT}font-size:16px;line-height:1.6;color:${INK};`;
    html.push(`<p style="${style}">${lines.map(escapeHtml).join('<br>')}</p>`);
  };
  for (const block of text.trim().split(/\r?\n\s*\r?\n/)) {
    let lines: string[] = [];
    for (const line of block.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)) {
      const link = /^([^:]{2,60}): (https?:\/\/\S+)$/.exec(line);
      if (!link) { lines.push(line); continue; }
      paragraph(lines);
      lines = [];
      const label = escapeHtml(link[1]), url = escapeHtml(link[2]);
      if (button) {
        html.push(`<p style="margin:0 0 12px;${FONT}font-size:14px;line-height:1.6;"><a href="${url}" style="color:${LINK};font-weight:700;">${label}</a></p>`);
        continue;
      }
      button = true;
      html.push(`<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="margin:8px 0 14px;"><tr><td align="center" bgcolor="${ACCENT}" style="background:${ACCENT};border-radius:12px;"><a href="${url}" style="display:block;padding:15px 24px;${FONT}font-size:17px;line-height:1.3;font-weight:700;color:${NAVY};text-decoration:none;">${label}</a></td></tr></table>
<p style="margin:0 0 20px;${FONT}font-size:12px;line-height:1.5;color:${MUTED};">The button does not work? Copy this address into your browser:<br><a href="${url}" style="color:${MUTED};word-break:break-all;">${url}</a></p>`);
    }
    paragraph(lines);
  }
  const preview = escapeHtml(text.trim().split(/\r?\n/).filter((l) => l.trim() && !/https?:/.test(l)).slice(0, 2).join(' ').slice(0, 140));
  return `<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light"><title>${escapeHtml(heading)}</title></head>
<body style="margin:0;padding:0;background:${PAGE};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">${preview}</div>
<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" bgcolor="${PAGE}" style="background:${PAGE};"><tr><td align="center" style="padding:24px 12px;">
<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" bgcolor="#FFFFFF" style="max-width:520px;background:#FFFFFF;border:1px solid ${LINE};border-radius:16px;overflow:hidden;">
<tr><td bgcolor="${NAVY}" style="background:${NAVY};border-bottom:4px solid ${ACCENT};padding:22px 28px;${FONT}font-size:22px;line-height:1.3;font-weight:800;color:#FFFFFF;">Sport<span style="color:${ACCENT};">Reel</span></td></tr>
<tr><td style="padding:28px 28px 12px;">
<h1 style="margin:0 0 14px;${FONT}font-size:24px;line-height:1.3;font-weight:800;color:${INK};">${escapeHtml(heading)}</h1>
${html.join('\n')}
</td></tr>
<tr><td style="padding:16px 28px 22px;border-top:1px solid ${LINE};${FONT}font-size:12px;line-height:1.6;color:${MUTED};">SportReel · your clips from the water<br>This message was sent automatically. For help, open Support in the app.</td></tr>
</table>
</td></tr></table>
</body>
</html>`;
}
