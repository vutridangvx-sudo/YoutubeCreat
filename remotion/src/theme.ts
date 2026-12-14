import { Easing } from 'remotion';

export type BroadcastThemeName = 'editorial_print' | 'tactile_doc_dark';

export type BroadcastPalette = {
  name: BroadcastThemeName;
  isDark: boolean;
  bg: string;
  bgSubtle: string;
  bgGlow: string;
  ink: string;
  navy: string;
  muted: string;
  hairline: string;
  cobalt: string;
  ochre: string;
  terracotta: string;
  teal: string;
  topStrip: string;
  grainOpacity: number;
  vignetteOpacity: number;
};

export const BROADCAST_PALETTES: Record<BroadcastThemeName, BroadcastPalette> = {
  editorial_print: {
    name: 'editorial_print',
    isDark: false,
    bg: '#F7F5F0',
    bgSubtle: '#EFECE4',
    bgGlow: 'radial-gradient(ellipse 85% 60% at 50% 18%, rgba(255, 255, 255, 0.55) 0%, rgba(247, 245, 240, 0) 70%)',
    ink: '#181A1C',
    navy: '#16263A',
    muted: '#5B616A',
    hairline: '#D4CEC2',
    cobalt: '#1D4E89',
    ochre: '#B87414',
    terracotta: '#B83B2E',
    teal: '#1B665B',
    topStrip: '#16263A',
    grainOpacity: 0.04,
    vignetteOpacity: 0.12,
  },
  tactile_doc_dark: {
    name: 'tactile_doc_dark',
    isDark: true,
    bg: '#141413',
    bgSubtle: '#1E1D1B',
    bgGlow: 'radial-gradient(ellipse 80% 55% at 50% 24%, rgba(44, 42, 37, 0.45) 0%, rgba(20, 20, 19, 0) 72%)',
    ink: '#EDE9DF',
    navy: '#252420',
    muted: '#9A968C',
    hairline: '#33312C',
    cobalt: '#5B8DBE',
    ochre: '#D8A23A',
    terracotta: '#C84B31',
    teal: '#3F9185',
    topStrip: '#D8A23A',
    grainOpacity: 0.05,
    vignetteOpacity: 0.26,
  },
};

export const EDITORIAL_ENTER = Easing.bezier(0.22, 1, 0.36, 1);
export const EDITORIAL_EXIT = Easing.bezier(0.55, 0, 1, 0.45);

export function normalizeThemeName(theme?: string): BroadcastThemeName {
  const raw = (theme || '').trim().toLowerCase();
  if (raw === 'tactile_doc_dark' || raw === 'dark') {
    return 'tactile_doc_dark';
  }
  return 'editorial_print';
}

export function getPalette(theme?: string): BroadcastPalette {
  return BROADCAST_PALETTES[normalizeThemeName(theme)];
}

export function resolveAccent(palette: BroadcastPalette, nameOrHex?: string): string {
  const raw = (nameOrHex || '').trim();
  if (!raw) {
    return palette.terracotta;
  }
  const key = raw.toLowerCase();
  if (key === 'ochre' || key === 'gold' || key === 'amber') return palette.ochre;
  if (key === 'terracotta' || key === 'rust' || key === 'red') return palette.terracotta;
  if (key === 'cobalt' || key === 'blue') return palette.cobalt;
  if (key === 'teal' || key === 'green') return palette.teal;
  if (key === 'navy') return palette.isDark ? palette.ink : palette.navy;
  return raw;
}

export function safeLayout(width: number, height: number): {
  isVertical: boolean;
  paddingTop: number;
  paddingBottom: number;
  paddingX: number;
} {
  const isVertical = height > width;
  return isVertical
    ? {
        isVertical: true,
        paddingTop: 148,
        paddingBottom: 460,
        paddingX: 68,
      }
    : {
        isVertical: false,
        paddingTop: 96,
        paddingBottom: 140,
        paddingX: 120,
      };
}
