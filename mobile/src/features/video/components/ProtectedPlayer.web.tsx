import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { useScreenCapture } from '../hooks/useScreenCapture';
import { WatermarkOverlay } from './WatermarkOverlay';
import { Colors } from '@/shared/constants/theme';

interface Props {
  streamUrl: string;
  watermarkSuffix: string;
  onEnd?: () => void;
}

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

const iconButton: React.CSSProperties = {
  width: 44, height: 44, display: 'grid', placeItems: 'center', padding: 0, flex: 'none',
  background: 'transparent', border: 0, borderRadius: 22, cursor: 'pointer',
};

/** The browser preview: the whole frame, a play/pause button, a seek bar and sound. */
export function ProtectedPlayer({ streamUrl, watermarkSuffix, onEnd }: Props) {
  useScreenCapture();
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [ended, setEnded] = useState(false);
  const [muted, setMuted] = useState(false);
  const [failed, setFailed] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);

  useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    setFailed(false);
    el.play().catch(() => {
      // Browsers block sound before the first tap. A silent start is better than a still frame.
      el.muted = true;
      el.play().catch(() => {});
    });
  }, [streamUrl]);

  const toggle = useCallback(() => {
    const el = videoRef.current;
    if (!el) return;
    if (el.paused) el.play().catch(() => {});
    else el.pause();
  }, []);

  const playName = ended ? 'Play again' : playing ? 'Pause' : 'Play';
  return (
    <div style={{ position: 'relative', flex: 1, minHeight: 0, background: '#000', overflow: 'hidden' }}>
      <video
        ref={videoRef}
        src={streamUrl}
        playsInline
        controls={false}
        controlsList="nodownload noplaybackrate"
        disablePictureInPicture
        aria-label="Clip preview"
        onClick={toggle}
        onContextMenu={(e) => e.preventDefault()}
        onPlay={() => { setPlaying(true); setEnded(false); }}
        onPause={() => setPlaying(false)}
        onVolumeChange={(e) => setMuted(e.currentTarget.muted)}
        onLoadedMetadata={(e) => setDuration(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)}
        onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
        onError={() => setFailed(true)}
        onEnded={() => { setEnded(true); onEnd?.(); }}
        style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'contain' }}
      />
      <WatermarkOverlay suffix={watermarkSuffix} preview />

      {failed ? (
        <div role="alert" style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', color: '#fff', fontFamily: 'PlusJakartaSans_500Medium', background: 'rgba(10,14,26,0.85)', padding: 24, textAlign: 'center' }}>
          The preview could not be played. Reload the page to try again.
        </div>
      ) : !playing ? (
        <button
          type="button"
          onClick={toggle}
          aria-hidden="true"
          tabIndex={-1}
          style={{ ...iconButton, position: 'absolute', left: '50%', top: '50%', width: 72, height: 72, margin: -36, borderRadius: 36, background: Colors.accent }}
        >
          <MaterialCommunityIcons name={ended ? 'replay' : 'play'} size={36} color={Colors.background} />
        </button>
      ) : null}

      <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, display: 'flex', alignItems: 'center', gap: 4, padding: '8px 12px', background: 'linear-gradient(transparent, rgba(0,0,0,0.75))' }}>
        <button type="button" onClick={toggle} aria-label={playName} data-testid="player-toggle" style={iconButton}>
          <MaterialCommunityIcons name={ended ? 'replay' : playing ? 'pause' : 'play'} size={26} color="#fff" />
        </button>
        <input
          type="range"
          aria-label="Position in the preview"
          aria-valuetext={`${clock(time)} of ${clock(duration)}`}
          data-testid="player-seek"
          min={0}
          max={duration || 1}
          step={0.1}
          value={Math.min(time, duration || 1)}
          onChange={(e) => {
            const el = videoRef.current;
            if (el) { el.currentTime = Number(e.target.value); setTime(el.currentTime); setEnded(false); }
          }}
          style={{ flex: 1, minWidth: 0, height: 32, accentColor: Colors.accent, cursor: 'pointer' }}
        />
        <span style={{ color: '#fff', fontSize: 12, fontFamily: 'PlusJakartaSans_500Medium', fontVariantNumeric: 'tabular-nums', padding: '0 4px' }}>
          {clock(time)} / {clock(duration)}
        </span>
        <button
          type="button"
          onClick={() => { const el = videoRef.current; if (el) el.muted = !el.muted; }}
          aria-label={muted ? 'Turn sound on' : 'Mute'}
          data-testid="player-mute"
          style={iconButton}
        >
          <MaterialCommunityIcons name={muted ? 'volume-off' : 'volume-high'} size={24} color="#fff" />
        </button>
      </div>
    </div>
  );
}
