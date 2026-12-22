export const Colors = {
  background: '#0A0E1A',
  accent: '#00E5FF',
  card: '#1E293B',
  cardBorder: '#2D3F55',
  textPrimary: '#FFFFFF',
  textSecondary: '#94A3B8',
  danger: '#EF4444',
  success: '#22C55E',
  overlay: 'rgba(10,14,26,0.85)',
} as const;

export const Spacing = {
  xs: 4, sm: 8, md: 16, lg: 24, xl: 32, xxl: 48,
} as const;

/** Maximum content width per kind of screen, for tablets and desktop browsers. */
export const ContentWidth = {
  form: 480, page: 720, operator: 1120, grid: 1280,
} as const;

/** From this window width a screen may use side-by-side layouts. */
export const WIDE_BREAKPOINT = 900;

export const Radius = {
  sm: 8, md: 12, lg: 16, xl: 24, full: 9999,
} as const;
