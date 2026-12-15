'use client';

import Link from 'next/link';
import { useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { ThemeToggle } from './theme';
import { SourceManagerDrawer } from './source-manager';
import { HistoryPanel } from './history-panel';
import { requestShowDownloadManager } from './download-manager';
import { Icon, type IconName } from './icon';
import { SearchHistoryDropdown, useSearchHistory } from './search-history';
import { cn } from '@/lib/utils';

export function Header({ showSearch = false }: { showSearch?: boolean }) {
  const pathname = usePathname();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);

  return (
    <>
      <header className="station-toolbar sticky top-0 z-40">
        <div className="station-toolbar-row">
          <nav className="station-breadcrumb" aria-label="当前位置">
            {/* Intentional full navigation to the site outside Next's /tv basePath. */}
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a href="/" target="_top" className="station-back inline-flex items-center">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20.9 14.4A9.1 9.1 0 0 1 9.6 3.1a9.1 9.1 0 1 0 11.3 11.3Z"/></svg>
              <span>星月小筑</span>
            </a>
          </nav>
          {showSearch && <ToolbarSearch />}
          <nav className="station-actions" aria-label="片库操作">
            <Link
              href={pathname === '/live' ? '/' : '/live'}
              className="station-live-nav"
              aria-current={pathname === '/live' ? 'page' : undefined}
              title={pathname === '/live' ? '关闭直播，返回片库' : '打开电视直播'}
            >
              直播
            </Link>
            <span className="station-nav-divider" aria-hidden="true" />
            <ThemeToggle className="station-icon-button" />
            <IconButton label="观看历史" icon="clock" onClick={() => setHistoryOpen(true)} />
            <IconButton label="下载管理" icon="download" onClick={requestShowDownloadManager} />
            <IconButton label="设置" icon="gear" onClick={() => setSettingsOpen(true)} />
          </nav>
        </div>
      </header>

      <SourceManagerDrawer open={settingsOpen} onClose={() => setSettingsOpen(false)} showStationLinks />
      <HistoryPanel open={historyOpen} onClose={() => setHistoryOpen(false)} />
    </>
  );
}

function ToolbarSearch() {
  const router = useRouter();
  const [query, setQuery] = useState('');
  const searchHistory = useSearchHistory(query);

  const submitSearch = (text: string) => {
    const q = text.trim().slice(0, 100);
    if (!q) return;
    searchHistory.close();
    searchHistory.record(q);
    router.push(`/?s=${encodeURIComponent(q)}`, { scroll: false });
  };

  const pickHistory = (text: string) => {
    setQuery(text);
    submitSearch(text);
  };

  return (
    <form className="station-toolbar-search" onSubmit={(e) => { e.preventDefault(); submitSearch(query); }}>
      <div ref={searchHistory.containerRef} className="relative">
        <input
          className={cn('input h-9 w-full', searchHistory.visible && 'rounded-b-none border-accent border-b-line bg-surface-raised focus-visible:ring-0')}
          aria-label="搜索影片"
          placeholder="搜索影片..."
          value={query}
          maxLength={100}
          onChange={(e) => { setQuery(e.target.value); searchHistory.resetActive(); }}
          onFocus={searchHistory.onFocus}
          onKeyDown={(e) => searchHistory.onKeyDown(e, pickHistory)}
          role="combobox"
          aria-expanded={searchHistory.visible}
          aria-controls="header-search-history"
          aria-autocomplete="list"
          aria-activedescendant={searchHistory.visible && searchHistory.activeIndex >= 0 ? `header-search-history-${searchHistory.activeIndex}` : undefined}
        />
        {searchHistory.visible && (
          <SearchHistoryDropdown id="header-search-history" matches={searchHistory.matches} activeIndex={searchHistory.activeIndex}
            onPick={pickHistory} onRemove={searchHistory.remove} onClearAll={searchHistory.clearAll} />
        )}
      </div>
    </form>
  );
}

function IconButton({ label, icon, onClick }: { label: string; icon: IconName; onClick: () => void }) {
  return (
    <button type="button" className="station-icon-button" title={label} aria-label={label} onClick={onClick}>
      <Icon name={icon} />
    </button>
  );
}
