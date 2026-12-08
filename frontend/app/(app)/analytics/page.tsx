"use client";

import { useCallback, useEffect, useState } from "react";
import api, { getApiErrorMessage } from "@/lib/api";
import { BadgeCheck, Gauge, Layers, PiggyBank } from "lucide-react";
import { StatsCards } from "@/components/AdminTable";
import { Bone, EmptyState, SkeletonRegion, StatCard, StatCardsSkeleton, fadeUp } from "@/components/lively";

type Overview = {
  conversations: number;
  messages: number;
  assistant_replies: number;
  feedback_up: number;
  feedback_down: number;
  avg_faithfulness: number | null;
  avg_relevancy: number | null;
  queries_today: number;
  daily_limit: number;
  subscription_plan: string;
  documents: number;
  total_chunks: number;
  answers_without_ai?: number;
  no_ai_answer_rate?: number | null;
};

type DailyPoint = { date: string; queries: number };

export default function AnalyticsPage() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [daily, setDaily] = useState<DailyPoint[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [o, d] = await Promise.all([
        api.get<Overview>("/analytics/overview"),
        api.get<DailyPoint[]>("/analytics/daily?days=14"),
      ]);
      setOverview(o.data);
      setDaily(Array.isArray(d.data) ? d.data : []);
    } catch (e) {
      setError(getApiErrorMessage(e));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const maxQ = Math.max(1, ...daily.map((x) => x.queries));

  const quotaRatio = overview ? overview.queries_today / Math.max(1, overview.daily_limit) : 0;
  const card = "fo-hover-lift rounded-xl border border-slate-200 bg-white p-4 shadow-xs";

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6 space-y-8">
      <div className="fo-fade-up">
        <h1 className="fo-title-accent text-xl font-semibold">Thống kê</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Usage trong app RAG — không phải Grafana (Grafana chỉ dành cho ops/DevOps)
        </p>
      </div>

      {error && (
        <div className="rounded-md border border-destructive/50 bg-destructive/10 text-destructive text-sm px-4 py-3">
          {error}
        </div>
      )}

      {!overview && !error && (
        <SkeletonRegion label="Đang tải thống kê..." className="space-y-4">
          <StatCardsSkeleton className="sm:grid-cols-2" />
          <StatCardsSkeleton count={4} className="grid-cols-1 sm:grid-cols-2 lg:grid-cols-4" />
          <Bone className="h-56 w-full rounded-xl" />
        </SkeletonRegion>
      )}

      {overview && (
        <StatsCards
          stats={{
            total_users: 1,
            total_docs: overview.documents,
            total_messages: overview.messages,
            queries_today: overview.queries_today,
          }}
        />
      )}

      {overview && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <StatCard
            index={4}
            label="Gói"
            icon={BadgeCheck}
            tone="brand-3"
            text={overview.subscription_plan}
            className="capitalize"
          />
          <StatCard
            index={5}
            label="Hạn mức hôm nay"
            icon={Gauge}
            tone={quotaRatio >= 0.9 ? "attention" : "brand"}
            value={overview.queries_today}
            format={(n) => `${Math.round(n)} / ${overview.daily_limit}`}
            progress={quotaRatio}
            progressLabel="Đã dùng so với hạn mức hôm nay"
          />
          <StatCard index={6} label="Tổng chunks" icon={Layers} tone="brand-2" value={overview.total_chunks} />
          {/* Câu trả lời từ cache / trích tài liệu / từ chối / chặn đầu vào: không gọi mô hình, không tốn token. */}
          <StatCard
            index={7}
            label="Trả lời không cần gọi AI"
            icon={PiggyBank}
            tone="ok"
            {...(overview.no_ai_answer_rate == null
              ? { text: "—", hint: "Chưa có câu trả lời ghi nhận tầng" }
              : {
                  value: overview.no_ai_answer_rate * 100,
                  format: (n: number) => `${Math.round(n)}%`,
                  hint: `${overview.answers_without_ai ?? 0} câu: cache, trích tài liệu, từ chối hoặc chặn`,
                  progress: overview.no_ai_answer_rate,
                  progressLabel: "Tỉ lệ câu trả lời không gọi mô hình AI",
                })}
          />
        </div>
      )}

      {overview && (overview.feedback_up > 0 || overview.feedback_down > 0) && (
        <div className={`${card} ${fadeUp(7).className}`} style={fadeUp(7).style}>
          <p className="text-sm text-muted-foreground mb-1">Mức độ hài lòng câu trả lời (người dùng đánh giá)</p>
          <div className="flex items-center gap-4">
            <span className="text-lg font-semibold text-primary">👍 {overview.feedback_up}</span>
            <span className="text-lg font-semibold text-destructive">👎 {overview.feedback_down}</span>
            <span className="text-sm text-muted-foreground">
              ({Math.round((overview.feedback_up / Math.max(1, overview.feedback_up + overview.feedback_down)) * 100)}%
              hài lòng)
            </span>
          </div>
        </div>
      )}

      {overview && (overview.avg_faithfulness != null || overview.avg_relevancy != null) && (
        <div className={`${card} ${fadeUp(8).className}`} style={fadeUp(8).style}>
          <p className="text-sm text-muted-foreground mb-1">Chất lượng RAG trung bình (AI tự chấm mỗi câu trả lời)</p>
          <div className="flex flex-wrap items-center gap-4">
            {overview.avg_faithfulness != null && (
              <span className="text-lg font-semibold text-success">
                Bám sát nguồn {Math.round(overview.avg_faithfulness * 100)}%
              </span>
            )}
            {overview.avg_relevancy != null && (
              <span className="text-lg font-semibold text-success">
                Đúng trọng tâm {Math.round(overview.avg_relevancy * 100)}%
              </span>
            )}
          </div>
        </div>
      )}

      {(overview || error) && (
        <div className={fadeUp(9).className} style={fadeUp(9).style}>
          <h2 className="font-medium mb-3">Truy vấn 14 ngày gần nhất</h2>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-2">
            {daily.length === 0 && (
              <EmptyState art="chart" compact>
                Chưa có dữ liệu truy vấn.
              </EmptyState>
            )}
            {daily.map((d) => (
              <div key={d.date} className="flex items-center gap-3 text-sm">
                <span className="w-24 text-muted-foreground shrink-0">{d.date.slice(5)}</span>
                <div className="flex-1 h-6 bg-muted rounded-[0.25rem] overflow-hidden">
                  <div
                    className="h-full brand-gradient rounded-[0.25rem] transition-[width] duration-700 ease-out"
                    style={{ width: `${(d.queries / maxQ) * 100}%` }}
                  />
                </div>
                <span className="w-8 text-right font-medium">{d.queries}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
