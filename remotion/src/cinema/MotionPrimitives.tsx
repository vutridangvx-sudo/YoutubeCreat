import React from 'react';
import {
  AbsoluteFill,
  Easing,
  Img,
  OffthreadVideo,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { FONT_FAMILY, MONO_FONT_FAMILY } from '../fonts';
import { SubtitleCue } from './cuDamThepSubtitles';

export const CUT_ENTER = Easing.bezier(0.16, 1, 0.3, 1);
export const CUT_EXIT = Easing.bezier(0.7, 0, 0.84, 0);

export type TransitionType = 'cut' | 'whip-left' | 'whip-up' | 'zoom-in' | 'zoom-out';

export type SceneCutWrapperProps = {
  durationInFrames: number;
  enterType?: TransitionType;
  exitType?: TransitionType;
  children: React.ReactNode;
};

export const SceneCutWrapper: React.FC<SceneCutWrapperProps> = ({
  durationInFrames,
  enterType = 'cut',
  exitType = 'cut',
  children,
}) => {
  const frame = useCurrentFrame();
  const enterFrames = 10;
  const exitFrames = 8;

  const enterP =
    enterType === 'cut'
      ? 1
      : interpolate(frame, [0, enterFrames], [0, 1], {
          easing: CUT_ENTER,
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });

  const exitStart = Math.max(enterFrames, durationInFrames - exitFrames);
  const exitP =
    exitType === 'cut'
      ? 0
      : interpolate(frame, [exitStart, durationInFrames], [0, 1], {
          easing: CUT_EXIT,
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });

  let tx = 0;
  let ty = 0;
  let sc = 1;
  let opacity = 1;

  if (enterType === 'whip-left' && frame < enterFrames) {
    tx += (1 - enterP) * 200;
    opacity *= interpolate(enterP, [0, 1], [0.35, 1]);
  } else if (enterType === 'whip-up' && frame < enterFrames) {
    ty += (1 - enterP) * 200;
    opacity *= interpolate(enterP, [0, 1], [0.35, 1]);
  } else if (enterType === 'zoom-in' && frame < enterFrames) {
    sc *= interpolate(enterP, [0, 1], [0.9, 1.0]);
    opacity *= interpolate(enterP, [0, 1], [0.35, 1]);
  } else if (enterType === 'zoom-out' && frame < enterFrames) {
    sc *= interpolate(enterP, [0, 1], [1.14, 1.0]);
    opacity *= interpolate(enterP, [0, 1], [0.35, 1]);
  }

  if (exitType === 'whip-left' && frame >= exitStart) {
    tx -= exitP * 200;
    opacity *= interpolate(exitP, [0, 0.85, 1], [1, 0.25, 0], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
  } else if (exitType === 'whip-up' && frame >= exitStart) {
    ty -= exitP * 200;
    opacity *= interpolate(exitP, [0, 0.85, 1], [1, 0.25, 0], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
  } else if (exitType === 'zoom-in' && frame >= exitStart) {
    sc *= interpolate(exitP, [0, 1], [1.0, 1.14]);
    opacity *= interpolate(exitP, [0, 0.85, 1], [1, 0.25, 0], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
  } else if (exitType === 'zoom-out' && frame >= exitStart) {
    sc *= interpolate(exitP, [0, 1], [1.0, 0.9]);
    opacity *= interpolate(exitP, [0, 0.85, 1], [1, 0.25, 0], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
  }

  return (
    <AbsoluteFill
      style={{
        backgroundColor: '#111110',
        overflow: 'hidden',
        opacity,
        transform: `translate3d(${tx}px, ${ty}px, 0) scale(${sc})`,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

export type FullBleedBrollProps = {
  src: string;
  durationInFrames: number;
  scaleFrom?: number;
  scaleTo?: number;
  panXFrom?: number;
  panXTo?: number;
  brightness?: number;
  contrast?: number;
  saturate?: number;
  blurPx?: number;
  tintOverlay?: string;
};

export const FullBleedBroll: React.FC<FullBleedBrollProps> = ({
  src,
  durationInFrames,
  scaleFrom = 1.03,
  scaleTo = 1.1,
  panXFrom = 0,
  panXTo = 0,
  brightness = 0.78,
  contrast = 1.08,
  saturate = 0.88,
  blurPx = 0,
  tintOverlay = 'rgba(12, 12, 11, 0.26)',
}) => {
  const frame = useCurrentFrame();
  const progress = interpolate(frame, [0, Math.max(1, durationInFrames)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const scale = interpolate(progress, [0, 1], [scaleFrom, scaleTo]);
  const panX = interpolate(progress, [0, 1], [panXFrom, panXTo]);

  return (
    <AbsoluteFill style={{ overflow: 'hidden', backgroundColor: '#111110' }}>
      <div
        style={{
          position: 'absolute',
          inset: -24,
          filter: blurPx > 0 ? `blur(${blurPx}px)` : undefined,
        }}
      >
        <div
          style={{
            width: '100%',
            height: '100%',
            transform: `translate3d(${panX}px, 0, 0) scale(${scale})`,
            filter: `brightness(${brightness}) contrast(${contrast}) saturate(${saturate})`,
          }}
        >
          <OffthreadVideo
            src={staticFile(src)}
            muted
            volume={0}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'cover',
            }}
          />
        </div>
      </div>
      {tintOverlay ? (
        <AbsoluteFill style={{ backgroundColor: tintOverlay, pointerEvents: 'none' }} />
      ) : null}
    </AbsoluteFill>
  );
};

export type ArchivalPhotoCutoutProps = {
  src: string;
  durationInFrames: number;
  sourceLabel?: string;
  caption?: string;
  rotateDeg?: number;
  widthPx?: number;
  topPx?: number;
  leftPx?: number;
  enterFrame?: number;
  highlighterFrame?: number;
  stampText?: string;
  stampFrame?: number;
  stampColor?: string;
};

export const ArchivalPhotoCutout: React.FC<ArchivalPhotoCutoutProps> = ({
  src,
  durationInFrames,
  sourceLabel = 'TƯ LIỆU LƯU TRỮ',
  caption = '',
  rotateDeg = -2.2,
  widthPx = 860,
  topPx = 280,
  leftPx = 110,
  enterFrame = 4,
  highlighterFrame = 18,
  stampText = '',
  stampFrame = 45,
  stampColor = '#C83E2B',
}) => {
  const frame = useCurrentFrame();

  const enterP = interpolate(frame, [enterFrame, enterFrame + 14], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const drift = interpolate(frame, [0, Math.max(1, durationInFrames)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const driftScale = interpolate(drift, [0, 1], [1.0, 1.045]);
  const driftRot = rotateDeg + interpolate(drift, [0, 1], [0, rotateDeg >= 0 ? 1.1 : -1.1]);
  const translateY = interpolate(enterP, [0, 1], [64, 0]);

  const highlightW = caption
    ? interpolate(frame, [highlighterFrame, highlighterFrame + 14], [0, 100], {
        easing: CUT_ENTER,
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
      })
    : 0;

  const stampP = stampText
    ? interpolate(frame, [stampFrame, stampFrame + 8], [0, 1], {
        easing: CUT_ENTER,
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
      })
    : 0;

  const shakeX =
    stampText && frame >= stampFrame + 6 && frame <= stampFrame + 11
      ? Math.sin((frame - stampFrame) * 2.8) * 6
      : 0;

  return (
    <div
      style={{
        position: 'absolute',
        top: topPx,
        left: leftPx,
        width: widthPx,
        opacity: enterP,
        transform: `translate3d(${shakeX}px, ${translateY}px, 0) rotate(${driftRot}deg) scale(${driftScale})`,
        transformOrigin: 'center center',
      }}
    >
      {/* Top Archival Tag */}
      <div
        style={{
          display: 'inline-block',
          backgroundColor: '#181A1C',
          color: '#EDE9DF',
          fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
          fontSize: 19,
          fontWeight: 700,
          letterSpacing: '0.09em',
          padding: '6px 14px',
          marginBottom: -2,
        }}
      >
        {sourceLabel}
      </div>

      {/* Archival Print Card */}
      <div
        style={{
          backgroundColor: '#F3EFE6',
          padding: 12,
          boxShadow: '0 28px 65px rgba(0, 0, 0, 0.58)',
          position: 'relative',
        }}
      >
        <div style={{ width: '100%', aspectRatio: '16 / 9', overflow: 'hidden', position: 'relative' }}>
          <Img
            src={staticFile(src)}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'cover',
              display: 'block',
            }}
          />

          {/* Bold Red/Gold Editorial Stamp */}
          {stampText && frame >= stampFrame ? (
            <div
              style={{
                position: 'absolute',
                right: 26,
                bottom: 24,
                border: `5px solid ${stampColor}`,
                backgroundColor: 'rgba(243, 239, 230, 0.92)',
                color: stampColor,
                fontFamily: `'${FONT_FAMILY}', sans-serif`,
                fontSize: 34,
                fontWeight: 900,
                letterSpacing: '0.05em',
                padding: '8px 20px',
                transform: `rotate(-5deg) scale(${interpolate(stampP, [0, 1], [1.7, 1.0])})`,
                opacity: stampP,
                boxShadow: '0 8px 24px rgba(0,0,0,0.35)',
              }}
            >
              {stampText}
            </div>
          ) : null}
        </div>

        {/* Optional Highlighter Caption Strip */}
        {caption ? (
          <div
            style={{
              marginTop: 10,
              padding: '6px 8px',
              position: 'relative',
              display: 'inline-block',
            }}
          >
            <div
              style={{
                position: 'absolute',
                left: 0,
                top: 4,
                bottom: 4,
                width: `${highlightW}%`,
                backgroundColor: '#E8C547',
                zIndex: 0,
              }}
            />
            <span
              style={{
                position: 'relative',
                zIndex: 1,
                fontFamily: `'${FONT_FAMILY}', sans-serif`,
                fontSize: 25,
                fontWeight: 800,
                color: '#181A1C',
              }}
            >
              {caption}
            </span>
          </div>
        ) : null}
      </div>
    </div>
  );
};

const HIGHLIGHT_TOKENS = [
  '500 tỷ',
  '38,5 tỷ',
  '86.745 tỷ',
  '25 đồng',
  '$80 tỷ',
  '80 tỷ đô la',
  '23%',
  '23 phần trăm',
  '0 đồng',
  '21/03/2025',
  '18 ông lớn',
  'phá sản',
  '83M',
  '1965',
  '2008',
  '2009',
  '2018',
];

function renderHighlightedText(text: string): React.ReactNode {
  const escaped = HIGHLIGHT_TOKENS.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const re = new RegExp(`(${escaped.join('|')})`, 'gi');
  const parts = text.split(re);
  return parts.map((part, idx) => {
    const isHit = HIGHLIGHT_TOKENS.some((tok) => tok.toLowerCase() === part.toLowerCase());
    if (isHit) {
      return (
        <span key={idx} style={{ color: '#F2C14E' }}>
          {part}
        </span>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export const BroadcastSubtitles: React.FC<{ cues: SubtitleCue[] }> = ({ cues }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sec = frame / fps;
  const active = cues.find((c) => sec >= c.startSec && sec <= c.endSec);

  if (!active) {
    return null;
  }

  return (
    <div
      style={{
        position: 'absolute',
        left: 56,
        right: 56,
        bottom: 265,
        display: 'flex',
        justifyContent: 'center',
        pointerEvents: 'none',
        zIndex: 30,
      }}
    >
      <div
        style={{
          backgroundColor: 'rgba(14, 14, 13, 0.78)',
          border: '1px solid rgba(237, 233, 223, 0.14)',
          borderRadius: 6,
          padding: '10px 22px',
          textAlign: 'center',
          maxWidth: 940,
          boxShadow: '0 10px 28px rgba(0, 0, 0, 0.45)',
        }}
      >
        <span
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: 44,
            fontWeight: 800,
            lineHeight: 1.28,
            color: '#F8F6F0',
            textShadow: '0 2px 6px rgba(0, 0, 0, 0.65)',
          }}
        >
          {renderHighlightedText(active.text)}
        </span>
      </div>
    </div>
  );
};

const GRAIN_URI =
  "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180' viewBox='0 0 180 180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='180' height='180' filter='url(%23n)' opacity='0.55'/%3E%3C/svg%3E\")";

export const CinemaChrome: React.FC<{ chapterLabel: string }> = ({ chapterLabel }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const progressPct = Math.min(100, Math.max(0, (frame / Math.max(1, durationInFrames - 1)) * 100));

  return (
    <AbsoluteFill style={{ pointerEvents: 'none', zIndex: 40 }}>
      {/* Soft Cinema Vignette */}
      <AbsoluteFill
        style={{
          background:
            'radial-gradient(ellipse 90% 85% at 50% 48%, transparent 56%, rgba(0, 0, 0, 0.36) 100%)',
        }}
      />

      {/* Subtle Monochrome Optical Grain */}
      <AbsoluteFill
        style={{
          backgroundImage: GRAIN_URI,
          backgroundRepeat: 'repeat',
          opacity: 0.045,
          mixBlendMode: 'overlay',
        }}
      />

      {/* Top Progress Bar */}
      <div
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          right: 0,
          height: 5,
          backgroundColor: 'rgba(255, 255, 255, 0.14)',
        }}
      >
        <div
          style={{
            width: `${progressPct}%`,
            height: '100%',
            backgroundColor: '#D8A23A',
          }}
        />
      </div>

      {/* Top Masthead: Left Chapter Tag + Right Single Watermark */}
      <div
        style={{
          position: 'absolute',
          top: 56,
          left: 48,
          right: 48,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <div
          style={{
            backgroundColor: 'rgba(16, 16, 15, 0.72)',
            borderLeft: '4px solid #D8A23A',
            padding: '6px 14px',
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 18,
            fontWeight: 700,
            letterSpacing: '0.09em',
            color: '#EDE9DF',
          }}
        >
          {chapterLabel}
        </div>

        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 20,
            fontWeight: 700,
            letterSpacing: '0.06em',
            color: 'rgba(237, 233, 223, 0.88)',
            textShadow: '0 2px 8px rgba(0,0,0,0.75)',
          }}
        >
          @GocNhinCuaVu
        </div>
      </div>
    </AbsoluteFill>
  );
};
