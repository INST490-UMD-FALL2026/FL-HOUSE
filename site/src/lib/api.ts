export class APIError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const PATIENCE_MS = 300_000;

export function patient(signal?: AbortSignal): AbortSignal | undefined {
  if (typeof AbortSignal === "undefined" || typeof AbortSignal.timeout !== "function") return signal;
  const limit = AbortSignal.timeout(PATIENCE_MS);
  if (!signal) return limit;
  return typeof AbortSignal.any === "function" ? AbortSignal.any([signal, limit]) : signal;
}

export async function getJSON<T>(
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch("/api/investigation" + path, {
    signal: patient(signal),
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    let message =
      response.status === 409
        ? "The data changed. Reload the page."
        : response.status === 404
          ? "This name isn't in the data. Choose a name from the list."
          : response.status === 422
            ? "These filters are not a valid combination. Check the ranges and selected tract."
            : "The data didn't load. Try again.";
    throw new APIError(response.status, message);
  }
  return response.json() as Promise<T>;
}
