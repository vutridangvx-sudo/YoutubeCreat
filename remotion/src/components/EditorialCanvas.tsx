import React from 'react';
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from 'remotion';
import { FONT_FAMILY, MONO_FONT_FAMILY } from '../fonts';
import {
  BroadcastThemeName,
  EDITORIAL_EXIT,
  getPalette,
  safeLayout,
} from '../theme';

export type EditorialCanvasProps = {
  theme?: BroadcastThemeName | string;
  mastheadLeft?: string;
  mastheadRight?: string;
  stripColor?: string;
  children: React.ReactNode;
};

const GRAIN_SVG_URI =
  "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180' viewBox='0 0 180 180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='180' height='180' filter='url(%23n)' opacity='0.55'/%3E%3C/svg%3E\")";

export const EditorialCanvas: React.FC<EditorialCanvasProps> = ({
  theme = 'editorial_print',
  mastheadLeft = 'PHÂN TÍCH DỮ LIỆU',
  mastheadRight = '',
  stripColor,
  children,
}) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const palette = getPalette(theme);
  const layout = safeLayout(width, height);

  const exitFrames = Math.max(6, Math.round(0.27 * fps));
  const exitStart = Math.max(Math.round(0.4 * fps), durationInFrames - exitFrames);
  const exitProgress = interpolate(frame, [exitStart, durationInFrames], [0, 1], {
    easing: EDITORIAL_EXIT,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const contentOpacity = 1 - exitProgress;
  const contentTranslateY = -16 * exitProgress;

  return (
    <AbsoluteFill
      style={{
        backgroundColor: palette.bg,
        fontFamily: `'${FONT_FAMILY}', sans-serif`,
        color: palette.ink,
        overflow: 'hidden',
      }}
    >
      {/* Layer 1: Warm paper / tactile obsidian depth (zero cyber grid) */}
      <AbsoluteFill
        style={{
          backgroundImage: palette.bgGlow,
          pointerEvents: 'none',
        }}
      />

      {/* Top Editorial Accent Strip */}
      <div
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          right: 0,
          height: layout.isVertical ? 8 : 6,
          backgroundColor: stripColor || palette.topStrip,
          zIndex: 4,
        }}
      />

      {/* Masthead Header Bar */}
      <div
        style={{
          position: 'absolute',
          top: layout.isVertical ? 48 : 34,
          left: layout.paddingX,
          right: layout.paddingX,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          paddingBottom: 14,
          borderBottom: `1px solid ${palette.hairline}`,
          opacity: contentOpacity,
          zIndex: 4,
        }}
      >
        <span
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: layout.isVertical ? 20 : 16,
            fontWeight: 700,
            letterSpacing: '0.1em',
            textTransform: 'uppercase',
            color: palette.muted,
          }}
        >
          {mastheadLeft}
        </span>
        <span
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: layout.isVertical ? 20 : 16,
            fontWeight: 700,
            letterSpacing: '0.06em',
            color: palette.muted,
          }}
        >
          {mastheadRight}
        </span>
      </div>

      {/* Layer 3: Safe-Zone Content Stage (clears bottom subtitle rail) */}
      <AbsoluteFill
        style={{
          paddingTop: layout.paddingTop,
          paddingBottom: layout.paddingBottom,
          paddingLeft: layout.paddingX,
          paddingRight: layout.paddingX,
          justifyContent: 'center',
          opacity: contentOpacity,
          transform: `translateY(${contentTranslateY}px)`,
          zIndex: 3,
        }}
      >
        {children}
      </AbsoluteFill>

      {/* Layer 5a: Optical Monochrome Film Grain */}
      <AbsoluteFill
        style={{
          backgroundImage: GRAIN_SVG_URI,
          backgroundRepeat: 'repeat',
          opacity: palette.grainOpacity,
          mixBlendMode: palette.isDark ? 'screen' : 'multiply',
          pointerEvents: 'none',
          zIndex: 8,
        }}
      />

      {/* Layer 5b: Soft Edge Vignette */}
      <AbsoluteFill
        style={{
          background: `radial-gradient(ellipse 88% 84% at 50% 48%, transparent 62%, rgba(0, 0, 0, ${palette.vignetteOpacity}) 100%)`,
          pointerEvents: 'none',
          zIndex: 9,
        }}
      />
    </AbsoluteFill>
  );
};
