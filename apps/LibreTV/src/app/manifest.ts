import type { MetadataRoute } from 'next';
import { TV_BASE_PATH, tvPath } from '@/lib/tv-path';

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'STAR TV · Lunaria 星月小筑',
    short_name: 'STAR TV',
    description: 'STAR TV 在线视频搜索与观看平台',
    start_url: TV_BASE_PATH,
    scope: TV_BASE_PATH,
    display: 'standalone',
    background_color: '#101017',
    theme_color: '#101017',
    icons: [
      {
        src: tvPath('/icons/icon-192.png?v=startv2'),
        sizes: '192x192',
        type: 'image/png',
        purpose: 'any',
      },
      {
        src: tvPath('/icons/icon-512.png?v=startv2'),
        sizes: '512x512',
        type: 'image/png',
        purpose: 'any',
      },
    ],
  };
}
