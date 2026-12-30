const SHORT_ID_CHARS = 8;

/**
 * Fingerprints, corpus hashes and golden versions are long hashes on a live stack (golden versions
 * are 64 chars, not "v1"), so the eval screens show their first 8 chars. Short values pass through.
 */
export function shortId(value: string): string {
  return value.slice(0, SHORT_ID_CHARS);
}
