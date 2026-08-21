import { useEffect, useState } from "react";

function setTaskStage(status: string | null, pipelineBusy = false) {
  if (!status && !pipelineBusy) return "空闲";
  if (status && /processed|completed|success/.test(status)) return "已完成";
  if (status === "failed") return "处理失败";
  if (pipelineBusy || status === "processing" || status === "running") return "索引处理中";
  return "等待处理";
}

export function TaskTimeline({
  status = null,
  pipelineBusy = false,
  hasActiveTask = false,
}: {
  status?: string | null;
  pipelineBusy?: boolean;
  hasActiveTask?: boolean;
}) {
  const [startedAt] = useState(Date.now());
  const [elapsedTimer, setElapsedTimer] = useState(0);
  const isActiveTask = pipelineBusy || status === "submitted" || status === "processing" || status === "running";

  function updateElapsed() {
    setElapsedTimer(Math.floor((Date.now() - startedAt) / 1000));
  }

  useEffect(() => {
    if (!isActiveTask) return undefined;
    const timer = setInterval(updateElapsed, 1000);
    return () => window.clearInterval(timer);
  }, [isActiveTask, startedAt]);

  return (
    <section className="task-timeline">
      <h2>LightRAG 入库任务</h2>
      {!hasActiveTask && !pipelineBusy ? <p>暂无运行中的入库任务。</p> : null}
      <dl>
        {isActiveTask ? (
          <div>
            <dt>已等待</dt>
            <dd>{elapsedTimer} 秒</dd>
          </div>
        ) : null}
        <div>
          <dt>当前阶段</dt>
          <dd>{setTaskStage(status, pipelineBusy)}</dd>
        </div>
      </dl>
    </section>
  );
}
