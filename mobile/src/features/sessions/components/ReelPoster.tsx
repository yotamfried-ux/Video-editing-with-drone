import React, { useEffect, useRef, useState } from 'react';

/**
 * A still frame of the watermarked preview. Nothing is fetched until the card is close to the screen, and
 * then only the header and the frame. If the browser cannot show it, the icon behind it stays visible.
 */
export function ReelPoster({ uri }: { uri: string }) {
  const ref = useRef<HTMLVideoElement | null>(null);
  const [near, setNear] = useState(false);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === 'undefined') { setNear(true); return; }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) { setNear(true); observer.disconnect(); }
    }, { rootMargin: '200px' });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <video
      ref={ref}
      src={near ? `${uri}#t=1` : undefined}
      preload="metadata"
      muted
      playsInline
      tabIndex={-1}
      aria-hidden="true"
      onLoadedData={() => setReady(true)}
      style={{
        position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover',
        opacity: ready ? 1 : 0, transition: 'opacity 200ms', pointerEvents: 'none',
      }}
    />
  );
}
