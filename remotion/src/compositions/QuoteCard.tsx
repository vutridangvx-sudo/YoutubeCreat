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

export type QuoteWordTiming = {
  word: string;
  start: number;
  end: number;
};

export type QuoteCardProps = {
  quote: string;
  author?: string;
  role?: string;
  accentColor?: string;
  theme?: BroadcastThemeName | string;
  words?: QuoteWordTiming[];
};

export const QuoteCard: React.FC<QuoteCardProps> = ({
  quote,
  author = '',
  role = '',
  accentColor = 'ochre',
  theme = 'editorial_print',
  words = [],
}) => {
  ensureLocalVietnameseFonts();
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const isVertical = height > width;
  const palette = getPalette(theme);
  const heroAccent = resolveAccent(palette, accentColor);
  const currentSec = frame / fps;

  const enter = interpolate(frame, [0, Math.round(0.45 * fps)], [0, 1], {
    easing: EDITORIAL_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const tokens: Array<{ text: string; active: boolean; past: boolean }> =
    words.length > 0
      ? words.map((w) => ({
          text: w.word,
          active: currentSec >= w.start && currentSec <= w.end,
          past: currentSec > w.end,
        }))
      : quote.split(/\s+/).filter(Boolean).map((tok, idx, arr) => {
          const progressIdx = interpolate(
            frame,
            [Math.round(0.2 * fps), Math.max(Math.round(0.5 * fps), durationInFrames - Math.round(0.4 * fps))],
            [0, arr.length],
            {
              easing: EDITORIAL_ENTER,
              extrapolateLeft: 'clamp',
              extrapolateRight: 'clamp',
            }
          );
          return {
            text: tok,
            active: idx <= progressIdx && idx + 1 > progressIdx,
            past: idx + 1 <= progressIdx,
          };
        });

  return (
    <EditorialCanvas
      theme={theme}
      mastheadLeft="TRÍCH DẪN ĐỘC LẬP"
      stripColor={heroAccent}
    >
      <div
        style={{
          borderLeft: `5px solid ${heroAccent}`,
          paddingLeft: isVertical ? 36 : 48,
          transform: `translateY(${(1 - enter) * 24}px)`,
          opacity: enter,
        }}
      >
        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: isVertical ? 88 : 96,
            fontWeight: 900,
            lineHeight: 0.72,
            color: heroAccent,
            marginBottom: 18,
          }}
        >
          “
        </div>

        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: isVertical ? 50 : 52,
            fontWeight: 800,
            lineHeight: 1.32,
            display: 'flex',
            flexWrap: 'wrap',
            gap: isVertical ? '10px 14px' : '12px 15px',
          }}
        >
          {tokens.map((t, idx) => (
            <span
              key={`${t.text}-${idx}`}
              style={{
                color: t.active
                  ? heroAccent
                  : t.past
                    ? palette.ink
                    : palette.muted,
                display: 'inline-block',
              }}
            >
              {t.text}
            </span>
          ))}
        </div>

        {(author || role) ? (
          <div
            style={{
              marginTop: 34,
              paddingTop: 18,
              borderTop: `1px solid ${palette.hairline}`,
            }}
          >
            {author ? (
              <div
                style={{
                  fontSize: isVertical ? 30 : 26,
                  fontWeight: 800,
                  color: palette.ink,
                }}
              >
                {author}
              </div>
            ) : null}
            {role ? (
              <div
                style={{
                  fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                  fontSize: isVertical ? 22 : 19,
                  fontWeight: 500,
                  color: palette.muted,
                  marginTop: 6,
                }}
              >
                {role}
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </EditorialCanvas>
  );
};
