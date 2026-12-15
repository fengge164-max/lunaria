import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./db', () => ({
  db: {},
  clearLiveProbeResultsDb: vi.fn(async () => {}),
  loadLiveProbeResults: vi.fn(async () => ({})),
  saveLiveProbeResults: vi.fn(async () => {}),
}));

const KEY = 'libretv-settings';
const sources = [
  { key: 'custom_0', name: '非凡', url: 'https://ff.example/api' },
  { key: 'custom_1', name: '量子', url: 'https://lz.example/api' },
];
const privateSources = { customAPIs: sources, selectedKeys: sources.map((source) => source.key) };
const disk = new Map<string, string>();

function makeStorage(): Storage {
  return {
    get length() { return disk.size; },
    key: (index) => [...disk.keys()][index] ?? null,
    clear: () => disk.clear(),
    getItem: (key) => disk.get(key) ?? null,
    setItem: (key, value) => { disk.set(key, value); },
    removeItem: (key) => { disk.delete(key); },
  };
}

/** 每次加载真实 store 和 adapter 的独立模块副本，模拟共享磁盘的独立标签页。 */
async function openTab() {
  const target = new EventTarget();
  const storage = makeStorage();
  vi.stubGlobal('window', target);
  vi.stubGlobal('document', { visibilityState: 'visible' });
  vi.stubGlobal('localStorage', storage);
  vi.resetModules();
  const { useAppStore } = await import('./store');
  const { flushPendingPersist } = await import('./persist-storage');
  await useAppStore.persist.rehydrate();
  return {
    store: useAppStore,
    flush: flushPendingPersist,
    notify: () => target.dispatchEvent(Object.assign(new Event('storage'), {
      key: KEY, storageArea: storage, newValue: storage.getItem(KEY),
    })),
    unload: () => target.dispatchEvent(new Event('beforeunload')),
    storage,
  };
}

function saved() {
  return JSON.parse(disk.get(KEY)!).state;
}

beforeEach(() => {
  vi.useFakeTimers();
  disk.clear();
  disk.set(KEY, JSON.stringify({ version: 8, state: {
    customAPIs: sources,
    selectedKeys: sources.map((source) => source.key),
    sourceHealth: {},
    adFilter: true,
  } }));
});

afterEach(() => {
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('多标签个人设置持久化', () => {
  it('旧源不会从旧版快照恢复，也不会在下次写入后被持久化', async () => {
    const a = await openTab();
    expect(a.store.getState().customAPIs).toEqual([]);
    expect(a.store.getState().selectedKeys).toEqual([]);
    a.store.getState().updateSettings({ adFilter: false });
    a.flush();
    expect(saved().customAPIs).toBeUndefined();
    expect(saved().selectedKeys).toBeUndefined();
    expect(saved().adFilter).toBe(false);
  });

  it.each(['flush', 'timer', 'unload'] as const)('旧标签 %s 不覆盖另一个标签修改的偏好', async (flush) => {
    const a = await openTab();
    const b = await openTab();
    a.store.getState().recordSourceHealth([{ sourceKey: 'site_vod_1', ok: true, ms: 100, list: [] }]);
    b.store.getState().updateSettings({ autoplayNext: false });
    b.flush();
    if (flush === 'flush') a.flush();
    if (flush === 'timer') vi.advanceTimersByTime(800);
    if (flush === 'unload') a.unload();
    expect(saved().autoplayNext).toBe(false);
    expect(saved().sourceHealth.site_vod_1.ok).toBe(true);
  });

  it('外部 storage 通知恢复偏好，不回写循环', async () => {
    const a = await openTab();
    const b = await openTab();
    b.store.getState().updateSettings({ autoplayNext: false });
    b.flush();
    const persisted = disk.get(KEY);
    a.notify();
    expect(a.store.getState().autoplayNext).toBe(false);
    vi.advanceTimersByTime(800);
    expect(disk.get(KEY)).toBe(persisted);
  });

  it('外部通知和重复 rehydrate 保留本标签待写偏好', async () => {
    const a = await openTab();
    const b = await openTab();
    a.store.getState().updateSettings({ adFilter: false });
    b.store.getState().updateSettings({ autoplayNext: false });
    b.flush();
    a.notify();
    await a.store.persist.rehydrate();
    await a.store.persist.rehydrate();
    expect(a.store.getState().adFilter).toBe(false);
    expect(a.store.getState().autoplayNext).toBe(false);
    a.flush();
    expect(saved().adFilter).toBe(false);
    expect(saved().autoplayNext).toBe(false);
  });

  it('写盘导入偏好可读取，导入文件的源不能覆盖站点配置', async () => {
    const a = await openTab();
    const shared = { key: 'site_vod_1', name: '共享', url: 'https://shared.example.invalid' };
    a.store.setState({ envSources: [shared], selectedKeys: [shared.key] });
    a.storage.setItem(KEY, JSON.stringify({ version: 9, state: { ...privateSources, autoplayNext: false } }));
    a.notify();
    expect(a.store.getState().autoplayNext).toBe(false);
    expect(a.store.getState().customAPIs).toEqual([]);
    expect(a.store.getState().selectedKeys).toEqual([shared.key]);
  });

  it('空存储首次打开的旧标签无关更新，不覆盖另一标签新配置', async () => {
    disk.clear();
    const a = await openTab();
    const b = await openTab();
    b.store.getState().updateSettings({ autoplayNext: false });
    b.flush();
    a.store.getState().updateSettings({ adFilter: false });
    a.flush();
    expect(saved().autoplayNext).toBe(false);
    expect(saved().adFilter).toBe(false);
  });

  it('旧版配置迁移产生的待写默认值不回退另一标签的新偏好', async () => {
    disk.set(KEY, JSON.stringify({ ...JSON.parse(disk.get(KEY)!), version: 7 }));
    const a = await openTab();
    const b = await openTab();
    b.store.getState().updateSettings({ autoplayNext: false });
    b.flush();
    a.flush();
    expect(saved().autoplayNext).toBe(false);
    expect(saved().customAPIs).toBeUndefined();
    expect(JSON.parse(disk.get(KEY)!).version).toBe(a.store.persist.getOptions().version);
  });

  it('flush 同步远端基线后，后续偏好更新仍保留远端状态', async () => {
    const a = await openTab();
    const b = await openTab();
    b.store.getState().updateSettings({ volumeBoost: true });
    b.flush();
    a.store.getState().updateSettings({ adFilter: false });
    a.flush();
    a.store.getState().updateSettings({ autoplayNext: false });
    a.flush();
    expect(saved().volumeBoost).toBe(true);
    expect(a.store.getState().volumeBoost).toBe(true);
    expect(saved().autoplayNext).toBe(false);
  });

  it('清除持久化存储会取消本标签已经排队的写入', async () => {
    const a = await openTab();
    a.store.getState().updateSettings({ adFilter: false });
    a.store.persist.clearStorage();
    vi.advanceTimersByTime(800);
    a.unload();
    expect(disk.has(KEY)).toBe(false);
  });

  it.each(['getItem', 'setItem'] as const)('存储 %s 失败不损坏配置，重试可保存', async (method) => {
    const a = await openTab();
    a.flush();
    a.store.getState().updateSettings({ adFilter: false });
    const fail = vi.spyOn(a.storage, method).mockImplementationOnce(() => { throw new Error('unavailable'); });
    expect(() => a.flush()).not.toThrow();
    expect(a.store.getState().adFilter).toBe(false);
    expect(saved().adFilter).toBe(true);
    a.flush();
    expect(saved().adFilter).toBe(false);
    fail.mockRestore();
  });

  it('同一偏好按最后落盘的值保存', async () => {
    const a = await openTab();
    const b = await openTab();
    a.store.getState().updateSettings({ recommendSource: 'douban' });
    b.store.getState().updateSettings({ recommendSource: 'bangumi' });
    a.flush();
    b.flush();
    expect(saved().recommendSource).toBe('bangumi');
  });

  it('仅外部写入会触发 rehydrate，本标签写入不会', async () => {
    const a = await openTab();
    a.flush();
    const rehydrate = vi.spyOn(a.store.persist, 'rehydrate');
    a.store.getState().updateSettings({ adFilter: false });
    a.flush();
    expect(rehydrate).not.toHaveBeenCalled();
    const b = await openTab();
    b.store.getState().updateSettings({ autoplayNext: false });
    b.flush();
    a.notify();
    expect(rehydrate).toHaveBeenCalled();
    expect(a.store.getState().autoplayNext).toBe(false);
  });
});
