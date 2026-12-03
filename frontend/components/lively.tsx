"use client";

import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";

/** Ý nghĩa màu: problem = đỏ, ok = xanh, attention = hổ phách; brand* = màu thương hiệu xoay vòng. */
export type Tone = "problem" | "ok" | "attention" | "brand" | "brand-2" | "brand-3";

export const BRAND_TONES: Tone[] = ["brand", "brand-2", "brand-3"];

/** Lớp + độ trễ cho hiệu ứng hiện dần từ dưới lên, lệch nhau theo thứ tự. */
export function fadeUp(index = 0, step = 60): { className: string; style: CSSProperties } {
  return { className: "fo-fade-up", style: { ["--fo-delay" as string]: `${index * step}ms` } };
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
}

/** Đếm từ 0 lên `target` (~0.9s, chậm dần). Người dùng chọn giảm chuyển động: hiện ngay số cuối. */
export function useCountUp(target: number, duration = 900): number {
  const [value, setValue] = useState(() => (prefersReducedMotion() ? target : 0));

  useEffect(() => {
    if (prefersReducedMotion() || !Number.isFinite(target)) {
      const id = requestAnimationFrame(() => setValue(target));
      return () => cancelAnimationFrame(id);
    }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setValue(t >= 1 ? target : target * eased);
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, duration]);

  return value;
}

type StatCardProps = {
  label: string;
  icon: LucideIcon;
  tone: Tone;
  /** Số để đếm lên; `format` đổi sang chữ hiển thị (mặc định số nguyên). */
  value?: number;
  format?: (value: number) => string;
  /** Giá trị dạng chữ (không đếm), ví dụ tên gói. */
  text?: string;
  hint?: ReactNode;
  /** Tỉ lệ 0..1 khi có tỉ lệ tự nhiên (đã dùng / hạn mức). */
  progress?: number;
  progressLabel?: string;
  index?: number;
  className?: string;
};

const integer = (n: number) => Math.round(n).toLocaleString("vi-VN");

export function StatCard({
  label,
  icon: Icon,
  tone,
  value = 0,
  format = integer,
  text,
  hint,
  progress,
  progressLabel,
  index = 0,
  className,
}: StatCardProps) {
  const counted = useCountUp(value);
  const shown = text ?? format(counted);
  const finalText = text ?? format(value);
  const anim = fadeUp(index);
  const pct = progress === undefined ? null : Math.max(0, Math.min(1, progress)) * 100;

  return (
    <div
      data-stat-card
      data-tone={tone}
      data-label={label}
      className={cn(
        "fo-hover-lift relative min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white p-4 shadow-xs",
        anim.className,
        className,
      )}
      style={anim.style}
    >
      <span data-stat-bar aria-hidden className="fo-tone-bar absolute inset-x-0 top-0 h-1" />
      <div className="flex items-start justify-between gap-3">
        <span className="min-w-0 text-xs font-medium text-slate-500">{label}</span>
        <span data-stat-icon className="fo-tone-chip shrink-0 rounded-lg p-2">
          <Icon className="h-4 w-4" aria-hidden />
        </span>
      </div>
      <p className="mt-2 truncate text-2xl font-bold tabular-nums text-slate-900">
        <span data-stat-value aria-hidden>
          {shown}
        </span>
        <span className="sr-only">{finalText}</span>
      </p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
      {pct !== null && (
        <div
          role="progressbar"
          aria-label={progressLabel ?? label}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(pct)}
          className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-100"
        >
          <div
            className="fo-tone-fill h-full rounded-full transition-[width] duration-700 ease-out"
            style={{ width: `${pct}%` }}
          />
        </div>
      )}
    </div>
  );
}

/** Khối xương nhấp nháy nhẹ. */
export function Bone({ className }: { className?: string }) {
  return <div aria-hidden className={cn("fo-skeleton", className)} />;
}

/** Vỏ trạng thái đang tải: có nhãn cho trình đọc màn hình, bên trong là các khối xương. */
export function SkeletonRegion({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div data-skeleton role="status" aria-label={label} aria-busy="true" className={className}>
      <span className="sr-only">{label}</span>
      {children}
    </div>
  );
}

/** Xương cho một hàng thẻ số. */
export function StatCardsSkeleton({ count = 4, className }: { count?: number; className?: string }) {
  return (
    <div className={cn("grid grid-cols-2 gap-3 lg:grid-cols-4", className)}>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-start justify-between">
            <Bone className="h-3 w-20" />
            <Bone className="h-8 w-8" />
          </div>
          <Bone className="mt-3 h-7 w-16" />
        </div>
      ))}
    </div>
  );
}

/** Xương cho danh sách (hàng có biểu tượng + 2 dòng chữ). */
export function ListSkeleton({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn("space-y-0", className)}>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-start gap-3 border-b border-slate-100 p-4">
          <Bone className="h-8 w-8 shrink-0" />
          <div className="min-w-0 flex-1 space-y-2">
            <Bone className="h-3.5 w-3/5" />
            <Bone className="h-3 w-2/5" />
          </div>
        </div>
      ))}
    </div>
  );
}

/** Xương cho cả một trang: tiêu đề + thẻ số + khối nội dung. */
export function PageSkeleton({ label = "Đang tải", stats = 4 }: { label?: string; stats?: number }) {
  return (
    <SkeletonRegion label={label} className="space-y-6 p-4 md:p-6">
      <div className="space-y-2">
        <Bone className="h-6 w-48" />
        <Bone className="h-3.5 w-72 max-w-full" />
      </div>
      {stats > 0 && <StatCardsSkeleton count={stats} />}
      <Bone className="h-48 w-full rounded-xl" />
    </SkeletonRegion>
  );
}

const ART: Record<"inbox" | "calendar" | "chart" | "docs", ReactNode> = {
  inbox: (
    <>
      <rect x="18" y="30" width="84" height="50" rx="10" className="fill-[hsl(var(--accent))]" />
      <path
        d="M18 58h24l6 10h24l6-10h24"
        className="fill-none stroke-[hsl(var(--primary))]"
        strokeWidth="3"
        strokeLinejoin="round"
      />
      <rect
        x="40"
        y="16"
        width="40"
        height="30"
        rx="5"
        className="fill-[hsl(var(--card))] stroke-[hsl(var(--border))]"
        strokeWidth="2"
      />
      <path
        d="M48 26h24M48 34h16"
        className="stroke-[hsl(var(--muted-foreground))]"
        strokeWidth="2.5"
        strokeLinecap="round"
      />
    </>
  ),
  calendar: (
    <>
      <rect x="22" y="22" width="76" height="62" rx="10" className="fill-[hsl(var(--accent))]" />
      <rect x="22" y="22" width="76" height="16" rx="8" className="fill-[hsl(var(--primary))]" />
      <path d="M40 16v12M80 16v12" className="stroke-[hsl(var(--foreground))]" strokeWidth="3" strokeLinecap="round" />
      <path
        d="M36 52h10M55 52h10M74 52h10M36 68h10M55 68h10"
        className="stroke-[hsl(var(--muted-foreground))]"
        strokeWidth="4"
        strokeLinecap="round"
      />
    </>
  ),
  chart: (
    <>
      <rect x="16" y="20" width="88" height="64" rx="10" className="fill-[hsl(var(--accent))]" />
      <path
        d="M30 70V58M46 70V48M62 70V54M78 70V40M94 70V62"
        className="stroke-[hsl(var(--primary))]"
        strokeWidth="7"
        strokeLinecap="round"
      />
      <path d="M26 74h72" className="stroke-[hsl(var(--border))]" strokeWidth="2" />
    </>
  ),
  docs: (
    <>
      <rect x="30" y="22" width="52" height="64" rx="8" className="fill-[hsl(var(--accent))]" />
      <rect
        x="40"
        y="14"
        width="52"
        height="64"
        rx="8"
        className="fill-[hsl(var(--card))] stroke-[hsl(var(--border))]"
        strokeWidth="2"
      />
      <path
        d="M50 32h32M50 42h32M50 52h20"
        className="stroke-[hsl(var(--muted-foreground))]"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <circle cx="86" cy="74" r="10" className="fill-[hsl(var(--primary))]" />
      <path
        d="M82 74h8M86 70v8"
        className="stroke-[hsl(var(--primary-foreground))]"
        strokeWidth="2.5"
        strokeLinecap="round"
      />
    </>
  ),
};

/** Trạng thái trống: hình minh hoạ nhỏ (màu theo token) + chữ sẵn có. */
export function EmptyState({
  art = "inbox",
  title,
  children,
  className,
  compact = false,
  titleAs: Title = "p",
}: {
  art?: keyof typeof ART;
  title?: ReactNode;
  titleAs?: "p" | "h2" | "h3";
  children?: ReactNode;
  className?: string;
  compact?: boolean;
}) {
  return (
    <div
      data-empty-state
      className={cn("flex flex-col items-center text-center", compact ? "py-4" : "py-8", className)}
    >
      <svg
        viewBox="0 0 120 100"
        aria-hidden
        className={cn("fo-fade-up", compact ? "h-14 w-16" : "h-20 w-24")}
        xmlns="http://www.w3.org/2000/svg"
      >
        {ART[art]}
      </svg>
      {title && <Title className="mt-3 text-sm font-semibold text-slate-700">{title}</Title>}
      {children && <div className="mt-1 max-w-xs text-xs leading-5 text-slate-500">{children}</div>}
    </div>
  );
}

/** Số đếm lên dùng trong đoạn chữ (ví dụ "3 tầng"); người đọc màn hình nghe số cuối. */
export function CountUp({ value, suffix = "", className }: { value: number; suffix?: string; className?: string }) {
  const n = useCountUp(value);
  return (
    <span className={className}>
      <span aria-hidden>
        {Math.round(n)}
        {suffix}
      </span>
      <span className="sr-only">
        {value}
        {suffix}
      </span>
    </span>
  );
}
