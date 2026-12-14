import React from 'react';
import {
  AbsoluteFill,
  Audio,
  OffthreadVideo,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import {
  ArchivalPhotoCutout,
  BroadcastSubtitles,
  CUT_ENTER,
  CinemaChrome,
  FullBleedBroll,
  SceneCutWrapper,
} from '../cinema/MotionPrimitives';
import { CU_DAM_THEP_SUBTITLES } from '../cinema/cuDamThepSubtitles';
import { ensureLocalVietnameseFonts, FONT_FAMILY, MONO_FONT_FAMILY } from '../fonts';

const BASE = '_staging/cu_dam_thep';

const CHAPTER_MARKERS: Array<{ from: number; label: string }> = [
  { from: 0, label: '01 · Ụ NỔI 83M' },
  { from: 344, label: '02 · NỢ VINASHIN' },
  { from: 773, label: '03 · BÀI HỌC CHAEBOL' },
  { from: 1246, label: '04 · HỆ LỤY TÀI CHÍNH' },
  { from: 1680, label: '05 · GIẢI THỂ CMSC 2025' },
  { from: 2081, label: '06 · KỶ LUẬT THỊ TRƯỜNG' },
];

const SFX_EVENTS: Array<{ frame: number; file: string; volume: number }> = [
  { frame: 39, file: 'sfx/thump.wav', volume: 0.28 },
  { frame: 66, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 122, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 154, file: 'sfx/paper.wav', volume: 0.26 },
  { frame: 216, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 262, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 344, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 451, file: 'sfx/paper.wav', volume: 0.26 },
  { frame: 505, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 607, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 627, file: 'sfx/tick.wav', volume: 0.22 },
  { frame: 643, file: 'sfx/tick.wav', volume: 0.22 },
  { frame: 685, file: 'sfx/thump.wav', volume: 0.32 },
  { frame: 773, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 879, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 937, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 994, file: 'sfx/paper.wav', volume: 0.26 },
  { frame: 1123, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 1246, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 1334, file: 'sfx/paper.wav', volume: 0.26 },
  { frame: 1424, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 1496, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 1582, file: 'sfx/paper.wav', volume: 0.26 },
  { frame: 1634, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 1680, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 1704, file: 'sfx/paper.wav', volume: 0.24 },
  { frame: 1871, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 1911, file: 'sfx/thump.wav', volume: 0.30 },
  { frame: 2004, file: 'sfx/paper.wav', volume: 0.26 },
  { frame: 2081, file: 'sfx/whoosh.wav', volume: 0.24 },
  { frame: 2199, file: 'sfx/thump.wav', volume: 0.28 },
  { frame: 2262, file: 'sfx/thump.wav', volume: 0.28 },
];

const Beat01DockHook: React.FC = () => {
  const frame = useCurrentFrame();
  const yrP = interpolate(frame, [39, 48], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return (
    <SceneCutWrapper durationInFrames={130} enterType="cut" exitType="whip-left">
      <FullBleedBroll
        src={`${BASE}/broll/broll_rusty_ships.mp4`}
        durationInFrames={130}
        scaleFrom={1.04}
        scaleTo={1.12}
        brightness={0.62}
        contrast={1.12}
        saturate={0.75}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/u_noi_83m.jpg`}
        durationInFrames={130}
        sourceLabel="TƯ LIỆU · CẢNG GÒ DẦU"
        rotateDeg={-2.4}
        widthPx={880}
        topPx={285}
        leftPx={100}
        enterFrame={2}
        stampText="RÚT ĐĂNG KIỂM"
        stampFrame={66}
        stampColor="#C83E2B"
      />
      {frame >= 39 ? (
        <div
          style={{
            position: 'absolute',
            top: 860,
            left: 110,
            backgroundColor: '#141413',
            borderLeft: '6px solid #D8A23A',
            padding: '14px 28px',
            opacity: yrP,
            transform: `translateY(${(1 - yrP) * 28}px)`,
            boxShadow: '0 18px 40px rgba(0,0,0,0.5)',
          }}
        >
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 20,
              fontWeight: 700,
              color: '#9A968C',
              letterSpacing: '0.1em',
            }}
          >
            NĂM ĐÓNG TÀU
          </div>
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 72,
              fontWeight: 900,
              lineHeight: 1.08,
              color: '#D8A23A',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            1965
          </div>
        </div>
      ) : null}
    </SceneCutWrapper>
  );
};

const Beat02CostSurge: React.FC = () => {
  const frame = useCurrentFrame();
  const cardP = interpolate(frame, [6, 20], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const countP = interpolate(frame, [32, 74], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const val = Math.round(500 * countP);
  const arrowDash = interpolate(frame, [36, 76], [280, 0], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <SceneCutWrapper durationInFrames={102} enterType="whip-left" exitType="zoom-in">
      <FullBleedBroll
        src={`${BASE}/broll/broll_drydock_1.mp4`}
        durationInFrames={102}
        scaleFrom={1.03}
        scaleTo={1.11}
        panXFrom={12}
        panXTo={-16}
        brightness={0.68}
        contrast={1.1}
      />
      {/* Floating Cost Ledger Card over moving drydock */}
      <div
        style={{
          position: 'absolute',
          left: 72,
          right: 72,
          top: 320,
          backgroundColor: 'rgba(247, 245, 240, 0.95)',
          borderTop: '5px solid #B83B2E',
          padding: '32px 36px',
          opacity: cardP,
          transform: `translateY(${(1 - cardP) * 44}px)`,
          boxShadow: '0 28px 70px rgba(0,0,0,0.52)',
        }}
      >
        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 21,
            fontWeight: 700,
            color: '#5B616A',
            letterSpacing: '0.09em',
            marginBottom: 8,
          }}
        >
          TỔNG HÓA ĐƠN KÉO VỀ VIỆT NAM
        </div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 108,
              fontWeight: 900,
              lineHeight: 1.08,
              color: '#B83B2E',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            {val} TỶ
          </div>
          <svg width="200" height="110" viewBox="0 0 200 110">
            <path
              d="M 16 92 Q 86 78 168 18"
              fill="none"
              stroke="#B83B2E"
              strokeWidth="7"
              strokeLinecap="round"
              strokeDasharray="280"
              strokeDashoffset={arrowDash}
            />
            <polygon
              points="176,12 152,16 168,36"
              fill="#B83B2E"
              opacity={countP > 0.72 ? 1 : 0}
            />
          </svg>
        </div>
        <div
          style={{
            marginTop: 12,
            paddingTop: 12,
            borderTop: '1px solid #D4CEC2',
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: 28,
            fontWeight: 700,
            color: '#181A1C',
          }}
        >
          Đội giá từ một khối sắt phế liệu đã rút đăng kiểm
        </div>
      </div>
    </SceneCutWrapper>
  );
};

const Beat03BarDrop: React.FC = () => {
  const frame = useCurrentFrame();
  const panelP = interpolate(frame, [4, 18], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const bar1P = interpolate(frame, [10, 34], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const bar2P = interpolate(frame, [38, 62], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const dropArc = interpolate(frame, [46, 76], [340, 0], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const hlP = interpolate(frame, [66, 86], [0, 100], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <SceneCutWrapper durationInFrames={136} enterType="zoom-in" exitType="whip-up">
      <FullBleedBroll
        src={`${BASE}/broll/broll_drydock_2.mp4`}
        durationInFrames={136}
        scaleFrom={1.08}
        scaleTo={1.02}
        brightness={0.44}
        contrast={1.12}
        blurPx={4}
      />
      <div
        style={{
          position: 'absolute',
          left: 64,
          right: 64,
          top: 250,
          backgroundColor: 'rgba(247, 245, 240, 0.96)',
          borderTop: '5px solid #16263A',
          padding: '30px 34px',
          opacity: panelP,
          transform: `translateY(${(1 - panelP) * 32}px)`,
          boxShadow: '0 28px 70px rgba(0,0,0,0.58)',
        }}
      >
        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 20,
            fontWeight: 700,
            color: '#5B616A',
            letterSpacing: '0.09em',
          }}
        >
          ĐỐI CHIẾU ĐẤU GIÁ VINALINES (2016)
        </div>
        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: 42,
            fontWeight: 900,
            lineHeight: 1.18,
            color: '#181A1C',
            marginTop: 6,
            marginBottom: 18,
          }}
        >
          Bỏ 500 tỷ — Thu về 38,5 tỷ
        </div>

        {/* Live Animated SVG Bar Comparison */}
        <svg width="884" height="390" viewBox="0 0 884 390">
          <line x1="20" y1="330" x2="864" y2="330" stroke="#D4CEC2" strokeWidth="2" />
          {/* Bar 1: 500 tỷ */}
          <rect
            x="110"
            y={330 - 255 * bar1P}
            width="190"
            height={255 * bar1P}
            fill="#B83B2E"
            rx="2"
          />
          <text
            x="205"
            y={312 - 255 * bar1P}
            textAnchor="middle"
            fill="#B83B2E"
            fontFamily={FONT_FAMILY}
            fontWeight="900"
            fontSize="40"
            opacity={bar1P}
          >
            &gt;500 TỶ
          </text>
          <text
            x="205"
            y="366"
            textAnchor="middle"
            fill="#181A1C"
            fontFamily={MONO_FONT_FAMILY}
            fontWeight="700"
            fontSize="21"
          >
            TỔNG CHI PHÍ
          </text>

          {/* Bar 2: 38.5 tỷ */}
          <rect
            x="570"
            y={330 - 24 * bar2P}
            width="190"
            height={24 * bar2P}
            fill="#1D4E89"
            rx="2"
          />
          <text
            x="665"
            y={288 - 24 * bar2P}
            textAnchor="middle"
            fill="#1D4E89"
            fontFamily={FONT_FAMILY}
            fontWeight="900"
            fontSize="42"
            opacity={bar2P}
          >
            38,5 TỶ
          </text>
          <text
            x="665"
            y="366"
            textAnchor="middle"
            fill="#181A1C"
            fontFamily={MONO_FONT_FAMILY}
            fontWeight="700"
            fontSize="21"
          >
            ĐẤU GIÁ 2016
          </text>

          {/* Dashed drop arc */}
          <path
            d="M 275 88 Q 470 30 645 225"
            fill="none"
            stroke="#B83B2E"
            strokeWidth="4"
            strokeDasharray="10 8"
            strokeDashoffset={dropArc}
            opacity={bar2P}
          />
          <rect
            x="385"
            y="78"
            width="170"
            height="48"
            fill="#B83B2E"
            rx="2"
            opacity={bar2P > 0.5 ? 1 : 0}
          />
          <text
            x="470"
            y="110"
            textAnchor="middle"
            fill="#F7F5F0"
            fontFamily={MONO_FONT_FAMILY}
            fontWeight="700"
            fontSize="24"
            opacity={bar2P > 0.5 ? 1 : 0}
          >
            -92,3%
          </text>
        </svg>

        {/* Matte yellow highlighter wipe */}
        <div style={{ marginTop: 14, position: 'relative', display: 'inline-block', padding: '8px 14px' }}>
          <div
            style={{
              position: 'absolute',
              inset: 0,
              width: `${hlP}%`,
              backgroundColor: '#E8C547',
            }}
          />
          <span
            style={{
              position: 'relative',
              zIndex: 1,
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 27,
              fontWeight: 900,
              color: '#181A1C',
            }}
          >
            ĐỔ 13 ĐỒNG · THU CHƯA ĐẦY 1 ĐỒNG
          </span>
        </div>
      </div>
    </SceneCutWrapper>
  );
};

const Beat04BreathingYard: React.FC = () => {
  const frame = useCurrentFrame();
  const tagP = interpolate(frame, [10, 24], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return (
    <SceneCutWrapper durationInFrames={97} enterType="whip-up" exitType="zoom-in">
      <FullBleedBroll
        src={`${BASE}/broll/broll_shipyard.mp4`}
        durationInFrames={97}
        scaleFrom={1.02}
        scaleTo={1.12}
        brightness={0.86}
        contrast={1.08}
        tintOverlay="rgba(10, 12, 14, 0.16)"
      />
      <div
        style={{
          position: 'absolute',
          left: 56,
          top: 220,
          backgroundColor: 'rgba(20, 20, 19, 0.85)',
          borderLeft: '5px solid #D8A23A',
          padding: '14px 24px',
          opacity: tagP,
          transform: `translateX(${(1 - tagP) * -28}px)`,
        }}
      >
        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 22,
            fontWeight: 700,
            color: '#D8A23A',
            letterSpacing: '0.09em',
          }}
        >
          HỒ SƠ ĐÓNG TÀU · 2006–2011
        </div>
        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: 34,
            fontWeight: 800,
            color: '#EDE9DF',
            marginTop: 4,
          }}
        >
          Không chỉ là chuyện cá biệt của 83M
        </div>
      </div>
    </SceneCutWrapper>
  );
};

const Beat05VinashinDebt: React.FC = () => {
  const frame = useCurrentFrame();
  const numP = interpolate(frame, [72, 114], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const debtVal = Math.round(86745 * numP)
    .toString()
    .replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  const ulW = interpolate(frame, [96, 122], [0, 100], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <SceneCutWrapper durationInFrames={182} enterType="zoom-in" exitType="whip-left">
      <FullBleedBroll
        src={`${BASE}/broll/broll_shipyard.mp4`}
        durationInFrames={182}
        scaleFrom={1.06}
        scaleTo={1.14}
        brightness={0.55}
        blurPx={6}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/tau_hoa_sen.jpg`}
        durationInFrames={182}
        sourceLabel="TÀU HOA SEN · VINASHIN"
        rotateDeg={-3.5}
        widthPx={560}
        topPx={220}
        leftPx={60}
        enterFrame={4}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/vinashin_yard.jpg`}
        durationInFrames={182}
        sourceLabel="XƯỞNG ĐÓNG TÀU"
        rotateDeg={2.8}
        widthPx={560}
        topPx={470}
        leftPx={460}
        enterFrame={18}
      />
      {frame >= 68 ? (
        <div
          style={{
            position: 'absolute',
            left: 64,
            right: 64,
            top: 905,
            backgroundColor: 'rgba(20, 20, 19, 0.94)',
            borderLeft: '6px solid #D8A23A',
            padding: '24px 32px',
            opacity: interpolate(frame, [68, 78], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }),
            boxShadow: '0 24px 60px rgba(0,0,0,0.6)',
          }}
        >
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 21,
              fontWeight: 700,
              color: '#9A968C',
              letterSpacing: '0.09em',
            }}
          >
            SỔ NỢ VINASHIN CUỐI NĂM 2009
          </div>
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 88,
              fontWeight: 900,
              lineHeight: 1.1,
              color: '#D8A23A',
              fontVariantNumeric: 'tabular-nums',
              marginTop: 4,
            }}
          >
            {debtVal} TỶ
          </div>
          <div
            style={{
              height: 5,
              width: `${ulW}%`,
              backgroundColor: '#C84B31',
              marginTop: 8,
            }}
          />
        </div>
      ) : null}
    </SceneCutWrapper>
  );
};

const Beat06GdpShare: React.FC = () => {
  const frame = useCurrentFrame();
  const cardP = interpolate(frame, [6, 20], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const chartP = interpolate(frame, [18, 56], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const calloutP = interpolate(frame, [78, 96], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const radius = 92;
  const circ = 2 * Math.PI * radius;
  const debtRatio = 0.04;
  const sliceLen = circ * debtRatio * chartP;
  const barRatioPct = 4 * chartP;

  return (
    <SceneCutWrapper durationInFrames={174} enterType="whip-left" exitType="whip-left">
      <FullBleedBroll
        src={`${BASE}/broll/broll_lach_huyen_1.mp4`}
        durationInFrames={174}
        scaleFrom={1.04}
        scaleTo={1.12}
        brightness={0.62}
        contrast={1.1}
      />
      <div
        style={{
          position: 'absolute',
          left: 72,
          right: 72,
          top: 265,
          backgroundColor: 'rgba(247, 245, 240, 0.95)',
          borderTop: '5px solid #16263A',
          padding: '30px 34px',
          opacity: cardP,
          transform: `translateY(${(1 - cardP) * 32}px)`,
          boxShadow: '0 26px 65px rgba(0,0,0,0.52)',
        }}
      >
        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 20,
            fontWeight: 700,
            color: '#5B616A',
            letterSpacing: '0.09em',
          }}
        >
          TỶ TRỌNG NỢ TRÊN GDP NĂM 2009
        </div>
        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: 40,
            fontWeight: 900,
            lineHeight: 1.18,
            color: '#181A1C',
            marginTop: 6,
            marginBottom: 24,
          }}
        >
          1 tập đoàn ôm gần 4% GDP cả nước
        </div>

        {/* Classic Donut Chart + Key Breakdown */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 34,
            paddingBottom: 24,
            borderBottom: '1px solid #D4CEC2',
          }}
        >
          <div style={{ position: 'relative', width: 240, height: 240, flexShrink: 0 }}>
            <svg width="240" height="240" viewBox="0 0 240 240">
              <circle
                cx="120"
                cy="120"
                r={radius}
                fill="none"
                stroke="#1D4E89"
                strokeWidth="34"
                opacity={0.22 + 0.78 * chartP}
              />
              <circle
                cx="120"
                cy="120"
                r={radius}
                fill="none"
                stroke="#C84B31"
                strokeWidth="34"
                strokeDasharray={`${sliceLen} ${circ}`}
                transform="rotate(-90 120 120)"
              />
            </svg>
            <div
              style={{
                position: 'absolute',
                inset: 0,
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <span
                style={{
                  fontFamily: `'${FONT_FAMILY}', sans-serif`,
                  fontSize: 46,
                  fontWeight: 900,
                  color: '#C84B31',
                  lineHeight: 1.05,
                }}
              >
                ~4%
              </span>
              <span
                style={{
                  fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                  fontSize: 17,
                  fontWeight: 700,
                  color: '#5B616A',
                }}
              >
                GDP 2009
              </span>
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 18, flex: 1 }}>
            <div style={{ borderLeft: '5px solid #C84B31', paddingLeft: 16 }}>
              <div
                style={{
                  fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                  fontSize: 18,
                  fontWeight: 700,
                  color: '#C84B31',
                }}
              >
                NỢ VINASHIN (1 TẬP ĐOÀN)
              </div>
              <div
                style={{
                  fontFamily: `'${FONT_FAMILY}', sans-serif`,
                  fontSize: 38,
                  fontWeight: 900,
                  color: '#181A1C',
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                86.745 TỶ
              </div>
            </div>

            <div style={{ borderLeft: '5px solid #1D4E89', paddingLeft: 16 }}>
              <div
                style={{
                  fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                  fontSize: 18,
                  fontWeight: 700,
                  color: '#1D4E89',
                }}
              >
                PHẦN GDP CÒN LẠI
              </div>
              <div
                style={{
                  fontFamily: `'${FONT_FAMILY}', sans-serif`,
                  fontSize: 32,
                  fontWeight: 800,
                  color: '#5B616A',
                }}
              >
                ~96% (24/25 phần)
              </div>
            </div>
          </div>
        </div>

        {/* 100% Stacked Horizontal Bar */}
        <div style={{ marginTop: 22 }}>
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 18,
              fontWeight: 700,
              color: '#5B616A',
              marginBottom: 8,
            }}
          >
            <span>0%</span>
            <span>TỔNG GDP VIỆT NAM 2009 (100%)</span>
          </div>
          <div
            style={{
              width: '100%',
              height: 36,
              backgroundColor: '#1D4E89',
              borderRadius: 2,
              overflow: 'hidden',
              display: 'flex',
            }}
          >
            <div
              style={{
                width: `${barRatioPct}%`,
                height: '100%',
                backgroundColor: '#C84B31',
              }}
            />
          </div>
        </div>

        {/* Callout Bar */}
        <div
          style={{
            marginTop: 22,
            borderLeft: '5px solid #C84B31',
            backgroundColor: '#EFECE4',
            padding: '14px 20px',
            opacity: calloutP,
            transform: `translateY(${(1 - calloutP) * 14}px)`,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
          }}
        >
          <span
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 27,
              fontWeight: 800,
              color: '#181A1C',
            }}
          >
            Cứ 25 đồng GDP · Gần 1 đồng thành nợ
          </span>
          <span
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 25,
              fontWeight: 700,
              color: '#C84B31',
            }}
          >
            1 / 25
          </span>
        </div>
      </div>
    </SceneCutWrapper>
  );
};

const Beat07SplitScreen: React.FC = () => {
  const frame = useCurrentFrame();
  const stampP = interpolate(frame, [106, 116], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const topDim = interpolate(frame, [106, 122], [0.85, 0.42], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const botZoom = interpolate(frame, [106, 168], [1.02, 1.14], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <SceneCutWrapper durationInFrames={172} enterType="whip-left" exitType="zoom-in">
      {/* Top 50%: Korea Hyundai Shipyard */}
      <div
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          right: 0,
          height: '50%',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            width: '100%',
            height: '100%',
            transform: 'scale(1.06)',
            filter: `brightness(${topDim}) contrast(1.08)`,
          }}
        >
          <OffthreadVideo
            src={staticFile(`${BASE}/broll/broll_korea_hyundai.mp4`)}
            muted
            volume={0}
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
          />
        </div>
        <div
          style={{
            position: 'absolute',
            left: 48,
            bottom: 36,
            backgroundColor: 'rgba(20, 20, 19, 0.88)',
            borderLeft: '5px solid #1B665B',
            padding: '12px 22px',
          }}
        >
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 20,
              fontWeight: 700,
              color: '#3F9185',
              letterSpacing: '0.08em',
            }}
          >
            CHAEBOL HÀN QUỐC
          </div>
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 34,
              fontWeight: 900,
              color: '#EDE9DF',
            }}
          >
            Quy mô lớn · Có phanh phá sản
          </div>
        </div>
      </div>

      {/* Bottom 50%: Vietnam Shipyard */}
      <div
        style={{
          position: 'absolute',
          bottom: 0,
          left: 0,
          right: 0,
          height: '50%',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            width: '100%',
            height: '100%',
            transform: `scale(${botZoom})`,
            filter: 'brightness(0.75) contrast(1.1)',
          }}
        >
          <OffthreadVideo
            src={staticFile(`${BASE}/broll/broll_shipyard.mp4`)}
            muted
            volume={0}
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
          />
        </div>
        <div
          style={{
            position: 'absolute',
            left: 48,
            top: 36,
            backgroundColor: 'rgba(20, 20, 19, 0.88)',
            borderLeft: '5px solid #C84B31',
            padding: '12px 22px',
          }}
        >
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 20,
              fontWeight: 700,
              color: '#C84B31',
              letterSpacing: '0.08em',
            }}
          >
            CÚ ĐẤM THÉP VIỆT NAM
          </div>
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 34,
              fontWeight: 900,
              color: '#EDE9DF',
            }}
          >
            Học quy mô · Bỏ quên bộ phanh
          </div>
        </div>
      </div>

      {/* Center Split Line & VS Badge */}
      <div
        style={{
          position: 'absolute',
          top: '50%',
          left: 0,
          right: 0,
          height: 6,
          marginTop: -3,
          backgroundColor: '#F7F5F0',
        }}
      />
      <div
        style={{
          position: 'absolute',
          top: '50%',
          left: '50%',
          transform: 'translate(-50%, -50%)',
          backgroundColor: '#141413',
          border: '3px solid #F7F5F0',
          padding: '8px 20px',
          fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
          fontSize: 24,
          fontWeight: 700,
          color: '#D8A23A',
        }}
      >
        VS
      </div>

      {/* Kinetic Stamp at 29.3s */}
      {frame >= 106 ? (
        <div
          style={{
            position: 'absolute',
            left: 84,
            right: 84,
            top: 1210,
            backgroundColor: '#B83B2E',
            padding: '18px 28px',
            textAlign: 'center',
            opacity: stampP,
            transform: `scale(${interpolate(stampP, [0, 1], [1.22, 1.0])})`,
            boxShadow: '0 22px 50px rgba(0,0,0,0.6)',
          }}
        >
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 44,
              fontWeight: 900,
              color: '#F7F5F0',
              letterSpacing: '0.02em',
            }}
          >
            BỎ QUÊN PHANH PHÁ SẢN
          </div>
        </div>
      ) : null}
    </SceneCutWrapper>
  );
};

const Beat08Daewoo1999: React.FC = () => {
  const frame = useCurrentFrame();
  const stampP = interpolate(frame, [186, 196], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return (
    <SceneCutWrapper durationInFrames={317} enterType="zoom-in" exitType="whip-left">
      <FullBleedBroll
        src={`${BASE}/broll/broll_korea_samsung.mp4`}
        durationInFrames={317}
        scaleFrom={1.03}
        scaleTo={1.11}
        brightness={0.58}
        contrast={1.1}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/daewoo_korea.jpg`}
        durationInFrames={317}
        sourceLabel="HÀN QUỐC · NĂM 1999"
        caption="Tập đoàn lớn thứ 2 Hàn Quốc: Vỡ nợ $80 TỶ"
        rotateDeg={-2.0}
        widthPx={880}
        topPx={240}
        leftPx={100}
        enterFrame={4}
        highlighterFrame={57}
      />
      {frame >= 186 ? (
        <div
          style={{
            position: 'absolute',
            left: 72,
            right: 72,
            top: 900,
            backgroundColor: 'rgba(20, 20, 19, 0.94)',
            borderLeft: '6px solid #D8A23A',
            padding: '24px 32px',
            opacity: stampP,
            transform: `translateY(${(1 - stampP) * 30}px)`,
            boxShadow: '0 24px 60px rgba(0,0,0,0.6)',
          }}
        >
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 64,
              fontWeight: 900,
              color: '#D8A23A',
              lineHeight: 1.12,
            }}
          >
            ĐỂ PHÁ SẢN NGAY
          </div>
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 25,
              fontWeight: 700,
              color: '#EDE9DF',
              marginTop: 10,
              letterSpacing: '0.04em',
            }}
          >
            0 ĐỒNG TIỀN THUẾ DÂN GIẢI CỨU
          </div>
        </div>
      ) : null}
    </SceneCutWrapper>
  );
};

const Beat09CapitalFlow: React.FC = () => {
  const frame = useCurrentFrame();
  const diagP = interpolate(frame, [88, 126], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const dashOffset = interpolate(frame, [90, 134], [320, 0], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <SceneCutWrapper durationInFrames={186} enterType="whip-left" exitType="zoom-in">
      <FullBleedBroll
        src={`${BASE}/broll/broll_city_finance.mp4`}
        durationInFrames={186}
        scaleFrom={1.03}
        scaleTo={1.12}
        brightness={0.56}
        contrast={1.1}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/vn_stock_2007.jpg`}
        durationInFrames={186}
        sourceLabel="TÂM LÝ QUÁ LỚN ĐỂ SỤP ĐỔ"
        rotateDeg={1.8}
        widthPx={820}
        topPx={220}
        leftPx={130}
        enterFrame={4}
      />
      {frame >= 84 ? (
        <div
          style={{
            position: 'absolute',
            left: 64,
            right: 64,
            top: 800,
            backgroundColor: 'rgba(247, 245, 240, 0.96)',
            borderTop: '5px solid #B83B2E',
            padding: '24px 30px',
            opacity: diagP,
            transform: `translateY(${(1 - diagP) * 28}px)`,
            boxShadow: '0 24px 60px rgba(0,0,0,0.55)',
          }}
        >
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 20,
              fontWeight: 700,
              color: '#5B616A',
              marginBottom: 14,
            }}
          >
            DÒNG VỐN CHỆCH HƯỚNG NGOÀI NGÀNH
          </div>
          <svg width="892" height="230" viewBox="0 0 892 230">
            {/* Root Node */}
            <rect x="20" y="72" width="290" height="86" fill="#16263A" rx="3" />
            <text x="165" y="123" textAnchor="middle" fill="#F7F5F0" fontFamily={FONT_FAMILY} fontWeight="900" fontSize="27">
              TẬP ĐOÀN LỚN
            </text>

            {/* Branch Lines */}
            <path
              d="M 310 115 C 400 115 410 48 510 48"
              fill="none"
              stroke="#B83B2E"
              strokeWidth="6"
              strokeDasharray="320"
              strokeDashoffset={dashOffset}
            />
            <path
              d="M 310 115 C 400 115 410 182 510 182"
              fill="none"
              stroke="#B83B2E"
              strokeWidth="6"
              strokeDasharray="320"
              strokeDashoffset={dashOffset}
            />

            {/* Target 1 */}
            <rect x="515" y="8" width="350" height="80" fill="#B83B2E" rx="3" opacity={diagP} />
            <text x="690" y="57" textAnchor="middle" fill="#F7F5F0" fontFamily={FONT_FAMILY} fontWeight="900" fontSize="28">
              NGÂN HÀNG
            </text>

            {/* Target 2 */}
            <rect x="515" y="142" width="350" height="80" fill="#B83B2E" rx="3" opacity={diagP} />
            <text x="690" y="191" textAnchor="middle" fill="#F7F5F0" fontFamily={FONT_FAMILY} fontWeight="900" fontSize="28">
              BẤT ĐỘNG SẢN
            </text>
          </svg>
        </div>
      ) : null}
    </SceneCutWrapper>
  );
};

const Beat10InflationSpike: React.FC = () => {
  const frame = useCurrentFrame();
  const cardP = interpolate(frame, [4, 18], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const lineP = interpolate(frame, [18, 72], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const pathDash = interpolate(lineP, [0, 1], [740, 0]);
  const cpiVal = (7.0 + (22.97 - 7.0) * lineP).toFixed(2).replace('.', ',');

  return (
    <SceneCutWrapper durationInFrames={144} enterType="zoom-in" exitType="whip-up">
      <FullBleedBroll
        src={`${BASE}/broll/broll_city_finance.mp4`}
        durationInFrames={144}
        scaleFrom={1.06}
        scaleTo={1.14}
        brightness={0.48}
        blurPx={4}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/mua_vang_2011.jpg`}
        durationInFrames={144}
        sourceLabel="HÀ NỘI · CƠN BÃO LẠM PHÁT"
        rotateDeg={-1.8}
        widthPx={760}
        topPx={185}
        leftPx={160}
        enterFrame={2}
      />
      <div
        style={{
          position: 'absolute',
          left: 64,
          right: 64,
          top: 710,
          backgroundColor: 'rgba(247, 245, 240, 0.96)',
          borderTop: '5px solid #B83B2E',
          padding: '24px 32px',
          opacity: cardP,
          boxShadow: '0 26px 65px rgba(0,0,0,0.58)',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
          <div>
            <div
              style={{
                fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                fontSize: 20,
                fontWeight: 700,
                color: '#5B616A',
              }}
            >
              CHỈ SỐ LẠM PHÁT CPI (2006–2008)
            </div>
            <div
              style={{
                fontFamily: `'${FONT_FAMILY}', sans-serif`,
                fontSize: 34,
                fontWeight: 900,
                color: '#181A1C',
              }}
            >
              Khủng hoảng 2008 ập tới
            </div>
          </div>
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 70,
              fontWeight: 900,
              color: '#B83B2E',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            {cpiVal}%
          </div>
        </div>

        <svg width="884" height="230" viewBox="0 0 884 230" style={{ marginTop: 10 }}>
          <line x1="40" y1="185" x2="844" y2="185" stroke="#D4CEC2" strokeWidth="2" />
          <line x1="40" y1="115" x2="844" y2="115" stroke="#D4CEC2" strokeWidth="1" strokeDasharray="6 6" />
          <line x1="40" y1="45" x2="844" y2="45" stroke="#D4CEC2" strokeWidth="1" strokeDasharray="6 6" />
          <path
            d="M 80 165 L 440 120 L 790 36"
            fill="none"
            stroke="#B83B2E"
            strokeWidth="7"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeDasharray="740"
            strokeDashoffset={pathDash}
          />
          <circle cx="80" cy="165" r="8" fill="#16263A" />
          <circle cx="440" cy="120" r="8" fill="#16263A" opacity={lineP > 0.45 ? 1 : 0} />
          <circle cx="790" cy="36" r="12" fill="#B83B2E" opacity={lineP > 0.85 ? 1 : 0} />
          <text x="80" y="216" textAnchor="middle" fill="#5B616A" fontFamily={MONO_FONT_FAMILY} fontWeight="700" fontSize="20">2006 (6,6%)</text>
          <text x="440" y="216" textAnchor="middle" fill="#5B616A" fontFamily={MONO_FONT_FAMILY} fontWeight="700" fontSize="20">2007 (12,6%)</text>
          <text x="790" y="216" textAnchor="middle" fill="#B83B2E" fontFamily={MONO_FONT_FAMILY} fontWeight="700" fontSize="22">2008 (22,97%)</text>
        </svg>
      </div>
    </SceneCutWrapper>
  );
};

const Beat11ZeroDongBanks: React.FC = () => {
  const frame = useCurrentFrame();
  const stampP = interpolate(frame, [74, 84], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return (
    <SceneCutWrapper durationInFrames={128} enterType="whip-up" exitType="whip-left">
      <FullBleedBroll
        src={`${BASE}/broll/broll_city_finance.mp4`}
        durationInFrames={128}
        scaleFrom={1.04}
        scaleTo={1.1}
        brightness={0.48}
        blurPx={6}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/ngan_hang_0dong.jpg`}
        durationInFrames={128}
        sourceLabel="XỬ LÝ NỢ XẤU HỆ THỐNG"
        caption="Lập VAMC · Mua lại bắt buộc các ngân hàng yếu kém"
        rotateDeg={1.6}
        widthPx={880}
        topPx={250}
        leftPx={100}
        enterFrame={4}
        highlighterFrame={22}
      />
      {frame >= 74 ? (
        <div
          style={{
            position: 'absolute',
            left: 140,
            right: 140,
            top: 930,
            backgroundColor: '#141413',
            borderLeft: '6px solid #D8A23A',
            padding: '20px 30px',
            textAlign: 'center',
            opacity: stampP,
            transform: `scale(${interpolate(stampP, [0, 1], [1.24, 1.0])})`,
            boxShadow: '0 24px 60px rgba(0,0,0,0.6)',
          }}
        >
          <div
            style={{
              fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
              fontSize: 20,
              fontWeight: 700,
              color: '#9A968C',
              letterSpacing: '0.1em',
            }}
          >
            GIÁ MUA LẠI BẮT BUỘC (2015)
          </div>
          <div
            style={{
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 76,
              fontWeight: 900,
              color: '#D8A23A',
              lineHeight: 1.1,
            }}
          >
            0 ĐỒNG
          </div>
        </div>
      ) : null}
    </SceneCutWrapper>
  );
};

const Beat12Cmsc2018: React.FC = () => {
  const frame = useCurrentFrame();
  const badgeP = interpolate(frame, [24, 38], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return (
    <SceneCutWrapper durationInFrames={199} enterType="whip-left" exitType="zoom-in">
      <FullBleedBroll
        src={`${BASE}/broll/broll_cmsc_office.mp4`}
        durationInFrames={199}
        scaleFrom={1.03}
        scaleTo={1.11}
        brightness={0.62}
        contrast={1.08}
      />
      <ArchivalPhotoCutout
        src={`${BASE}/arch/cmsc_2025.jpg`}
        durationInFrames={199}
        sourceLabel="BỘ TÀI CHÍNH · SIÊU ỦY BAN CMSC"
        rotateDeg={-1.8}
        widthPx={860}
        topPx={250}
        leftPx={110}
        enterFrame={4}
      />
      <div
        style={{
          position: 'absolute',
          left: 80,
          right: 80,
          top: 860,
          backgroundColor: 'rgba(247, 245, 240, 0.96)',
          borderLeft: '6px solid #16263A',
          padding: '22px 28px',
          opacity: badgeP,
          transform: `translateY(${(1 - badgeP) * 28}px)`,
          boxShadow: '0 22px 55px rgba(0,0,0,0.52)',
        }}
      >
        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 22,
            fontWeight: 700,
            color: '#1D4E89',
          }}
        >
          2018 · TÁCH BẠCH ĐẠI DIỆN CHỦ SỞ HỮU
        </div>
        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: 36,
            fontWeight: 900,
            color: '#181A1C',
            marginTop: 6,
          }}
        >
          Lập Siêu ủy ban Quản lý vốn — Độ trễ vẫn còn
        </div>
      </div>
    </SceneCutWrapper>
  );
};

const Beat13CmscDissolved: React.FC = () => {
  const frame = useCurrentFrame();
  const trackPan = interpolate(frame, [4, 48], [0, -1020], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const stampP = interpolate(frame, [40, 50], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const arcP = interpolate(frame, [133, 165], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const arcDash = interpolate(arcP, [0, 1], [320, 0]);

  return (
    <SceneCutWrapper durationInFrames={218} enterType="zoom-in" exitType="whip-left">
      <FullBleedBroll
        src={`${BASE}/broll/broll_cmsc_office.mp4`}
        durationInFrames={218}
        scaleFrom={1.06}
        scaleTo={1.12}
        brightness={0.46}
        blurPx={5}
      />

      {/* Camera-Pan Horizontal Timeline Track */}
      <div
        style={{
          position: 'absolute',
          left: 64,
          right: 64,
          top: 235,
          backgroundColor: 'rgba(247, 245, 240, 0.96)',
          borderTop: '5px solid #B83B2E',
          padding: '28px 32px',
          overflow: 'hidden',
          boxShadow: '0 26px 65px rgba(0,0,0,0.58)',
        }}
      >
        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 20,
            fontWeight: 700,
            color: '#5B616A',
            marginBottom: 14,
          }}
        >
          NGHỊ QUYẾT 58/NQ-CP · BƯỚC NGOẶT THỂ CHẾ
        </div>

        <div style={{ width: '100%', overflow: 'hidden', paddingBottom: 14 }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 50,
              width: 1900,
              transform: `translateX(${trackPan}px)`,
            }}
          >
            {[
              { yr: '2006', sub: 'Cú đấm thép' },
              { yr: '2018', sub: 'Lập CMSC' },
              { yr: '21/03/2025', sub: 'Chính thức giải thể', hot: true },
            ].map((item, idx) => (
              <div
                key={idx}
                style={{
                  boxSizing: 'border-box',
                  flexShrink: 0,
                  width: 460,
                  padding: '20px 26px',
                  backgroundColor: item.hot ? '#141413' : '#EFECE4',
                  borderLeft: `6px solid ${item.hot ? '#B83B2E' : '#1D4E89'}`,
                }}
              >
                <div
                  style={{
                    fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
                    fontSize: item.hot ? 42 : 34,
                    fontWeight: 700,
                    color: item.hot ? '#D8A23A' : '#1D4E89',
                  }}
                >
                  {item.yr}
                </div>
                <div
                  style={{
                    fontFamily: `'${FONT_FAMILY}', sans-serif`,
                    fontSize: 30,
                    fontWeight: 800,
                    color: item.hot ? '#EDE9DF' : '#181A1C',
                    marginTop: 4,
                  }}
                >
                  {item.sub}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Red Stamp */}
        {frame >= 40 ? (
          <div
            style={{
              marginTop: 10,
              display: 'inline-block',
              border: '5px solid #B83B2E',
              padding: '8px 22px',
              fontFamily: `'${FONT_FAMILY}', sans-serif`,
              fontSize: 34,
              fontWeight: 900,
              color: '#B83B2E',
              opacity: stampP,
              transform: `scale(${interpolate(stampP, [0, 1], [1.4, 1])})`,
            }}
          >
            CHÍNH THỨC GIẢI THỂ CMSC
          </div>
        ) : null}

        {/* Transfer Arc at 65.1s (local 133f) */}
        {frame >= 130 ? (
          <div
            style={{
              marginTop: 24,
              paddingTop: 20,
              borderTop: '1px solid #D4CEC2',
              opacity: arcP,
            }}
          >
            <svg width="884" height="170" viewBox="0 0 884 170">
              <rect x="10" y="35" width="320" height="100" fill="#16263A" rx="3" />
              <text x="170" y="95" textAnchor="middle" fill="#F7F5F0" fontFamily={FONT_FAMILY} fontWeight="900" fontSize="34">
                18 TẬP ĐOÀN
              </text>

              <path
                d="M 335 85 Q 442 20 545 85"
                fill="none"
                stroke="#B83B2E"
                strokeWidth="6"
                strokeDasharray="320"
                strokeDashoffset={arcDash}
              />
              <polygon points="552,85 530,72 532,96" fill="#B83B2E" opacity={arcP > 0.7 ? 1 : 0} />

              <rect x="556" y="35" width="318" height="100" fill="#B83B2E" rx="3" />
              <text x="715" y="95" textAnchor="middle" fill="#F7F5F0" fontFamily={FONT_FAMILY} fontWeight="900" fontSize="34">
                BỘ TÀI CHÍNH
              </text>
            </svg>
          </div>
        ) : null}
      </div>
    </SceneCutWrapper>
  );
};

const Beat14aFactory: React.FC = () => (
  <SceneCutWrapper durationInFrames={126} enterType="whip-left" exitType="zoom-in">
    <FullBleedBroll
      src={`${BASE}/broll/broll_modern_factory.mp4`}
      durationInFrames={126}
      scaleFrom={1.03}
      scaleTo={1.12}
      brightness={0.82}
      contrast={1.08}
      tintOverlay="rgba(10, 12, 14, 0.18)"
    />
  </SceneCutWrapper>
);

const Beat14bCallbackRust: React.FC = () => (
  <SceneCutWrapper durationInFrames={61} enterType="zoom-in" exitType="zoom-out">
    <FullBleedBroll
      src={`${BASE}/broll/broll_rusty_ships.mp4`}
      durationInFrames={61}
      scaleFrom={1.06}
      scaleTo={1.15}
      brightness={0.72}
      contrast={1.15}
      saturate={0.65}
    />
  </SceneCutWrapper>
);

const Beat14cClosingSunset: React.FC = () => {
  const frame = useCurrentFrame();
  const titleP = interpolate(frame, [10, 28], [0, 1], {
    easing: CUT_ENTER,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  return (
    <SceneCutWrapper durationInFrames={103} enterType="zoom-out" exitType="cut">
      <FullBleedBroll
        src={`${BASE}/broll/broll_lach_huyen_sunset.mp4`}
        durationInFrames={103}
        scaleFrom={1.1}
        scaleTo={1.02}
        brightness={0.68}
        contrast={1.1}
        tintOverlay="rgba(16, 14, 12, 0.34)"
      />
      <div
        style={{
          position: 'absolute',
          left: 72,
          right: 72,
          top: 520,
          borderLeft: '6px solid #D8A23A',
          backgroundColor: 'rgba(20, 20, 19, 0.86)',
          padding: '28px 34px',
          opacity: titleP,
          transform: `translateY(${(1 - titleP) * 28}px)`,
          boxShadow: '0 24px 60px rgba(0,0,0,0.55)',
        }}
      >
        <div
          style={{
            fontFamily: `'${MONO_FONT_FAMILY}', monospace`,
            fontSize: 21,
            fontWeight: 700,
            color: '#D8A23A',
            letterSpacing: '0.1em',
          }}
        >
          BÀI HỌC THỂ CHẾ 2006 – 2025
        </div>
        <div
          style={{
            fontFamily: `'${FONT_FAMILY}', sans-serif`,
            fontSize: 52,
            fontWeight: 900,
            lineHeight: 1.18,
            color: '#EDE9DF',
            marginTop: 8,
          }}
        >
          Minh bạch &amp; Kỷ luật phá sản
        </div>
      </div>
    </SceneCutWrapper>
  );
};

export const DocumentaryShort: React.FC<{ showSubtitles?: boolean }> = ({
  showSubtitles = false,
}) => {
  ensureLocalVietnameseFonts();
  const frame = useCurrentFrame();
  let chapterLabel = CHAPTER_MARKERS[0].label;
  for (const m of CHAPTER_MARKERS) {
    if (frame >= m.from) {
      chapterLabel = m.label;
    }
  }

  return (
    <AbsoluteFill style={{ backgroundColor: '#111110', overflow: 'hidden' }}>
      {/* Mastered Studio Voiceover + BGM (48kHz Lossless Stereo WAV) */}
      <Audio src={staticFile(`${BASE}/audio/mastered_audio.wav`)} />

      {/* Synced Procedural SFX Layer */}
      {SFX_EVENTS.map((ev, idx) => (
        <Sequence key={idx} from={ev.frame} durationInFrames={15}>
          <Audio src={staticFile(ev.file)} volume={ev.volume} />
        </Sequence>
      ))}

      {/* Overlapping Cut-the-Curve Film Timeline (8-frame seam overlap, synced to new SRT) */}
      <Sequence from={0} durationInFrames={130}><Beat01DockHook /></Sequence>
      <Sequence from={122} durationInFrames={102}><Beat02CostSurge /></Sequence>
      <Sequence from={216} durationInFrames={136}><Beat03BarDrop /></Sequence>
      <Sequence from={344} durationInFrames={97}><Beat04BreathingYard /></Sequence>
      <Sequence from={433} durationInFrames={182}><Beat05VinashinDebt /></Sequence>
      <Sequence from={607} durationInFrames={174}><Beat06GdpShare /></Sequence>
      <Sequence from={773} durationInFrames={172}><Beat07SplitScreen /></Sequence>
      <Sequence from={937} durationInFrames={317}><Beat08Daewoo1999 /></Sequence>
      <Sequence from={1246} durationInFrames={186}><Beat09CapitalFlow /></Sequence>
      <Sequence from={1424} durationInFrames={144}><Beat10InflationSpike /></Sequence>
      <Sequence from={1560} durationInFrames={128}><Beat11ZeroDongBanks /></Sequence>
      <Sequence from={1680} durationInFrames={199}><Beat12Cmsc2018 /></Sequence>
      <Sequence from={1871} durationInFrames={218}><Beat13CmscDissolved /></Sequence>
      <Sequence from={2081} durationInFrames={126}><Beat14aFactory /></Sequence>
      <Sequence from={2199} durationInFrames={61}><Beat14bCallbackRust /></Sequence>
      <Sequence from={2252} durationInFrames={103}><Beat14cClosingSunset /></Sequence>

      {/* Persistent Film Chrome (Clean Frame Default — optional subtitles) */}
      {showSubtitles ? <BroadcastSubtitles cues={CU_DAM_THEP_SUBTITLES} /> : null}
      <CinemaChrome chapterLabel={chapterLabel} />
    </AbsoluteFill>
  );
};
