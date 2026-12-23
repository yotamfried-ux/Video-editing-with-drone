import { useCallback, useEffect, useState } from 'react';
import { operatorFetch } from '../lib/operatorApi';
import type { OperatorAnalyticsSummary } from '@/features/operator/types/contracts';

export function useOperatorAnalytics() {
  const [data, setData] = useState<OperatorAnalyticsSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await operatorFetch<OperatorAnalyticsSummary>('/api/analytics'));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load analytics');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  return { data, error, loading, refresh: load };
}
