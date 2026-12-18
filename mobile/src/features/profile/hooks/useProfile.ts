import { useState, useEffect } from 'react';
import { authedFetch } from '@/shared/lib/authedFetch';
import { supabase } from '@/shared/lib/supabase';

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
      } = await supabase.auth.getUser();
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

  const updateName = async (name: string) => {
    const {
      data: { user },
    } = await supabase.auth.getUser();
    if (!user) return;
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
    } catch {
      // Keep existing state when the update fails.
    }
  };

  return { profile, loading, updateName };
}
