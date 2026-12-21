import { APIError } from "./api.ts";

export const REBUILT = "The data was rebuilt while this page was open.";

export function failure(error: unknown, part = "This part"): string {
  const status = error instanceof APIError ? error.status : null;

  const it = part.charAt(0).toLowerCase() + part.slice(1);
  if (status === 404) return `We have nothing on file for ${it} with this selection.`;
  if (status === 409) return REBUILT + " Reload the page to see the current version.";
  if (status === 400 || status === 422)
    return `${part} couldn't use that request. Check what you typed or picked, then try again.`;
  if (status != null)
    return `We couldn't load ${it} right now. The rest of the page still works. Try again in a moment.`;

  if (error instanceof TypeError || (error as { name?: string } | null)?.name === "TimeoutError")
    return `We couldn't load ${it}: the site's data service isn't answering. Try again in a moment.`;

  return `${part} came back in a form we didn't expect, so we aren't showing it. Reload the page and try again.`;
}

export class Told extends Error {}

export const told = (error: unknown, what: string) =>
  error instanceof Told ? error.message : failure(error, what);
