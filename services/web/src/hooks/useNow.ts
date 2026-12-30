import { useEffect, useState } from "react";

/** Date.now(), refreshed every tickMs while enabled. Relative times render from it (spec A9). */
export function useNow(tickMs: number, enabled = true): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) {
      return;
    }
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), tickMs);
    return () => clearInterval(id);
  }, [tickMs, enabled]);
  return now;
}
