export const BASE_PATH = (process.env.NEXT_PUBLIC_BASE_PATH || "").replace(
  /\/+$/,
  "",
);

export function assetUrl(path: string): string {
  const clean = path.startsWith("/") ? path : `/${path}`;
  return `${BASE_PATH}${clean}`;
}

export function portalHomeUrl(): string {
  if (BASE_PATH.endsWith("/app")) {
    return `${BASE_PATH.slice(0, -4) || ""}/`;
  }
  return "../";
}
