"use client";

import { AuthProvider } from "@/lib/auth";
import { ThemeProvider } from "next-themes";
import { useHydrated } from "@/lib/useHydrated";

export function Providers({ children }: { children: React.ReactNode }) {
  const mounted = useHydrated();

  if (!mounted) {
    return <AuthProvider>{children}</AuthProvider>;
  }

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <AuthProvider>{children}</AuthProvider>
    </ThemeProvider>
  );
}
