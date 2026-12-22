import { GRID_GAP, cardWidth } from './cardGrid';

describe('cardWidth', () => {
  it('shows two cards on a phone', () => {
    expect(cardWidth(358)).toBe(173);
  });

  it.each([320, 390, 768, 1024, 1248])('never overflows a row of %i points', (available) => {
    const w = cardWidth(available);
    const columns = Math.floor((available + GRID_GAP) / (w + GRID_GAP));
    expect(columns).toBeGreaterThanOrEqual(2);
    expect(columns * w + (columns - 1) * GRID_GAP).toBeLessThanOrEqual(available);
  });
});
