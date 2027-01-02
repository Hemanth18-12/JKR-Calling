export class AuthTimeoutError extends Error {
  constructor() {
    super("Sign-in timed out. Check your connection and try again.");
    this.name = "AuthTimeoutError";
  }
}

/**
 * Allow for a backend cold start, but release the form even if the provider
 * never settles. The SDK receives an abort signal. Firebase popups lack an
 * abort API, so race only the credential result and discard late credentials
 * before starting any session exchange. Never automatically replay a POST.
 */
export async function withAuthDeadline<T>(
  operation: (signal: AbortSignal) => Promise<T>,
  timeoutMs = 60_000,
): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new AuthTimeoutError());
      controller.abort();
    }, timeoutMs);
  });
  try {
    return await Promise.race([operation(controller.signal), deadline]);
  } finally {
    clearTimeout(timer);
  }
}
