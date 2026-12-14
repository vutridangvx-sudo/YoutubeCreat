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

export type ComparisonBarItem = {
  label: string;
  value: number;
  displayValue?: string;
  highlight?: boolean;
};

export type MetricCounterProps = {
  label: string;
  targetValue: number;
  decimals?: number;
  prefix?: string;
  suffix?: string;
  sublabel?: string;
  sourceNote?: string;
  accentColor?: string;
  theme?: BroadcastThemeName | string;
  bars?: ComparisonBarItem[];
};

function formatViNumber(val: number, decimals: number): string {
  const fixed = val.toFixed(Math.max(0, decimals));
  const [intPart, decPart] = fixed.split('.');
  const withSep = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  return decPart !== undefined ? `${withSep},${decPart}` : withSep;
}

export const MetricCounter: React.FC<MetricCounterProps> = ({
  label,
  targetValue,
  decimals = 0,
  prefix = '',
  suffix = '',
  sublabel = '',
  sourceNote = '',
  accentColor = 'terracotta',
  theme = 'editorial_print',
  bars = [],
}) => {
  ensureLocalVietnameseFonts();
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const isVertical = height > width;
  const palette = getPalette(theme);
  const heroAccent = resolveAccent(palette, accentColor);

  const labelEnter = interpolate(frame, [0, Math.round(0.36 * fps)], [0, 1], {
    easing: EDITORIAL_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const countProgress = interpolate(
    frame,
    [Math.round(0.1 * fps), Math.round(0.85 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );

  const subEnter = interpolate(
    frame,
    [Math.round(0.26 * fps), Math.round(0.62 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );

  const currentVal = targetValue * countProgress;
  const maxBar = bars.reduce((m, b) => Math.max(m, b.value), 1);

  return (
    <EditorialCanvas
      theme={theme}
      mastheadLeft="SỐ LIỆU THỰC CHỨNG"
      stripColor={heroAccent}
    >
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          gap: isVertical ? 26 : 22,
          borderTop: `3px solid ${palette.ink}`,
          paddingTop: isVertical ? 28 : 22,
        }}
      >
        {/* Label masked slide */}
        <div style={{ overflow: 'hidden', paddingTop: 4, paddingBottom: 4 }}>
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: isVertical ? 24 : 20,
              fontWeight: 700,
              letterSpacing: '0.09em',
              textTransform: 'uppercase',
              color: palette.muted,
              transform: `translateY(${(1 - labelEnter) * 110}%)`,
              opacity: labelEnter > 0.02 ? 1 : 0,
            }}
          >
            {label}
          </div>
        </div>

        {/* Hero metric */}
        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: isVertical ? 124 : 118,
            fontWeight: 900,
            lineHeight: 1.08,
            letterSpacing: '-0.025em',
            color: heroAccent,
            fontVariantNumeric: 'tabular-nums',
            opacity: countProgress > 0.01 ? 1 : 0,
            transform: `translateY(${(1 - countProgress) * 18}px)`,
          }}
        >
          {prefix}
          {formatViNumber(currentVal, decimals)}
          {suffix}
        </div>

        {sublabel ? (
          <div
            style={{
              fontSize: isVertical ? 34 : 30,
              fontWeight: 600,
              lineHeight: 1.32,
              color: palette.ink,
              opacity: subEnter,
              transform: `translateY(${(1 - subEnter) * 14}px)`,
              maxWidth: isVertical ? '100%' : '82%',
            }}
          >
            {sublabel}
          </div>
        ) : null}

        {/* Editorial Horizontal Bars */}
        {bars.length > 0 ? (
          <div
            style={{
              marginTop: isVertical ? 14 : 10,
              paddingTop: isVertical ? 26 : 20,
              borderTop: `1px solid ${palette.hairline}`,
              display: 'flex',
              flexDirection: 'column',
              gap: isVertical ? 24 : 18,
            }}
          >
            {bars.slice(0, 4).map((bar, idx) => {
              const barStart = Math.round((0.36 + idx * 0.14) * fps);
              const barEnd = barStart + Math.round(0.45 * fps);
              const barFill = interpolate(frame, [barStart, barEnd], [0, 1], {
                easing: EDITORIAL_ENTER,
                extrapolateLeft: 'clamp',
                extrapolateRight: 'clamp',
              });
              const pct = Math.max(4, Math.min(100, (bar.value / maxBar) * 100)) * barFill;
              const barColor = bar.highlight ? heroAccent : palette.cobalt;

              return (
                <div
                  key={`${bar.label}-${idx}`}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 10,
                    opacity: barFill > 0.02 ? 1 : 0,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'baseline',
                      gap: 16,
                    }}
                  >
                    <span
                      style={{
                        fontSize: isVertical ? 27 : 23,
                        fontWeight: bar.highlight ? 800 : 600,
                        lineHeight: 1.25,
                        color: bar.highlight ? palette.ink : palette.muted,
                      }}
                    >
                      {bar.label}
                    </span>
                    <span
                      style={{
                        fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                        fontSize: isVertical ? 27 : 23,
                        fontWeight: 700,
                        color: bar.highlight ? heroAccent : palette.ink,
                        fontVariantNumeric: 'tabular-nums',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {bar.displayValue ?? formatViNumber(bar.value, decimals)}
                    </span>
                  </div>
                  <div
                    style={{
                      width: '100%',
                      height: isVertical ? 20 : 18,
                      backgroundColor: palette.bgSubtle,
                      borderRadius: 2,
                      overflow: 'hidden',
                    }}
                  >
                    <div
                      style={{
                        width: `${pct}%`,
                        height: '100%',
                        backgroundColor: barColor,
                        borderRadius: 2,
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        ) : null}

        {sourceNote ? (
          <div
            style={{
              marginTop: 8,
              paddingTop: 14,
              borderTop: `1px solid ${palette.hairline}`,
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: isVertical ? 20 : 17,
              fontWeight: 500,
              color: palette.muted,
              opacity: subEnter,
            }}
          >
            {sourceNote}
          </div>
        ) : null}
      </div>
    </EditorialCanvas>
  );
};
