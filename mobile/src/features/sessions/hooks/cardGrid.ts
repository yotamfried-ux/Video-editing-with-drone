import { ContentWidth, Spacing, WIDE_BREAKPOINT } from '@/shared/constants/theme';
import { NAV_RAIL_WIDTH } from '@/shared/constants/layout';

export const GRID_GAP = 12;
const TARGET_CARD = 210;

/** Two cards on a phone; on wider windows as many as fit at about 210 points each. */
export function cardWidth(available: number): number {
  const columns = Math.max(2, Math.floor((available + GRID_GAP) / (TARGET_CARD + GRID_GAP)));
  return Math.floor((available - GRID_GAP * (columns - 1)) / columns);
}

export function gridCardWidth(windowWidth: number): number {
  const beside = windowWidth >= WIDE_BREAKPOINT ? NAV_RAIL_WIDTH : 0;
  return cardWidth(Math.min(windowWidth - beside, ContentWidth.grid) - Spacing.md * 2);
}
