"use client";
import type { AnswerTier, EvidenceBundle } from "@/lib/api";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { LoaderCircle, MessageSquareText } from "lucide-react";
import type { AssistantEvidence } from "@/components/field/CaseAssistantPanel";
import CaseDetail, { CaseDetailPlaceholder } from "@/components/field/CaseDetail";
import CaseQueue from "@/components/field/CaseQueue";
import CaseStats from "@/components/field/CaseStats";
import FieldPageHeader from "@/components/field/FieldPageHeader";
import FieldSyncNotices from "@/components/field/FieldSyncNotices";
import KnowledgePanel from "@/components/field/KnowledgePanel";
import NewCaseForm, { EMPTY_CASE_FORM, type NewCaseFormValues } from "@/components/field/NewCaseForm";
import TeamPanel from "@/components/field/TeamPanel";
import {
  createQueueScope,
  discardRejected,
  flush,
  legacyPendingCount,
  pending,
  rejected,
  retryRejected,
  send,
  type QueuedAction,
} from "@/lib/offlineQueue";
import { useAuth } from "@/lib/auth";
import { loadSnapshot, saveSnapshot } from "@/lib/caseCache";
import api, {
  currentSession,
  getApiErrorMessage,
  type DocItem,
  type FieldCase,
  type FieldMember,
  type FieldStatus,
  type FieldWorkspace,
} from "@/lib/api";

/**
 * Màn "Ca sửa hiện trường". Trang giữ toàn bộ trạng thái (dữ liệu đội, hàng đợi offline, bản nháp
 * đang gõ) và các thao tác; phần hiển thị nằm trong components/field/. Hành vi được khoá bằng
 * tests/test_web_field_page_e2e.py.
 */
export default function FieldOperationsPage() {
  const { user } = useAuth();
  const [workspaces, setWorkspaces] = useState<FieldWorkspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState<number | null>(null);
  const [cases, setCases] = useState<FieldCase[]>([]);
  const [members, setMembers] = useState<FieldMember[]>([]);
  const [docs, setDocs] = useState<DocItem[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  // M12: đóng ca luôn qua biên bản — chọn "Đã hoàn tất" mở hộp thoại thay vì đổi trạng thái thẳng.
  const [closing, setClosing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState<NewCaseFormValues>(EMPTY_CASE_FORM);
  const [busy, setBusy] = useState(false);
  // Hàng đợi khi mất sóng: số thao tác đang chờ gửi, và dòng báo cho người dùng.
  const [queued, setQueued] = useState<QueuedAction[]>([]);
  const [rejectedActions, setRejectedActions] = useState<QueuedAction[]>([]);
  const [legacyCount, setLegacyCount] = useState(0);
  const userId = user?.id;
  const queueScope = useMemo(
    () => (userId && workspaceId ? createQueueScope(api.defaults.baseURL!, userId, workspaceId) : null),
    [userId, workspaceId],
  );
  const [notice, setNotice] = useState("");
  const [online, setOnline] = useState(true);
  const [note, setNote] = useState("");
  const [stepTitle, setStepTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [answerEvidence, setAnswerEvidence] = useState<AssistantEvidence>({});
  const [memberEmail, setMemberEmail] = useState("");
  const [snapshotAt, setSnapshotAt] = useState<string | null>(null);

  const selectedCase = useMemo(() => cases.find((item) => item.id === selectedId) ?? null, [cases, selectedId]);

  const load = useCallback(
    async (id?: number | null) => {
      setError("");
      try {
        const wsResponse = await api.get<FieldWorkspace[]>("/field/workspaces");
        const available = wsResponse.data;
        setWorkspaces(available);
        const savedId = Number(localStorage.getItem("field_workspace_id"));
        const active = available.find((item) => item.id === (id ?? savedId)) ?? available[0] ?? null;
        if (!active) {
          setWorkspaceId(null);
          setCases([]);
          setMembers([]);
          setDocs([]);
          return;
        }
        setWorkspaceId(active.id);
        localStorage.setItem("field_workspace_id", String(active.id));
        const [caseResponse, memberResponse, docResponse] = await Promise.all([
          api.get<FieldCase[]>(`/field/cases?workspace_id=${active.id}`),
          api.get<FieldMember[]>(`/field/workspaces/${active.id}/members`),
          api.get<DocItem[]>(`/documents?workspace_id=${active.id}`),
        ]);
        setCases(caseResponse.data);
        setMembers(memberResponse.data);
        setDocs(docResponse.data);
        setSnapshotAt(null);
        setSelectedId((previous) =>
          caseResponse.data.some((item) => item.id === previous) ? previous : (caseResponse.data[0]?.id ?? null),
        );
        if (user) {
          void saveSnapshot(api.defaults.baseURL!, user.id, {
            workspaces: available,
            workspaceId: active.id,
            cases: caseResponse.data,
            members: memberResponse.data,
            docs: docResponse.data,
          });
        }
      } catch (err) {
        // Mất mạng (không có phản hồi): mở bản lưu gần nhất để kỹ thuật viên vẫn xem được ca.
        const offline = !(err as { response?: unknown })?.response;
        const snapshot = offline && user ? await loadSnapshot(api.defaults.baseURL!, user.id, id ?? null) : null;
        if (snapshot) {
          setWorkspaces(snapshot.workspaces);
          setWorkspaceId(snapshot.workspaceId);
          setCases(snapshot.cases);
          setMembers(snapshot.members);
          setDocs(snapshot.docs);
          setSnapshotAt(snapshot.savedAt);
          setSelectedId((previous) =>
            snapshot.cases.some((item) => item.id === previous) ? previous : (snapshot.cases[0]?.id ?? null),
          );
        } else {
          setError(getApiErrorMessage(err));
        }
      } finally {
        setLoading(false);
      }
    },
    [user],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const refreshQueue = useCallback(async () => {
    if (!queueScope) return;
    const [waiting, failed, legacy] = await Promise.all([
      pending(queueScope),
      rejected(queueScope),
      legacyPendingCount(),
    ]);
    setQueued(waiting);
    setRejectedActions(failed);
    setLegacyCount(legacy);
  }, [queueScope]);

  // Capture the session and validate ownership again for every replay: a login switch
  // (new session epoch) must never replay the previous account's queued edits.
  const queueSender = useCallback(() => {
    const epoch = currentSession();
    return (method: "post" | "patch", url: string, body: Record<string, unknown>) => {
      const current = JSON.parse(localStorage.getItem("rag_user") || "null");
      if (!queueScope || !epoch || current?.id !== queueScope.userId || currentSession() !== epoch) {
        return Promise.reject(new Error("Hàng đợi đang chờ đăng nhập lại đúng tài khoản."));
      }
      return api.request({ method, url, data: body });
    };
  }, [queueScope]);

  const syncQueue = useCallback(async () => {
    if (!queueScope) return;
    try {
      const { sent } = await flush(queueScope, queueSender());
      await refreshQueue();
      if (sent > 0) {
        setNotice(`Đã gửi ${sent} thao tác đã lưu.`);
        await load(queueScope.workspaceId);
      }
    } catch (err) {
      setError(getApiErrorMessage(err));
    }
  }, [queueScope, queueSender, refreshQueue, load]);

  useEffect(() => {
    setQueued([]);
    setRejectedActions([]);
    const goOnline = () => {
      setOnline(true);
      void syncQueue();
    };
    const goOffline = () => setOnline(false);
    setOnline(navigator.onLine);
    void syncQueue();
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    const timer = window.setInterval(() => {
      if (navigator.onLine) void syncQueue();
    }, 20000);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
      window.clearInterval(timer);
    };
  }, [syncQueue]);

  async function reviewAction(action: QueuedAction, retry: boolean) {
    if (!queueScope) return;
    if (!retry && !window.confirm("Xóa thao tác bị từ chối khỏi thiết bị?")) return;
    try {
      if (retry) {
        await retryRejected(queueScope, action.id);
        await syncQueue();
      } else {
        await discardRejected(queueScope, action.id);
      }
      await refreshQueue();
    } catch (err) {
      setError(getApiErrorMessage(err));
    }
  }

  // Dòng thông báo tự tắt sau vài giây; nếu tắt ngay khi đồng bộ xong thì người
  // dùng không kịp thấy là thao tác của mình đã lên.
  useEffect(() => {
    if (!notice) return;
    const t = window.setTimeout(() => setNotice(""), 12000);
    return () => window.clearTimeout(t);
  }, [notice]);

  async function createCase(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.post<FieldCase>(`/field/workspaces/${workspaceId}/cases`, {
        ...form,
        title: form.title.trim(),
        symptom: form.symptom.trim(),
        customer_label: form.customer_label.trim() || null,
        address: form.address.trim() || null,
        device_model: form.device_model.trim() || null,
      });
      setForm(EMPTY_CASE_FORM);
      setFormOpen(false);
      await load(workspaceId);
      setSelectedId(response.data.id);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function updateStatus(status: FieldStatus) {
    if (!selectedCase) return;
    await queueCase("patch", `/field/cases/${selectedCase.id}`, { status }, `Đổi trạng thái ca #${selectedCase.id}`);
  }

  /**
   * Mọi thay đổi của một ca sửa đi qua đây. Còn mạng thì gửi thẳng; mất sóng thì
   * xếp vào hàng đợi trong máy và gửi lại khi có mạng, theo đúng thứ tự đã làm.
   * Mỗi thao tác mang một mã riêng nên lần gửi lại không tạo thêm bản ghi.
   */
  async function queueCase(method: "post" | "patch", url: string, body: Record<string, unknown>, label: string) {
    if (!queueScope) return false;
    setBusy(true);
    setError("");
    try {
      const { queued } = await send(queueScope, queueSender(), method, url, body, label);
      await refreshQueue();
      if (queued) {
        setNotice(`"${label}" đã lưu trong máy, đang chờ gửi khi kết nối và phiên đăng nhập hoạt động.`);
      } else {
        setNotice("");
        await load(workspaceId);
      }
      return true;
    } catch (err) {
      setError(getApiErrorMessage(err));
      await refreshQueue().catch(() => undefined);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function mutateCase(action: () => Promise<unknown>) {
    if (!workspaceId) return;
    setBusy(true);
    setError("");
    try {
      await action();
      await load(workspaceId);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function addNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedCase || !note.trim()) return;
    const detail = note.trim();
    if (await queueCase("post", `/field/cases/${selectedCase.id}/events`, { detail }, "Ghi nhận kết quả")) setNote("");
  }

  async function addStep(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedCase || !stepTitle.trim()) return;
    const title = stepTitle.trim();
    if (await queueCase("post", `/field/cases/${selectedCase.id}/steps`, { title }, `Thêm bước: ${title}`))
      setStepTitle("");
  }

  async function askAssistant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedCase || !question.trim()) return;
    setBusy(true);
    setError("");
    setAnswer("");
    setAnswerEvidence({});
    try {
      const response = await api.post<
        { answer: string; sources: string[]; answer_tier?: AnswerTier | null } & EvidenceBundle
      >(
        `/field/cases/${selectedCase.id}/assist`,
        { question: question.trim() },
        // Ollama chạy CPU có thể mất cả phút; mặc định 15s của axios là quá ngắn.
        { timeout: 180000 },
      );
      setAnswerEvidence(response.data);
      setAnswer(
        `${response.data.answer}${
          response.data.sources.length ? `\n\nNguồn: ${response.data.sources.join(", ")}` : ""
        }`,
      );
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function addMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !memberEmail.trim()) return;
    await mutateCase(() =>
      api.post(`/field/workspaces/${workspaceId}/members`, {
        email: memberEmail.trim(),
      }),
    );
    setMemberEmail("");
  }

  async function createWorkspace() {
    const name = window.prompt("Tên đội mới");
    if (!name?.trim()) return;
    setBusy(true);
    try {
      const response = await api.post<FieldWorkspace>("/field/workspaces", {
        name: name.trim(),
      });
      localStorage.setItem("field_workspace_id", String(response.data.id));
      await load(response.data.id);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function uploadKnowledge(file: File | undefined) {
    if (!file || !workspaceId) return;
    const body = new FormData();
    body.append("file", file);
    setBusy(true);
    setError("");
    try {
      await api.post(`/documents/upload?workspace_id=${workspaceId}`, body, {
        headers: { "Content-Type": "multipart/form-data" },
        // Lập chỉ mục file lớn (embedding theo batch có giãn cách) mất vài phút.
        timeout: 600000,
      });
      await load(workspaceId);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function assignCase(memberId: string) {
    if (!selectedCase) return;
    await mutateCase(() =>
      api.patch(`/field/cases/${selectedCase.id}`, {
        assigned_to: memberId ? Number(memberId) : null,
      }),
    );
  }

  async function completeStep(stepId: number, done: boolean) {
    if (!selectedCase) return;
    await queueCase(
      "patch",
      `/field/cases/${selectedCase.id}/steps/${stepId}`,
      {
        status: done ? "todo" : "done",
        result_note: done ? null : "Xác nhận hoàn tất tại hiện trường",
      },
      done ? "Bỏ đánh dấu một bước" : "Tick một bước checklist",
    );
  }

  const isOwner = workspaces.find((item) => item.id === workspaceId)?.role === "owner";

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[1500px] space-y-5 p-4 md:p-7">
        <FieldPageHeader
          workspaces={workspaces}
          workspaceId={workspaceId}
          onSelectWorkspace={(id) => {
            localStorage.setItem("field_workspace_id", String(id));
            void load(id);
          }}
          onCreateWorkspace={createWorkspace}
          onOpenForm={() => setFormOpen(true)}
        />

        <FieldSyncNotices
          snapshotAt={snapshotAt}
          error={error}
          online={online}
          queued={queued}
          notice={notice}
          legacyCount={legacyCount}
          rejectedActions={rejectedActions}
          onReview={(action, retry) => void reviewAction(action, retry)}
        />

        <CaseStats loading={loading} cases={cases} memberCount={members.length} />

        {formOpen && (
          <NewCaseForm
            form={form}
            onChange={setForm}
            busy={busy}
            onSubmit={createCase}
            onClose={() => setFormOpen(false)}
          />
        )}

        <div className="grid min-h-[560px] gap-5 xl:grid-cols-[minmax(360px,0.9fr)_minmax(520px,1.5fr)]">
          <CaseQueue
            cases={cases}
            loading={loading}
            selectedId={selectedId}
            onSelect={(id) => {
              setSelectedId(id);
              setAnswer("");
              setAnswerEvidence({});
            }}
            onRefresh={() => void load(workspaceId)}
          />

          <div className="space-y-5">
            {selectedCase ? (
              <CaseDetail
                item={selectedCase}
                members={members}
                isOwner={isOwner}
                currentUserId={user?.id}
                queue={queueCase}
                closing={closing}
                onOpenClosing={() => setClosing(true)}
                onCancelClosing={() => setClosing(false)}
                onClosed={() => {
                  setClosing(false);
                  void load(workspaceId);
                }}
                onStatusChange={(status) => void updateStatus(status)}
                onAssign={(memberId) => void assignCase(memberId)}
                onSaved={() => void load(workspaceId)}
                checklist={{
                  stepTitle,
                  onStepTitleChange: setStepTitle,
                  onAddStep: addStep,
                  onToggleStep: (stepId, done) => void completeStep(stepId, done),
                }}
                assistant={{
                  question,
                  onQuestionChange: setQuestion,
                  onAsk: askAssistant,
                  busy,
                  answer,
                  evidence: answerEvidence,
                }}
                log={{ note, onNoteChange: setNote, onAddNote: addNote }}
              />
            ) : (
              <CaseDetailPlaceholder />
            )}

            <KnowledgePanel docs={docs} isOwner={isOwner} onUpload={(file) => void uploadKnowledge(file)} />

            <TeamPanel
              members={members}
              isOwner={isOwner}
              memberEmail={memberEmail}
              onMemberEmailChange={setMemberEmail}
              onAddMember={addMember}
            />
            {busy && (
              <p className="flex items-center gap-2 text-xs text-slate-500">
                <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Đang lưu thay đổi...
              </p>
            )}
            <p className="flex items-center gap-1 text-[10px] text-slate-400">
              <MessageSquareText className="h-3 w-3" /> Bổ sung cho quy trình tổng đài hiện có, không thay thế; dữ liệu
              demo là giả lập.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
