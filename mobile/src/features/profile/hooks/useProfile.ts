import { useState, useEffect } from 'react';
import { authedFetch } from '@/shared/lib/authedFetch';
import { sessionClient } from '@/shared/lib/session';

interface Profile {
  id: string;
  name: string | null;
  email: string;
  push_token: string | null;
}

export function useProfile() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      const {
        data: { user },
      } = await sessionClient.auth.getUser();
      if (!user) {
        setLoading(false);
        return;
      }
      try {
        const res = await authedFetch<{ data: Profile | null }>('/api/me/profile');
        setProfile(res.data ?? null);
      } catch {
        setProfile(null);
      }
      setLoading(false);
    };
    load();
  }, []);

  /** Returns false when the name was not saved, so the screen can say so. */
  const updateName = async (name: string): Promise<boolean> => {
    const {
      data: { user },
    } = await sessionClient.auth.getUser();
    if (!user) return false;
    try {
      const res = await authedFetch<{ data: Profile | null }>('/api/me/profile', {
        method: 'PUT',
        body: JSON.stringify({ name: name.trim() }),
      });
      if (res.data) {
        setProfile(res.data);
      } else {
        setProfile((prev) => (prev ? { ...prev, name } : prev));
      }
      return true;
    } catch {
      return false;
    }
  };

  return { profile, loading, updateName };
}
