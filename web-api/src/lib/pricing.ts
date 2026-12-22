import { supabaseAdmin } from './supabase-admin';

/** Lowest amount (agorot) the payment page accepts: Stripe's minimum charge for ILS. */
export const MIN_PRICE_AGOROT = 200;

export class PriceNotConfiguredError extends Error {}

/** Price in agorot for a sport, or the 'default' row. The one place the shown and the charged price come from. */
export async function priceForSport(sport: string | null): Promise<number> {
  const normalized = (sport || 'default').toLowerCase();
  const { data, error } = await supabaseAdmin
    .from('pricing')
    .select('sport, price_ils')
    .in('sport', [normalized, 'default'])
    .returns<{ sport: string; price_ils: number }[]>();

  if (error) throw new Error(error.message);
  const exact = data?.find((row) => row.sport === normalized);
  const fallback = data?.find((row) => row.sport === 'default');
  const amount = exact?.price_ils ?? fallback?.price_ils;
  if (typeof amount !== 'number' || !Number.isInteger(amount) || amount < MIN_PRICE_AGOROT) {
    throw new PriceNotConfiguredError(`No valid price configured for ${normalized}: ${String(amount)}`);
  }
  return amount;
}
