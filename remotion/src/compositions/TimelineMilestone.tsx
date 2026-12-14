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

export type MilestoneItem = {
  year: string;
  title: string;
  detail?: string;
  highlight?: boolean;
};

export type TimelineMilestoneProps = {
  heading: string;
  milestones: MilestoneItem[];
  accentColor?: string;
  theme?: BroadcastThemeName | string;
};

export const TimelineMilestone: React.FC<TimelineMilestoneProps> = ({
  heading,
  milestones,
  accentColor = 'terracotta',
  theme = 'editorial_print',
}) => {
  ensureLocalVietnameseFonts();
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const isVertical = height > width;
  const palette = getPalette(theme);
  const heroAccent = resolveAccent(palette, accentColor);

  const headEnter = interpolate(frame, [0, Math.round(0.4 * fps)], [0, 1], {
    easing: EDITORIAL_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const visibleItems = milestones.slice(0, isVertical ? 4 : 5);
  const lineProgress = interpolate(
    frame,
    [Math.round(0.14 * fps), Math.round(0.8 * fps)],
    [0, 100],
    {
      easing: EDITORIAL_ENTER,
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    }
  );

  return (
    <EditorialCanvas
      theme={theme}
      mastheadLeft="DÒNG THỜI GIAN THỂ CHẾ"
      stripColor={heroAccent}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: isVertical ? 34 : 36 }}>
        {/* Header */}
        <div
          style={{
            borderTop: `3px solid ${palette.ink}`,
            paddingTop: 20,
            overflow: 'hidden',
          }}
        >
          <h2
            style={{
              margin: 0,
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: isVertical ? 54 : 56,
              fontWeight: 900,
              lineHeight: 1.16,
              letterSpacing: '-0.02em',
              color: palette.ink,
              transform: `translateY(${(1 - headEnter) * 105}%)`,
              opacity: headEnter > 0.02 ? 1 : 0,
            }}
          >
            {heading}
          </h2>
        </div>

        {isVertical ? (
          <div style={{ position: 'relative', paddingLeft: 40 }}>
            {/* Spine rule */}
            <div
              style={{
                position: 'absolute',
                left: 10,
                top: 18,
                width: 2,
                height: `${lineProgress}%`,
                maxHeight: 'calc(100% - 36px)',
                backgroundColor: palette.hairline,
              }}
            />
            <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
              {visibleItems.map((m, idx) => {
                const startF = Math.round((0.18 + idx * 0.14) * fps);
                const endF = startF + Math.round(0.38 * fps);
                const itemEnter = interpolate(frame, [startF, endF], [0, 1], {
                  easing: EDITORIAL_ENTER,
                  extrapolateLeft: 'clamp',
                  extrapolateRight: 'clamp',
                });

                return (
                  <div
                    key={`${m.year}-${idx}`}
                    style={{
                      position: 'relative',
                      opacity: itemEnter,
                      transform: `translateX(${(1 - itemEnter) * 24}px)`,
                      backgroundColor: m.highlight ? palette.bgSubtle : 'transparent',
                      borderLeft: m.highlight
                        ? `4px solid ${heroAccent}`
                        : `1px solid ${palette.hairline}`,
                      borderBottom: `1px solid ${palette.hairline}`,
                      padding: m.highlight ? '22px 26px' : '16px 24px',
                    }}
                  >
                    {/* Crisp square node marker */}
                    <div
                      style={{
                        position: 'absolute',
                        left: m.highlight ? -38 : -35,
                        top: 28,
                        width: 10,
                        height: 10,
                        backgroundColor: m.highlight ? heroAccent : palette.muted,
                      }}
                    />
                    <div
                      style={{
                        fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                        fontSize: 22,
                        fontWeight: 700,
                        letterSpacing: '0.06em',
                        color: m.highlight ? heroAccent : palette.cobalt,
                        marginBottom: 8,
                      }}
                    >
                      {m.year}
                    </div>
                    <div
                      style={{
                        fontSize: 34,
                        fontWeight: 800,
                        lineHeight: 1.24,
                        color: palette.ink,
                      }}
                    >
                      {m.title}
                    </div>
                    {m.detail ? (
                      <div
                        style={{
                          fontSize: 26,
                          fontWeight: 500,
                          lineHeight: 1.34,
                          color: palette.muted,
                          marginTop: 8,
                        }}
                      >
                        {m.detail}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        ) : (
          <div style={{ position: 'relative', paddingTop: 28 }}>
            <div
              style={{
                position: 'absolute',
                top: 28,
                left: 0,
                width: `${lineProgress}%`,
                height: 2,
                backgroundColor: palette.hairline,
              }}
            />
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: `repeat(${Math.max(1, visibleItems.length)}, 1fr)`,
                gap: 24,
                paddingTop: 26,
              }}
            >
              {visibleItems.map((m, idx) => {
                const startF = Math.round((0.18 + idx * 0.12) * fps);
                const endF = startF + Math.round(0.38 * fps);
                const itemEnter = interpolate(frame, [startF, endF], [0, 1], {
                  easing: EDITORIAL_ENTER,
                  extrapolateLeft: 'clamp',
                  extrapolateRight: 'clamp',
                });

                return (
                  <div
                    key={`${m.year}-${idx}`}
                    style={{
                      position: 'relative',
                      opacity: itemEnter,
                      transform: `translateY(${(1 - itemEnter) * 20}px)`,
                      backgroundColor: m.highlight ? palette.bgSubtle : 'transparent',
                      borderTop: m.highlight
                        ? `4px solid ${heroAccent}`
                        : `1px solid ${palette.hairline}`,
                      padding: '22px 20px',
                    }}
                  >
                    <div
                      style={{
                        fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                        fontSize: 22,
                        fontWeight: 700,
                        color: m.highlight ? heroAccent : palette.cobalt,
                        marginBottom: 10,
                      }}
                    >
                      {m.year}
                    </div>
                    <div
                      style={{
                        fontSize: 28,
                        fontWeight: 800,
                        lineHeight: 1.24,
                        color: palette.ink,
                      }}
                    >
                      {m.title}
                    </div>
                    {m.detail ? (
                      <div
                        style={{
                          fontSize: 21,
                          fontWeight: 500,
                          lineHeight: 1.35,
                          color: palette.muted,
                          marginTop: 10,
                        }}
                      >
                        {m.detail}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </EditorialCanvas>
  );
};
