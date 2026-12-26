import { useQueryClient } from "@tanstack/react-query";
import React, { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";

import type { SignupAcknowledgments } from "@/api/types";
import { deleteAccount as deleteAccountApi, login, logout as logoutApi, signup } from "@/api/auth-api";
import { logger } from "@/utils/logger";

import { setSessionInvalidListener, settlePendingRefresh, tokenStorage } from "./auth-client-singleton";
import { restoreSession, type SessionState } from "./restore-session";

type SessionContextValue = {
  state: SessionState;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string, acknowledgments?: SignupAcknowledgments) => Promise<void>;
  signOut: () => Promise<void>;
  deleteAccount: () => Promise<void>;
  getSessionRevision: () => number;
  endErasedSession: (revision: number) => Promise<void>;
};

const SessionContext = createContext<SessionContextValue | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<SessionState>({ status: "UNKNOWN" });
  const revision = useRef(0);
  const erasureCleanupActive = useRef(false);
  // Created once in app/_layout.tsx via useState(() => ...), so this
  // identity is stable for the component tree's lifetime -- safe to
  // depend on without re-running restoreSession() on every render.
  const queryClient = useQueryClient();

  useEffect(() => {
    let cancelled = false;
    restoreSession(tokenStorage)
      .then((next) => {
        if (!cancelled) setState(next);
      })
      .catch((err) => {
        logger.error("session restoration crashed; defaulting to signed out", err);
        if (!cancelled) setState({ status: "SIGNED_OUT" });
      });

    setSessionInvalidListener(async () => {
      // The erasure cleanup owns the signed-out transition while it drains
      // any pre-erasure refresh. Do not open sign-in during that cleanup.
      if (erasureCleanupActive.current) return;
      revision.current += 1;
      await queryClient.clear();
      setState({ status: "SIGNED_OUT" });
    });

    return () => {
      cancelled = true;
      setSessionInvalidListener(null);
    };
  }, [queryClient]);

  const value = useMemo<SessionContextValue>(
    () => ({
      state,
      getSessionRevision: () => revision.current,
      async signIn(email, password) {
        revision.current += 1;
        const tokens = await login({ email, password });
        await tokenStorage.setTokenPair(tokens);
        setState({ status: "AUTHENTICATED" });
      },
      async signUp(email, password, acknowledgments) {
        revision.current += 1;
        await signup({ email, password, ...acknowledgments });
        const tokens = await login({ email, password });
        await tokenStorage.setTokenPair(tokens);
        setState({ status: "AUTHENTICATED" });
      },
      async signOut() {
        revision.current += 1;
        const refreshToken = await tokenStorage.getRefreshToken();
        if (refreshToken) {
          try {
            await logoutApi({ refresh_token: refreshToken });
          } catch (err) {
            // Best-effort server-side revocation -- the local session
            // ends regardless (below), so a network error here must
            // never block sign-out.
            logger.warn("server-side logout call failed; ending session locally anyway", err);
          }
        }
        await tokenStorage.clear();
        await queryClient.clear();
        setState({ status: "SIGNED_OUT" });
      },
      // The backend has already revoked this account and its sessions.
      // Do not try to authenticate again or call the legacy DELETE /me.
      async endErasedSession(expectedRevision) {
        // The original screen might have been left while the request ran.
        // Never clear an unrelated account's newer local session.
        if (revision.current !== expectedRevision) return;
        revision.current += 1;
        erasureCleanupActive.current = true;
        setState({ status: "UNKNOWN" });
        try {
          await queryClient.cancelQueries();
          await settlePendingRefresh();
          await tokenStorage.clear();
        } catch {
          // Native storage failure cannot make a revoked account valid.
          logger.warn("Local credentials could not be cleared after confirmed erasure");
        } finally {
          queryClient.clear();
          erasureCleanupActive.current = false;
          setState({ status: "SIGNED_OUT" });
        }
      },
      async deleteAccount() {
        revision.current += 1;
        await deleteAccountApi();
        await tokenStorage.clear();
        await queryClient.clear();
        setState({ status: "SIGNED_OUT" });
      },
    }),
    [state, queryClient],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) {
    throw new Error("useSession() must be used within a SessionProvider");
  }
  return ctx;
}
