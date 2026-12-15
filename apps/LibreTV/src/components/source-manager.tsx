'use client';

import { useCallback, useEffect, useId, useState } from 'react';
import { Drawer } from './drawer';
import { ConfirmDialog } from './confirm-dialog';
import { Dropdown, type DropdownOption } from './dropdown';
import {
  SectionTitle,
  SelectRow,
  ToggleRow,
} from './settings-shared';
import { loadCacheSettings, saveCacheSettings, getCacheSummary, clearVideoCache, type CacheSummary } from '@/lib/video-cache';
import { useAppStore } from '@/lib/store';
import { useToast } from './toast';
import { cn } from '@/lib/utils';
import { useAuth } from './auth';
import {
  DOUBAN_NAME_MAX_LENGTH,
  DOUBAN_TAG_MAX_LENGTH,
  MAX_DOUBAN_CATEGORIES,
  type DoubanCategory,
} from '@/lib/douban-categories';

const SETTINGS_TABS = [
  { id: 'playback', label: '播放与过滤' },
  { id: 'home', label: '首页与内容' },
] as const;
type SettingsTab = (typeof SETTINGS_TABS)[number]['id'];
const TAB_STORAGE_KEY = 'libretv-settings-tab';

export function SourceManagerDrawer({ open, onClose, showStationLinks = false }: { open: boolean; onClose: () => void; showStationLinks?: boolean }) {
  const { checked, verified, openLogin, logout } = useAuth();
  const [current, setCurrent] = useState<SettingsTab>('playback');
  const id = useId();

  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(TAB_STORAGE_KEY) ?? 'null');
      // 兼容旧双层菜单，仅恢复仍然存在的偏好面板。
      const tab = saved?.primary === 'prefs' ? saved.secondary?.prefs : saved;
      if (tab === 'playback' || tab === 'home') setCurrent(tab);
    } catch {
      /* 忽略损坏或不可读取的本地记录 */
    }
  }, []);

  function selectTab(tab: SettingsTab) {
    setCurrent(tab);
    try {
      localStorage.setItem(TAB_STORAGE_KEY, JSON.stringify(tab));
    } catch {
      /* 无法持久化时仍可切换 */
    }
  }

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="设置"
      footer={showStationLinks && checked ? (
        verified ? (
          <button type="button" className="btn-ghost" onClick={() => void logout()}>退出小站账号</button>
        ) : (
          <button type="button" className="btn-ghost" onClick={openLogin}>前往登录</button>
        )
      ) : undefined}
      resetScrollKey={current}
      mobileFull
      subheader={(
        <div role="tablist" aria-label="设置菜单" className="flex w-full gap-1 rounded-lg bg-chip p-0.5">
          {SETTINGS_TABS.map(({ id: tab, label }, index) => (
            <button
              key={tab}
              type="button"
              role="tab"
              id={`${id}-tab-${tab}`}
              aria-controls={`${id}-panel-${tab}`}
              aria-selected={current === tab}
              tabIndex={current === tab ? 0 : -1}
              className={cn(
                'min-h-10 min-w-0 flex-1 rounded-md px-2 py-2 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent',
                current === tab ? 'bg-surface-raised font-medium text-accent shadow-sm' : 'text-muted hover:bg-hover hover:text-content'
              )}
              onClick={() => selectTab(tab)}
              onKeyDown={(e) => {
                const count = SETTINGS_TABS.length;
                let next: number;
                switch (e.key) {
                  case 'ArrowLeft': next = (index + count - 1) % count; break;
                  case 'ArrowRight': next = (index + 1) % count; break;
                  case 'Home': next = 0; break;
                  case 'End': next = count - 1; break;
                  default: return;
                }
                e.preventDefault();
                const nextTab = SETTINGS_TABS[next].id;
                selectTab(nextTab);
                document.getElementById(`${id}-tab-${nextTab}`)?.focus();
              }}
            >
              {label}
            </button>
          ))}
        </div>
      )}
    >
      {SETTINGS_TABS.map(({ id: tab }) => (
        <div key={tab} id={`${id}-panel-${tab}`} role="tabpanel" aria-labelledby={`${id}-tab-${tab}`} hidden={current !== tab}>
          {current === tab && (tab === 'playback' ? <PlaybackPanel /> : <HomePanel />)}
        </div>
      ))}
    </Drawer>
  );
}

function PlaybackPanel() {
  const store = useAppStore();
  const { toast } = useToast();
  const [clearMarksOpen, setClearMarksOpen] = useState(false);
  const markCount = Object.keys(store.skipMarks).length;
  return (
    <section>
      <SectionTitle title="播放与过滤" />
      <div className="space-y-3">
        <ToggleRow
          label="广告切片过滤"
          description="剔除播放列表中的广告分片段落（按分片 URL 特征、片头插入与长片间超短中插识别，不动 DISCONTINUITY 时间轴）"
          checked={store.adFilter}
          onChange={(v) => store.updateSettings({ adFilter: v })}
        />
        <ToggleRow
          label="自动连播"
          description="单集播放结束后自动播放下一集"
          checked={store.autoplayNext}
          onChange={(v) => store.updateSettings({ autoplayNext: v })}
        />
        <ToggleRow
          label="自动跳过片段"
          description="命中片头/中段标记时跳到片段末尾，命中片尾标记时结束本集（是否连播下一集由「自动连播」决定）；关闭后三类都只显示跳过按钮（标记在播放页「跳过标记」中设置）"
          checked={store.autoSkipSegments}
          onChange={(v) => store.updateSettings({ autoSkipSegments: v })}
        />
        <ToggleRow
          label="音量增强"
          description="音量拉到 100% 仍偏小时用：经 Web Audio 增益链把输出再放大约 1.8 倍并软限幅防破音。增益与音量滑块相乘，会让所有档位的响度整体抬高，故默认关闭。跨域直连且未开启 CORS 的直播流受浏览器限制不生效（走代理或 hls.js 的源正常）"
          checked={store.volumeBoost}
          onChange={(v) => store.updateSettings({ volumeBoost: v })}
        />
        <ToggleRow
          label="底部细进度条"
          description="控制栏收起后，在画面底边常驻一条 3px 进度线，不开控件也能瞄一眼进度。关闭后鼠标移开即完全隐藏（全屏观影不留任何控件），需要看进度时把鼠标移回画面即可"
          checked={store.miniProgressBar}
          onChange={(v) => store.updateSettings({ miniProgressBar: v })}
        />
      </div>

      {markCount > 0 && (
        <div className="flex items-center justify-between gap-3 pt-3 mt-3 border-t border-line">
          <div className="min-w-0">
            <div className="text-sm text-content">跳过片段标记</div>
            <div className="text-xs text-faint">已记录 {markCount} 部；在播放页「跳过标记」中设置，可逐剧关闭</div>
          </div>
          <button className="btn-ghost btn-sm shrink-0" onClick={() => setClearMarksOpen(true)}>
            清除全部
          </button>
        </div>
      )}

      <ConfirmDialog
        open={clearMarksOpen}
        danger
        title="清除全部跳过片段？"
        message={`将删除已记录的 ${markCount} 部剧的跳过片段，之后播放不再自动跳过；可重新在播放页标记。`}
        confirmLabel="清除全部"
        onCancel={() => setClearMarksOpen(false)}
        onConfirm={() => {
          store.clearAllSkipMarks();
          setClearMarksOpen(false);
          toast('已清除全部跳过片段标记', 'success');
        }}
      />

      <VideoCachePanel />
    </section>
  );
}

/** 片段缓存：开启/关闭 + 用量展示 + 清理（数据在浏览器本地，独立于配置导出） */
function VideoCachePanel() {
  const [enabled, setEnabled] = useState(() => loadCacheSettings().enabled);
  const [summary, setSummary] = useState<CacheSummary>({ segments: 0, bytes: 0, episodes: 0 });
  const [clearing, setClearing] = useState(false);

  const refresh = useCallback(() => {
    void getCacheSummary().then(setSummary);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const formatBytes = (bytes: number): string => {
    if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
    if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(0)} MB`;
    return `${(bytes / 1024).toFixed(0)} KB`;
  };

  return (
    <div className="space-y-3 pt-3 mt-3 border-t border-line">
      <ToggleRow
        label="片段本地缓存"
        description="暂停或观看时把后续分片缓存到浏览器本地，二次播放与断网卡顿时直接命中（存储于本机，不计入配置导出）"
        checked={enabled}
        onChange={(v) => {
          const next = saveCacheSettings({ enabled: v });
          setEnabled(next.enabled);
        }}
      />
      <div className="flex items-center justify-between text-xs text-faint">
        <span>
          已缓存 {summary.segments} 个分片 · {formatBytes(summary.bytes)} · {summary.episodes} 集
        </span>
        <button
          type="button"
          className="px-2 py-1 rounded bg-chip text-content hover:bg-hover transition-colors disabled:opacity-50"
          disabled={clearing || summary.segments === 0}
          onClick={async () => {
            setClearing(true);
            await clearVideoCache();
            refresh();
            setClearing(false);
          }}
        >
          清理缓存
        </button>
      </div>
    </div>
  );
}

function HomePanel() {
  const store = useAppStore();
  return (
    <section>
      <SectionTitle title="首页与内容过滤" />
      <div className="space-y-3">
        <ToggleRow
          label="成人内容过滤"
          description="过滤“伦理片”等分类的结果"
          checked={store.yellowFilter}
          onChange={(v) => store.updateSettings({ yellowFilter: v })}
        />
        <ToggleRow
          label="首页推荐"
          description="在首页展示推荐内容"
          checked={store.doubanEnabled}
          onChange={(v) => store.updateSettings({ doubanEnabled: v })}
        />
        <SelectRow
          label="推荐数据源"
          value={store.recommendSource}
          onChange={(v) => store.updateSettings({ recommendSource: v as 'douban' | 'bangumi' | 'hot-list' })}
          options={[
            { value: 'douban', label: '豆瓣', hint: '热门电影与剧集' },
            { value: 'bangumi', label: 'Bangumi', hint: '每日新番放送（免 key）' },
            { value: 'hot-list', label: '影视榜单', hint: '豆瓣周榜 / 百度热播' },
          ]}
        />
        <DoubanCategoryEditor />
      </div>
    </section>
  );
}

/** 自定义栏目的电影/剧集选择：与设置面板其他下拉共用同一套自定义组件 */
const DOUBAN_TYPE_OPTIONS: DropdownOption[] = [
  { value: 'movie', label: '电影' },
  { value: 'tv', label: '剧集' },
];

/**
 * 自定义豆瓣推荐栏目：栏目名 + 电影/剧集 + 豆瓣标签，按列表顺序在首页展示。
 * 留空即沿用内置分类；编辑时允许暂存的空名称/空标签，首页侧会忽略未填完的条目。
 */
function DoubanCategoryEditor() {
  const categories = useAppStore((s) => s.doubanCategories);
  const updateSettings = useAppStore((s) => s.updateSettings);

  const replace = (next: DoubanCategory[]) => updateSettings({ doubanCategories: next });
  const patchAt = (index: number, patch: Partial<DoubanCategory>) =>
    replace(categories.map((c, i) => (i === index ? { ...c, ...patch } : c)));

  const add = () => {
    if (categories.length >= MAX_DOUBAN_CATEGORIES) return;
    replace([
      ...categories,
      {
        id: `cat-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        name: '新栏目',
        type: 'movie',
        tag: '热门',
      },
    ]);
  };

  const move = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= categories.length) return;
    const next = [...categories];
    [next[index], next[target]] = [next[target], next[index]];
    replace(next);
  };

  return (
    <div className="rounded-xl border border-line bg-card/50 p-2.5 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xs font-medium text-content">自定义推荐栏目</p>
          <p className="text-[10px] text-faint mt-0.5">留空则使用内置分类；需把上方「推荐数据源」设为豆瓣才生效</p>
        </div>
        <button
          type="button"
          className="btn-ghost btn-sm shrink-0 disabled:opacity-40"
          onClick={add}
          disabled={categories.length >= MAX_DOUBAN_CATEGORIES}
        >
          添加
        </button>
      </div>

      {categories.length === 0 ? (
        <p className="text-[10px] text-faint">当前使用内置分类（热门 / 华语 / 韩国 / 美剧 …）</p>
      ) : (
        <div className="space-y-1.5">
          {categories.map((c, i) => (
            <div key={c.id} className="flex items-center gap-1 rounded-lg bg-surface/60 p-1">
              <input
                className="input !py-1 !px-2 !rounded-lg text-xs w-20 shrink-0"
                aria-label={`栏目 ${i + 1} 名称`}
                placeholder="栏目名"
                maxLength={DOUBAN_NAME_MAX_LENGTH}
                value={c.name}
                onChange={(e) => patchAt(i, { name: e.target.value })}
              />
              <Dropdown
                value={c.type}
                onChange={(v) => patchAt(i, { type: v === 'tv' ? 'tv' : 'movie' })}
                options={DOUBAN_TYPE_OPTIONS}
                ariaLabel={`栏目 ${i + 1} 类型`}
                className="w-16 shrink-0 [&>button]:!py-1 [&>button]:!px-1.5 [&>button]:!text-xs [&>button]:!rounded-lg"
              />
              <input
                className="input !py-1 !px-2 !rounded-lg text-xs flex-1 min-w-0"
                aria-label={`栏目 ${i + 1} 豆瓣标签`}
                placeholder="豆瓣标签，如 悬疑"
                maxLength={DOUBAN_TAG_MAX_LENGTH}
                value={c.tag}
                onChange={(e) => patchAt(i, { tag: e.target.value })}
              />
              <button
                type="button"
                className="shrink-0 rounded-md px-1.5 py-1 text-xs text-muted transition-colors hover:bg-hover hover:text-content disabled:opacity-30"
                aria-label={`栏目 ${i + 1} 上移`}
                onClick={() => move(i, -1)}
                disabled={i === 0}
              >
                ↑
              </button>
              <button
                type="button"
                className="shrink-0 rounded-md px-1.5 py-1 text-xs text-muted transition-colors hover:bg-hover hover:text-content disabled:opacity-30"
                aria-label={`栏目 ${i + 1} 下移`}
                onClick={() => move(i, 1)}
                disabled={i === categories.length - 1}
              >
                ↓
              </button>
              <button
                type="button"
                className="shrink-0 rounded-md px-1.5 py-1 text-xs text-muted transition-colors hover:bg-danger/10 hover:text-danger"
                aria-label={`删除栏目 ${i + 1}`}
                onClick={() => replace(categories.filter((_, j) => j !== i))}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}

      {categories.length > 0 && (
        <button
          type="button"
          className="text-[10px] text-muted hover:text-content"
          onClick={() => replace([])}
        >
          清空并恢复内置分类
        </button>
      )}
    </div>
  );
}
