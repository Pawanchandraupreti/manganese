import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import type { User } from "../api/types";

type Theme = "light" | "dark";

interface AuthState {
  token: string | null;
  user: User | null;
  ready: boolean;
  theme: Theme;
  setSession: (token: string, user: User) => void;
  setUser: (user: User) => void;
  clearSession: () => void;
  setReady: (ready: boolean) => void;
  setTheme: (theme: Theme) => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      user: null,
      ready: false,
      theme: "light",
      setSession: (token, user) => set({ token, user, ready: true }),
      setUser: (user) => set({ user }),
      clearSession: () => set({ token: null, user: null, ready: true }),
      setReady: (ready) => set({ ready }),
      setTheme: (theme) => set({ theme }),
    }),
    {
      name: "manganese-intelligence-session",
      storage: createJSONStorage(() => localStorage),
      partialize: (state) => ({ token: state.token, theme: state.theme }),
      version: 1,
    },
  ),
);
