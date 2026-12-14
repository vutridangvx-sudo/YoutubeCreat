import { continueRender, delayRender, staticFile } from 'remotion';

export const FONT_FAMILY = 'BeVietnamPro';
export const MONO_FONT_FAMILY = 'IBMPlexMono';

let fontsPromise: Promise<void> | null = null;

const FONT_SPECS: Array<{ family: string; weight: string; file: string }> = [
  { family: FONT_FAMILY, weight: '400', file: 'fonts/BeVietnamPro-Regular.ttf' },
  { family: FONT_FAMILY, weight: '500', file: 'fonts/BeVietnamPro-Medium.ttf' },
  { family: FONT_FAMILY, weight: '600', file: 'fonts/BeVietnamPro-SemiBold.ttf' },
  { family: FONT_FAMILY, weight: '700', file: 'fonts/BeVietnamPro-Bold.ttf' },
  { family: FONT_FAMILY, weight: '800', file: 'fonts/BeVietnamPro-ExtraBold.ttf' },
  { family: FONT_FAMILY, weight: '900', file: 'fonts/BeVietnamPro-Black.ttf' },
  { family: MONO_FONT_FAMILY, weight: '500', file: 'fonts/IBMPlexMono-500.ttf' },
  { family: MONO_FONT_FAMILY, weight: '700', file: 'fonts/IBMPlexMono-700.ttf' },
];

export function ensureLocalVietnameseFonts(): void {
  if (typeof window === 'undefined' || typeof FontFace === 'undefined') {
    return;
  }
  if (!fontsPromise) {
    const handle = delayRender('Loading local BeVietnamPro + IBMPlexMono fonts');
    fontsPromise = Promise.all(
      FONT_SPECS.map(async ({ family, weight, file }) => {
        const face = new FontFace(family, `url('${staticFile(file)}') format('truetype')`, {
          weight,
          style: 'normal',
        });
        const loaded = await face.load();
        document.fonts.add(loaded);
      })
    )
      .then(() => document.fonts.ready)
      .then(() => {
        continueRender(handle);
      })
      .catch(() => {
        continueRender(handle);
      });
  }
}
