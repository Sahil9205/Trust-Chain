"use client";

import type { ReactNode } from "react";
import { SWRConfig } from "swr";

import { Shell } from "./Shell";

export function Providers({ children }: { children: ReactNode }) {
  return (
    <SWRConfig value={{ revalidateOnFocus: false, shouldRetryOnError: false }}>
      <Shell>{children}</Shell>
    </SWRConfig>
  );
}
