import { useEffect, useState } from "react";
import { useWorkbench } from "../app/providers";
import { getPipelineStatus, listTasks, recoverTasks, type PipelineStatus, type TaskRecord } from "../api/indexing";
import { listQueries, type QueryDebug, type QueryRecord } from "../api/query";
import { QueryDebugPanel } from "../components/query/QueryDebugPanel";

const statusLabels: Record<string, string> = {
  submitted: "已提交",
  processing: "处理中",
  running: "运行中",
  processed: "已处理",
  completed: "已完成",
  success: "成功",
  failed: "失败",
};

function formatStatusLabel(status?: string | null) {
  if (!status) return "未知状态";
  return statusLabels[status] || status;
}

export function DebugPage() {
  const { knowledgeBaseId } = useWorkbench();
  const [queries, setQueries] = useState<QueryRecord[]>([]);
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [pipelineStatus, setPipelineStatus] = useState<PipelineStatus | null>(null);
  const [debug, setDebug] = useState<QueryDebug | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  async function handleRefreshDebug() {
    try {
      setErrorMessage("");
      const [nextQueries, nextTasks, nextPipelineStatus] = await Promise.all([
        listQueries(knowledgeBaseId),
        listTasks(knowledgeBaseId),
        getPipelineStatus(knowledgeBaseId),
      ]);
      setQueries(nextQueries);
      setTasks(nextTasks);
      setPipelineStatus(nextPipelineStatus);
      setDebug(nextQueries[0]?.debug || null);
      setStatusMessage("诊断信息已刷新");
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "诊断信息加载失败");
    }
  }

  async function handleRecoverTasks() {
    try {
      setErrorMessage("");
      const result = await recoverTasks(knowledgeBaseId);
      setStatusMessage(result.message || `已恢复 ${result.recovered ?? 0} 个任务`);
      await handleRefreshDebug();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "恢复任务失败");
    }
  }

  useEffect(() => {
    handleRefreshDebug();
  }, [knowledgeBaseId]);

  return (
    <section className="page">
      <header className="page-header">
        <span>问题定位</span>
        <h1>检索调试</h1>
        <p>查看最近一次 query debug、引用统计、warnings、raw_summary、任务队列和 pipeline 状态。</p>
      </header>

      <div className="toolbar">
        <button type="button" onClick={handleRefreshDebug}>
          刷新诊断
        </button>
        <button type="button" onClick={handleRecoverTasks}>
          恢复任务
        </button>
        {statusMessage ? <span>{statusMessage}</span> : null}
        {errorMessage ? <span className="error-text">{errorMessage}</span> : null}
      </div>

      <div className="panel-grid">
        <article>
          <h2>Pipeline</h2>
          <dl>
            <div>
              <dt>状态</dt>
              <dd>{formatStatusLabel(pipelineStatus?.status)}</dd>
            </div>
            <div>
              <dt>队列</dt>
              <dd>{pipelineStatus?.queue_size ?? "-"}</dd>
            </div>
          </dl>
        </article>

        <article>
          <h2>最近任务</h2>
          <ul className="compact-list">
            {tasks.map((task, index) => (
              <li key={task.task_id || task.id || index}>
                <span>{task.task_id || task.id || task.document_id || "未命名任务"}</span>
                <span className="status-badge">{formatStatusLabel(task.status || task.stage)}</span>
              </li>
            ))}
          </ul>
        </article>

        <article>
          <h2>最近查询</h2>
          <ul className="compact-list">
            {queries.map((query, index) => (
              <li key={query.id || `${query.question}-${index}`}>
                <span>{query.question}</span>
                <strong>{query.mode || "-"}</strong>
              </li>
            ))}
          </ul>
        </article>
      </div>

      <QueryDebugPanel debug={debug} />
    </section>
  );
}
