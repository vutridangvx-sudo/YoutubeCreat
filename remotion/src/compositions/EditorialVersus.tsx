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

export type EditorialVersusProps = {
  kicker?: string;
  title: string;
  leftTag: string;
  leftValue: string;
  leftSub?: string;
  leftAccent?: string;
  rightTag: string;
  rightValue: string;
  rightSub?: string;
  rightAccent?: string;
  takeaway?: string;
  sourceNote?: string;
  theme?: BroadcastThemeName | string;
};

export const EditorialVersus: React.FC<EditorialVersusProps> = ({
  kicker = 'ĐỐI CHIẾU THỰC TẾ',
  title,
  leftTag,
  leftValue,
  leftSub = '',
  leftAccent = 'teal',
  rightTag,
  rightValue,
  rightSub = '',
  rightAccent = 'terracotta',
  takeaway = '',
  sourceNote = '',
  theme = 'editorial_print',
}) => {
  ensureLocalVietnameseFonts();
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const isVertical = height > width;
  const palette = getPalette(theme);

  const leftColor = resolveAccent(palette, leftAccent);
  const rightColor = resolveAccent(palette, rightAccent);

  const titleEnter = interpolate(frame, [0, Math.round(0.36 * fps)], [0, 1], {
    easing: EDITORIAL_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  // Left card enters first
  const leftEnter = interpolate(
    frame,
    [Math.round(0.14 * fps), Math.round(0.5 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );

  // Brief ~0.25s stillness beat before Right card reveals
  const rightEnter = interpolate(
    frame,
    [Math.round(0.45 * fps), Math.round(0.82 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );

  const takeawayEnter = interpolate(
    frame,
    [Math.round(0.75 * fps), Math.round(1.1 * fps)],
    [0, 1],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );

  const renderPanel = (
    tag: string,
    val: string,
    sub: string,
    accent: string,
    progress: number
  ) => (
    <div
      style={{
        backgroundColor: palette.bgSubtle,
        borderLeft: `5px solid ${accent}`,
        borderTop: `1px solid ${palette.hairline}`,
        borderRight: `1px solid ${palette.hairline}`,
        borderBottom: `1px solid ${palette.hairline}`,
        padding: isVertical ? '28px 30px' : '32px 34px',
        display: 'flex',
        flexDirection: 'column',
        gap: isVertical ? 16 : 14,
        opacity: progress,
        transform: `translateY(${(1 - progress) * 20}px)`,
      }}
    >
      <div
        style={{
          fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
          fontSize: isVertical ? 22 : 19,
          fontWeight: 700,
          letterSpacing: '0.09em',
          textTransform: 'uppercase',
          color: palette.muted,
          marginBottom: 4,
        }}
      >
        {tag}
      </div>
      <div
        style={{
          fontFamily: `'${FONT_FAMILY}', sans-serif`,
          fontSize: isVertical ? 64 : 62,
          fontWeight: 900,
          lineHeight: 1.2,
          letterSpacing: '-0.02em',
          color: accent,
          fontVariantNumeric: 'tabular-nums',
        }}
      >
        {val}
      </div>
      {sub ? (
        <div
          style={{
            fontSize: isVertical ? 28 : 24,
            fontWeight: 500,
            lineHeight: 1.32,
            color: palette.ink,
          }}
        >
          {sub}
        </div>
      ) : null}
    </div>
  );

  return (
    <EditorialCanvas
      theme={theme}
      mastheadLeft={kicker}
      stripColor={rightColor}
    >
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          gap: isVertical ? 24 : 26,
          borderTop: `3px solid ${palette.ink}`,
          paddingTop: isVertical ? 24 : 20,
        }}
      >
        {/* Title */}
        <div style={{ overflow: 'hidden', paddingTop: 6, paddingBottom: 6 }}>
          <h2
            style={{
              margin: 0,
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: isVertical ? 50 : 52,
              fontWeight: 900,
              lineHeight: 1.16,
              letterSpacing: '-0.02em',
              color: palette.ink,
              transform: `translateY(${(1 - titleEnter) * 105}%)`,
              opacity: titleEnter > 0.02 ? 1 : 0,
            }}
          >
            {title}
          </h2>
        </div>

        {/* Comparison Grid */}
        {isVertical ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            {renderPanel(leftTag, leftValue, leftSub, leftColor, leftEnter)}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 14,
                opacity: rightEnter,
              }}
            >
              <div style={{ flex: 1, height: 1, backgroundColor: palette.hairline }} />
              <span
                style={{
                  fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                  fontSize: 20,
                  fontWeight: 700,
                  letterSpacing: '0.14em',
                  color: palette.muted,
                  padding: '4px 12px',
                  border: `1px solid ${palette.hairline}`,
                }}
              >
                VS
              </span>
              <div style={{ flex: 1, height: 1, backgroundColor: palette.hairline }} />
            </div>
            {renderPanel(rightTag, rightValue, rightSub, rightColor, rightEnter)}
          </div>
        ) : (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: '1fr auto 1fr',
              alignItems: 'stretch',
              gap: 20,
            }}
          >
            {renderPanel(leftTag, leftValue, leftSub, leftColor, leftEnter)}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                opacity: rightEnter,
              }}
            >
              <span
                style={{
                  fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                  fontSize: 20,
                  fontWeight: 700,
                  letterSpacing: '0.12em',
                  color: palette.muted,
                  padding: '8px 12px',
                  border: `1px solid ${palette.hairline}`,
                }}
              >
                VS
              </span>
            </div>
            {renderPanel(rightTag, rightValue, rightSub, rightColor, rightEnter)}
          </div>
        )}

        {/* Takeaway Callout */}
        {takeaway ? (
          <div
            style={{
              borderLeft: `4px solid ${palette.navy}`,
              backgroundColor: palette.isDark ? palette.navy : palette.bgSubtle,
              padding: isVertical ? '18px 24px' : '16px 24px',
              fontSize: isVertical ? 28 : 24,
              fontWeight: 700,
              lineHeight: 1.32,
              color: palette.ink,
              opacity: takeawayEnter,
              transform: `translateY(${(1 - takeawayEnter) * 14}px)`,
            }}
          >
            {takeaway}
          </div>
        ) : null}

        {sourceNote ? (
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: isVertical ? 19 : 17,
              fontWeight: 500,
              color: palette.muted,
              opacity: takeawayEnter,
            }}
          >
            {sourceNote}
          </div>
        ) : null}
      </div>
    </EditorialCanvas>
  );
};
