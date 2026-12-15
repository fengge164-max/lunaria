export const TV_BASE_PATH = '/tv';

/** Root-relative URLs that do not pass through Next Link or the router. */
export function tvPath(pathname: `/${string}`): string {
  return `${TV_BASE_PATH}${pathname}`;
}

export function siteLoginHref(pathname: string, search = ''): string {
  const fallback = tvPath('/');
  // Do not propagate ambiguous separators or an out-of-mount path to the account page.
  let next = fallback;
  if ((pathname === TV_BASE_PATH || pathname.startsWith(fallback)) &&
      !/[\\?#\u0000-\u001f\u007f]|%2f|%5c/i.test(pathname)) {
    const url = new URL(pathname, 'https://local.invalid');
    if (url.pathname === TV_BASE_PATH || url.pathname.startsWith(fallback)) {
      next = url.pathname + (search.startsWith('?') ? search : '');
    }
  }
  return `/account/?${new URLSearchParams({ next })}`;
}
