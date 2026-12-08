"use client";
import { Activity, ClipboardCheck, Radio, Users } from "lucide-react";
import { SkeletonRegion, StatCard, StatCardsSkeleton } from "@/components/lively";
import type { FieldCase } from "@/lib/api";

type Props = { loading: boolean; cases: FieldCase[]; memberCount: number };

/** Bốn thẻ số liệu đầu màn ca (khung xương khi đang tải). */
export default function CaseStats({ loading, cases, memberCount }: Props) {
  const activeCount = cases.filter((item) => item.status !== "resolved").length;
  const waitingCount = cases.filter((item) => item.status === "waiting").length;
  const completedCount = cases.filter((item) => item.status === "resolved").length;

  return loading ? (
    <SkeletonRegion label="Đang tải số liệu ca">
      <StatCardsSkeleton className="xl:grid-cols-4" />
    </SkeletonRegion>
  ) : (
    <section aria-label="Tổng quan ca" className="grid grid-cols-2 gap-3 xl:grid-cols-4">
      <StatCard index={0} icon={Radio} label="Ca đang hoạt động" value={activeCount} tone="brand" />
      <StatCard index={1} icon={Activity} label="Chờ khách hàng" value={waitingCount} tone="attention" />
      <StatCard
        index={2}
        icon={ClipboardCheck}
        label="Đã hoàn tất"
        value={completedCount}
        tone="ok"
        progress={cases.length ? completedCount / cases.length : undefined}
        progressLabel="Tỉ lệ ca đã hoàn tất"
      />
      <StatCard index={3} icon={Users} label="Thành viên đội" value={memberCount} tone="brand-3" />
    </section>
  );
}
