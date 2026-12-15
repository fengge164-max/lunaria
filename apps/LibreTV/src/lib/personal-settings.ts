// Settings that belong to the viewer, not to the site TV policy.
const PERSONAL_KEYS = [
  'liveFavorites',
  'liveRecent',
  'sourceHealth',
  'qualityMap',
  'yellowFilter',
  'adFilter',
  'doubanEnabled',
  'recommendSource',
  'recommendSourceTouched',
  'doubanCategories',
  'autoplayNext',
  'volumeBoost',
  'miniProgressBar',
  'skipMarks',
  'autoSkipSegments',
  'imageProxyMode',
  'imageProxyModeTouched',
  'customImageProxy',
] as const;

export function personalSettings<T extends object>(state: T): Partial<Pick<T, Extract<keyof T, typeof PERSONAL_KEYS[number]>>> {
  return Object.fromEntries(PERSONAL_KEYS.filter((key) => Object.hasOwn(state, key))
    .map((key) => [key, state[key as keyof T]])) as Partial<Pick<T, Extract<keyof T, typeof PERSONAL_KEYS[number]>>>;
}

export function sanitizeSettingsSnapshot(raw: string): string {
  const snapshot = JSON.parse(raw);
  if (!snapshot || !snapshot.state || typeof snapshot.state !== 'object' || Array.isArray(snapshot.state)) {
    throw new Error('个人设置格式不正确');
  }
  return JSON.stringify({ state: personalSettings(snapshot.state), version: snapshot.version });
}
