export async function openCheckoutUrl(url: string): Promise<void> {
  if (typeof window !== 'undefined') {
    // Same-tab navigation avoids mobile/Safari popup blockers after async checkout session creation.
    window.location.assign(url);
  }
}

export async function openDownloadUrl(url: string): Promise<void> {
  if (typeof window !== 'undefined') {
    // The server signs the link as an attachment, so the browser saves the file and stays on this page.
    window.location.assign(url);
  }
}

export async function openExternalUrl(url: string): Promise<void> {
  if (typeof window !== 'undefined') {
    window.open(url, '_blank', 'noopener,noreferrer');
  }
}

export async function shareWhatsAppMessage(encodedMsg: string): Promise<void> {
  if (typeof window !== 'undefined') {
    window.open(`https://wa.me/?text=${encodedMsg}`, '_blank', 'noopener,noreferrer');
  }
}
