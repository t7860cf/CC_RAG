import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

type WorkbenchContextValue = {
  apiBaseUrl: string;
  knowledgeBaseId: string;
  setKnowledgeBaseId: (value: string) => void;
};

const WorkbenchContext = createContext<WorkbenchContextValue | null>(null);

export function WorkbenchProvider({ children }: { children: ReactNode }) {
  const [knowledgeBaseId, setKnowledgeBaseId] = useState("");
  const apiBaseUrl = localStorage.getItem("ragFusionApiBase") || "http://127.0.0.1:8081";
  const value = useMemo(
    () => ({ apiBaseUrl, knowledgeBaseId, setKnowledgeBaseId }),
    [apiBaseUrl, knowledgeBaseId]
  );

  return <WorkbenchContext.Provider value={value}>{children}</WorkbenchContext.Provider>;
}

export function useWorkbench() {
  const value = useContext(WorkbenchContext);
  if (!value) {
    throw new Error("useWorkbench must be used inside WorkbenchProvider");
  }
  return value;
}
