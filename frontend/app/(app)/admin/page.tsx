"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import api, { getApiErrorMessage } from "@/lib/api";
import { StatsCards, UsersTable, type AdminStats, type AdminUser } from "@/components/AdminTable";
import { InvitesPanel } from "@/components/AdminInvites";
import { EmptyState, PageSkeleton, SkeletonRegion, StatCardsSkeleton, fadeUp } from "@/components/lively";

export default function AdminPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [dataLoading, setDataLoading] = useState(false);

  const load = useCallback(async () => {
    setDataLoading(true);
    setError(null);
    try {
      const [s, u] = await Promise.all([api.get<AdminStats>("/admin/stats"), api.get<AdminUser[]>("/admin/users")]);
      setStats(s.data);
      setUsers(Array.isArray(u.data) ? u.data : []);
    } catch (e) {
      setStats(null);
      setUsers([]);
      setError(getApiErrorMessage(e));
    } finally {
      setDataLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!loading && user && user.role !== "admin") {
      router.replace("/chat");
    }
  }, [loading, user, router]);

  useEffect(() => {
    if (user?.role === "admin") load();
  }, [user, load]);

  if (loading || !user) {
    return <PageSkeleton label="Đang tải..." />;
  }

  if (user.role !== "admin") {
    return null;
  }

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6 space-y-8">
      <div className="fo-fade-up">
        <h1 className="fo-title-accent text-xl font-semibold">Bảng quản trị</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Tài khoản đăng nhập: {user.email} ({user.role})
        </p>
      </div>

      {error && (
        <div className="rounded-md border border-destructive/50 bg-destructive/10 text-destructive text-sm px-4 py-3">
          {error}
          <p className="mt-2 text-xs text-muted-foreground">
            Chỉ user có role <strong>admin</strong> mới xem được trang này. User đầu tiên đăng ký sẽ là admin.
          </p>
        </div>
      )}

      {dataLoading && !stats && !error && (
        <SkeletonRegion label="Đang tải thống kê...">
          <StatCardsSkeleton className="sm:grid-cols-2" />
        </SkeletonRegion>
      )}

      {stats && <StatsCards stats={stats} />}

      <div className={fadeUp(2).className} style={fadeUp(2).style}>
        <h2 className="font-medium mb-3">Người dùng ({users.length})</h2>
        {users.length === 0 && !dataLoading && !error ? (
          <EmptyState art="inbox" className="rounded-lg border">
            Chưa có người dùng.
          </EmptyState>
        ) : (
          <UsersTable users={users} onRefresh={load} />
        )}
      </div>

      <div className={fadeUp(3).className} style={fadeUp(3).style}>
        <h2 className="font-medium mb-1">Lời mời đăng ký</h2>
        <p className="text-sm text-muted-foreground mb-3">
          Khi máy chủ chạy SIGNUP_MODE=invite (mặc định ở production), chỉ người có mã mời mới tạo được tài khoản.
        </p>
        <InvitesPanel />
      </div>
    </div>
  );
}
