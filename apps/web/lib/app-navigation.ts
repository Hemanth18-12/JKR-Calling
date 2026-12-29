/** Pick exactly one active item, preferring the most specific registered route. */
export function activeNavigationHref(pathname: string | null, hrefs: readonly string[]) {
  if (!pathname) return null;
  const route = pathname.replace(/\/$/, "");
  if (route === "/app") return hrefs.includes("/app/dashboard") ? "/app/dashboard" : null;
  return hrefs
    .filter(href => route === href || route.startsWith(`${href}/`))
    .sort((a, b) => b.length - a.length)[0] ?? null;
}
