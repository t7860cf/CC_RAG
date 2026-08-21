import type { IngestionTask } from "../../api/ingestion";

const statusLabels: Record<string, string> = {
  queued: "等待处理",
  running: "处理中",
  succeeded: "已完成",
  failed: "处理失败",
  cancelled: "已取消",
};

const userStageLabels: Record<string, string> = {
  waiting_upload: "等待上传",
  profile_ready: "已生成上传前检测",
  duplicate_pending: "发现重复文件",
  ready_to_parse: "等待解析预览",
  parsing: "解析预览中",
  ready_to_confirm: "解析预览完成",
  indexing: "入库处理中",
  indexed: "已提交入库",
  failed: "处理失败",
};

const stageLabels: Record<string, string> = {
  uploaded: "已生成上传前检测",
  profile: "已生成上传前检测",
  profile_completed: "已生成上传前检测",
  parse_pending: "等待解析预览",
  parsing: "解析预览中",
  parse_completed: "解析预览完成",
  parsed: "解析预览完成",
  index_pending: "等待确认入库",
  indexing: "入库处理中",
  index_completed: "已提交入库",
};

function formatElapsed(elapsedSeconds?: number | null) {
  if (elapsedSeconds === null || elapsedSeconds === undefined || elapsedSeconds < 1) return "刚刚开始";
  if (elapsedSeconds < 60) return `${Math.round(elapsedSeconds)} 秒`;
  const minutes = Math.floor(elapsedSeconds / 60);
  const seconds = Math.round(elapsedSeconds - minutes * 60);
  return `${minutes} 分 ${seconds} 秒`;
}

export function userWorkflowStatus(task?: IngestionTask | null) {
  if (!task) return "等待上传";
  if (task.user_stage && userStageLabels[task.user_stage]) return userStageLabels[task.user_stage];
  if (task.status === "failed") return "处理失败";
  if (task.stage && stageLabels[task.stage]) return stageLabels[task.stage];
  if (task.status && statusLabels[task.status]) return statusLabels[task.status];
  return "处理中";
}

export function IngestionTaskStatus({ task, errorMessage }: { task?: IngestionTask | null; errorMessage?: string }) {
  const error = errorMessage || task?.error_message || "";
  const userMessage = task ? task.user_message || task.message || "" : "";

  return (
    <dl className="status-grid ingestion-status">
      <div>
        <dt>流程状态</dt>
        <dd>{userWorkflowStatus(task)}</dd>
      </div>
      <div>
        <dt>已耗时</dt>
        <dd>{formatElapsed(task?.elapsed_seconds)}</dd>
      </div>
      <div>
        <dt>最近更新</dt>
        <dd>{task?.updated_at || userMessage || "-"}</dd>
      </div>
      <div>
        <dt>错误原因</dt>
        <dd>{error || "暂无错误"}</dd>
      </div>
    </dl>
  );
}
