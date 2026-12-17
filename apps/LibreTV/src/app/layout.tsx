import type { Metadata, Viewport } from 'next';
import './globals.css';
import { Providers } from '@/components/providers';
import { tvPath } from '@/lib/tv-path';

// Keep authenticated page and RSC responses out of shared caches.
export const dynamic = 'force-dynamic';

export const metadata: Metadata = {
  title: {
    default: 'STAR TV · Lunaria 星月小筑',
    template: '%s · STAR TV',
  },
  description:
    'STAR TV 在线视频搜索与观看平台。',
  icons: {
    icon: [
      { url: tvPath('/favicon.ico?v=startv2'), sizes: '48x48' },
      { url: tvPath('/icons/icon-96.png?v=startv2'), sizes: '96x96', type: 'image/png' },
      { url: tvPath('/icons/icon-192.png?v=startv2'), sizes: '192x192', type: 'image/png' },
      { url: tvPath('/icons/icon-512.png?v=startv2'), sizes: '512x512', type: 'image/png' },
    ],
    apple: [{ url: tvPath('/icons/apple-touch-icon.png?v=startv2'), sizes: '180x180', type: 'image/png' }],
  },
};

export const viewport: Viewport = {
  themeColor: '#101017',
  width: 'device-width',
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        {/* 首屏前同步主题，避免亮暗闪烁 */}
        <script
          dangerouslySetInnerHTML={{
            __html:
              `(function(){var root=document.documentElement;root.toggleAttribute('data-in-portal',window.self!==window.top);var t=document.cookie.match(/(?:^|;\\s*)lunaria_theme=(light|dark)(?:;|$)/)?.[1];if(!t){try{t=localStorage.getItem('libretv-theme');if(t==='system')t=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';}catch(e){}}var d=t!=='light';root.classList.toggle('dark',d);root.dataset.theme=d?'dark':'light';})()`,
          }}
        />
        {/* Browsers must include the site session even for a same-origin manifest. */}
        <link rel="manifest" href={tvPath('/manifest.webmanifest')} crossOrigin="use-credentials" />
        {/* Shared with the portal and available before hydration. */}
        {/* eslint-disable-next-line @next/next/no-css-tags */}
        <link rel="stylesheet" href="/ui/first-night.css" />
        <link rel="stylesheet" href={tvPath('/lunaria/night-room.css')} />
      </head>
      <body className="lunaria-splash">
        {/* The shared module binds once. Keep its canvases across TV navigations. */}
        <div className="first-view tv-night" suppressHydrationWarning aria-hidden="true">
          <div className="night-scene">
            <canvas id="night-sky" suppressHydrationWarning />
            <canvas id="night-lake" suppressHydrationWarning />
          </div>
        </div>
        <script type="module" defer src="/ui/night-scene.js" />
        <canvas id="splash" className="lunaria-canvas" aria-hidden="true" />
        {/* The shared module starts its one-shot intro on import. */}
        <script type="module">{`
          const motion = matchMedia('(prefers-reduced-motion: reduce)');
          function startSplash() {
            if (document.hidden || motion.matches) return;
            document.removeEventListener('visibilitychange', startSplash);
            motion.removeEventListener('change', startSplash);
            import(${JSON.stringify(tvPath('/lunaria/splash.js'))});
          }
          document.addEventListener('visibilitychange', startSplash);
          motion.addEventListener('change', startSplash);
          startSplash();
        `}</script>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
