import { create } from 'zustand';

/** The address typed on one sign-in screen, so the next one does not ask for it again. Kept in memory only, never in the URL. */
export const useAuthEmail = create<{ email: string; setEmail: (email: string) => void }>((set) => ({
  email: '',
  setEmail: (email) => set({ email }),
}));
