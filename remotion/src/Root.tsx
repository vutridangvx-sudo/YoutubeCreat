import React from 'react';
import { CalculateMetadataFunction, Composition } from 'remotion';
import { DocumentaryShort } from './compositions/DocumentaryShort';
import { EditorialVersus, EditorialVersusProps } from './compositions/EditorialVersus';
import { KineticHeadline, KineticHeadlineProps } from './compositions/KineticHeadline';
import { MetricCounter, MetricCounterProps } from './compositions/MetricCounter';
import { QuoteCard, QuoteCardProps } from './compositions/QuoteCard';
import { TimelineMilestone, TimelineMilestoneProps } from './compositions/TimelineMilestone';

type MetaCarrier = {
  _meta?: {
    width?: number;
    height?: number;
    fps?: number;
    durationInFrames?: number;
  };
};

function buildMetadataResolver<T extends Record<string, unknown>>() {
  const fn: CalculateMetadataFunction<T & MetaCarrier> = ({ props }) => {
    const meta = props?._meta ?? {};
    return {
      width: meta.width ?? 1080,
      height: meta.height ?? 1920,
      fps: meta.fps ?? 30,
      durationInFrames: Math.max(15, meta.durationInFrames ?? 120),
    };
  };
  return fn;
}

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="DocumentaryShort"
        component={DocumentaryShort}
        durationInFrames={2355}
        fps={30}
        width={1080}
        height={1920}
      />
      <Composition
        id="KineticHeadline"
        component={KineticHeadline}
        durationInFrames={120}
        fps={30}
        width={1080}
        height={1920}
        calculateMetadata={buildMetadataResolver<KineticHeadlineProps>()}
        defaultProps={{
          kicker: 'TỶ LỆ THU HỒI VỐN',
          headline: 'Đổ gần 13 đồng, thu chưa đầy 1 đồng',
          subline: 'Khối sắt đóng năm 1965 đã bị rút đăng kiểm',
          highlightMetric: '38,5 TỶ',
          accentColor: 'ochre',
          theme: 'tactile_doc_dark',
        }}
      />
      <Composition
        id="MetricCounter"
        component={MetricCounter}
        durationInFrames={120}
        fps={30}
        width={1080}
        height={1920}
        calculateMetadata={buildMetadataResolver<MetricCounterProps>()}
        defaultProps={{
          label: 'HỒ SƠ ĐẤU GIÁ VINALINES · Ụ NỔI 83M',
          targetValue: 500,
          decimals: 0,
          prefix: '',
          suffix: ' TỶ',
          sublabel: 'Tổng hóa đơn kéo về Việt Nam — Đấu giá 2016 thu về 38,5 tỷ',
          sourceNote: 'Nguồn: Hồ sơ Vinalines & Đấu giá 2016',
          accentColor: 'terracotta',
          theme: 'editorial_print',
          bars: [
            { label: 'Tổng chi đội lên', value: 500, displayValue: 'Hơn 500 tỷ', highlight: true },
            { label: 'Đấu giá thu hồi (2016)', value: 38.5, displayValue: '38,5 tỷ' },
          ],
        }}
      />
      <Composition
        id="EditorialVersus"
        component={EditorialVersus}
        durationInFrames={120}
        fps={30}
        width={1080}
        height={1920}
        calculateMetadata={buildMetadataResolver<EditorialVersusProps>()}
        defaultProps={{
          kicker: 'ĐỐI CHIẾU THỂ CHẾ',
          title: 'Học quy mô Chaebol nhưng thiếu phanh',
          leftTag: 'CHAEBOL HÀN QUỐC',
          leftValue: 'ĐỂ PHÁ SẢN',
          leftSub: 'Kỷ luật thị trường cứng — tự chịu lỗ',
          leftAccent: 'teal',
          rightTag: 'CÚ ĐẤM THÉP VN',
          rightValue: 'NGÂN SÁCH MỀM',
          rightSub: 'Tâm lý quá lớn để sụp đổ',
          rightAccent: 'terracotta',
          takeaway: 'Khác biệt cốt lõi nằm ở cơ chế rút lui',
          sourceNote: 'Đối chiếu mô hình 1999 vs 2006–2011',
          theme: 'editorial_print',
        }}
      />
      <Composition
        id="QuoteCard"
        component={QuoteCard}
        durationInFrames={120}
        fps={30}
        width={1080}
        height={1920}
        calculateMetadata={buildMetadataResolver<QuoteCardProps>()}
        defaultProps={{
          quote: 'Dữ liệu thực tế luôn lên tiếng rõ ràng hơn mọi lời hứa.',
          author: 'Phân tích độc lập',
          role: 'Báo cáo chuyên đề',
          accentColor: 'ochre',
          theme: 'editorial_print',
          words: [],
        }}
      />
      <Composition
        id="TimelineMilestone"
        component={TimelineMilestone}
        durationInFrames={150}
        fps={30}
        width={1080}
        height={1920}
        calculateMetadata={buildMetadataResolver<TimelineMilestoneProps>()}
        defaultProps={{
          heading: 'Vòng xoay gần 20 năm quản lý vốn',
          accentColor: 'terracotta',
          theme: 'editorial_print',
          milestones: [
            { year: '2006', title: 'Mô hình Cú đấm thép', detail: 'Thành lập các tập đoàn kinh tế nhà nước quy mô lớn' },
            { year: '2018', title: 'Lập Siêu ủy ban CMSC', detail: 'Tách chức năng đại diện chủ sở hữu vốn nhà nước' },
            {
              year: '21/03/2025',
              title: 'Chính thức giải thể CMSC',
              detail: 'Nghị quyết 58/NQ-CP · Bàn giao 18 tập đoàn về Bộ Tài chính',
              highlight: true,
            },
          ],
        }}
      />
    </>
  );
};
