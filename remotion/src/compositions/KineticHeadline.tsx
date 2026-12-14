import React from 'react';
import { interpolate, useCurrentFrame, useVideoConfig } from 'remotion';
import { EditorialCanvas } from '../components/EditorialCanvas';
import { ensureLocalVietnameseFonts, FONT_FAMILY, MONO_FONT_FAMILY } from '../fonts';
import {
  BroadcastThemeName,
  EDITORIAL_ENTER,
  getPalette,
  resolveAccent,
} from '../theme';

export type KineticHeadlineProps = {
  kicker?: string;
  headline: string;
  subline?: string;
  highlightMetric?: string;
  accentColor?: string;
  theme?: BroadcastThemeName | 'dark' | 'editorial' | string;
};

export const KineticHeadline: React.FC<KineticHeadlineProps> = ({
  kicker = 'PHÂN TÍCH DỮ LIỆU',
  headline,
  subline = '',
  highlightMetric = '',
  accentColor = 'terracotta',
  theme = 'editorial_print',
}) => {
  ensureLocalVietnameseFonts();
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const isVertical = height > width;
  const palette = getPalette(theme);
  const heroAccent = resolveAccent(palette, accentColor);

  const kickerEnter = interpolate(frame, [0, Math.round(0.32 * fps)], [0, 1], {
    easing: EDITORIAL_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const metricEnter = interpolate(
    frame,
    [Math.round(0.1 * fps), Math.round(0.48 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );
  const headlineEnter = interpolate(
    frame,
    [Math.round(0.18 * fps), Math.round(0.56 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );
  const subEnter = interpolate(
    frame,
    [Math.round(0.32 * fps), Math.round(0.68 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );
  const ruleWidth = interpolate(
    frame,
    [Math.round(0.24 * fps), Math.round(0.66 * fps)],
    [0, isVertical ? 180 : 220],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );

  return (
    <EditorialCanvas
      theme={theme}
      mastheadLeft={kicker || 'PHÂN TÍCH DỮ LIỆU'}
      stripColor={heroAccent}
    >
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          gap: isVertical ? 26 : 22,
          borderLeft: `6px solid ${heroAccent}`,
          paddingLeft: isVertical ? 36 : 44,
          maxWidth: isVertical ? '100%' : 1380,
        }}
      >
        {/* Sharp Kicker Label (zero glow pill) */}
        <div style={{ overflow: 'hidden', paddingTop: 4, paddingBottom: 4 }}>
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: isVertical ? 24 : 20,
              fontWeight: 700,
              letterSpacing: '0.12em',
              textTransform: 'uppercase',
              color: heroAccent,
              transform: `translateY(${(1 - kickerEnter) * 110}%)`,
              opacity: kickerEnter > 0.02 ? 1 : 0,
            }}
          >
            {kicker}
          </div>
        </div>

        {/* Hero Metric */}
        {highlightMetric ? (
          <div style={{ overflow: 'hidden', paddingTop: 6, paddingBottom: 6 }}>
            <div
              style={{
                fontFamily: `'${FONT_FAMILY}', sans-serif`,
                fontSize: isVertical ? 128 : 132,
                fontWeight: 900,
                lineHeight: 1.06,
                letterSpacing: '-0.03em',
                color: heroAccent,
                fontVariantNumeric: 'tabular-nums',
                transform: `translateY(${(1 - metricEnter) * 105}%)`,
                opacity: metricEnter > 0.02 ? 1 : 0,
              }}
            >
              {highlightMetric}
            </div>
          </div>
        ) : null}

        {/* Editorial Headline */}
        <div style={{ overflow: 'hidden', paddingTop: 8, paddingBottom: 8 }}>
          <h1
            style={{
              margin: 0,
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: isVertical ? 66 : 70,
              fontWeight: 900,
              lineHeight: 1.16,
              letterSpacing: '-0.02em',
              color: palette.ink,
              transform: `translateY(${(1 - headlineEnter) * 105}%)`,
              opacity: headlineEnter > 0.02 ? 1 : 0,
            }}
          >
            {headline}
          </h1>
        </div>

        {/* Crisp Horizontal Rule */}
        <div
          style={{
            width: ruleWidth,
            height: 4,
            backgroundColor: palette.hairline,
          }}
        />

        {/* Supporting Subline */}
        {subline ? (
          <div
            style={{
              fontSize: isVertical ? 34 : 30,
              fontWeight: 500,
              lineHeight: 1.38,
              color: palette.muted,
              opacity: subEnter,
              transform: `translateY(${(1 - subEnter) * 16}px)`,
              maxWidth: isVertical ? '100%' : 1140,
            }}
          >
            {subline}
          </div>
        ) : null}
      </div>
    </EditorialCanvas>
  );
};
