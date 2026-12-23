import { create } from 'zustand';
import { sessionClient, type Session, type User } from '../lib/session';

interface AuthState {
  session: Session | null;
  user: User | null;
  loading: boolean;
  setSession: (s: Session | null) => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  session: null,
  user: null,
  loading: true,
  setSession: (session) => set({ session, user: session?.user ?? null, loading: false }),
}));

export function useAuth() {
  return useAuthStore();
}
