import { useState } from "react";
import { useWorkbench } from "../app/providers";
import { parseDocument, type ParseDocumentResponse } from "../api/parsing";

const parserOptions = [
  { value: "mineru", label: "MinerU" },
  { value: "docling", label: "Docling" },
  { value: "paddleocr", label: "PaddleOCR" },
];

const parseMethodOptions = [
  { value: "auto", label: "自动" },
  { value: "ocr", label: "OCR 优先" },
  { value: "txt", label: "文本提取" },
];

export function DocumentParsingPage() {
  const { knowledgeBaseId } = useWorkbench();
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [parserName, setParserName] = useState("mineru");
  const [parseMethod, setParseMethod] = useState("auto");
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [result, setResult] = useState<ParseDocumentResponse | null>(null);

  async function handleParseDocument() {
    if (!selectedFile) {
      setErrorMessage("请选择要解析的 PDF、DOCX 或其他文档文件");
      return;
    }

    try {
      setIsLoading(true);
      setErrorMessage("");
      const response = await parseDocument(knowledgeBaseId, selectedFile, parserName, parseMethod);
      setResult(response);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "文档解析失败");
    } finally {
      setIsLoading(false);
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <span>上游解析入口</span>
        <h1>文档解析</h1>
        <p>上传 PDF、DOCX 等复杂文档，调用产品 API 触发解析，并查看 content_list block 统计和抽样预览。</p>
      </header>

      <div className="panel-grid">
        <article>
          <strong>解析文件</strong>
          <label className="field">
            <span>选择文件</span>
            <input type="file" onChange={(event) => setSelectedFile(event.target.files?.[0] || null)} />
          </label>
          <p>{selectedFile ? `已选择：${selectedFile.name}` : "支持 PDF、DOCX、PPTX、图片等由后端解析器支持的文件。"}</p>
        </article>

        <article>
          <strong>解析设置</strong>
          <label className="field">
            <span>解析器</span>
            <select value={parserName} onChange={(event) => setParserName(event.target.value)}>
              {parserOptions.map((option) => (
                <option value={option.value} key={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>解析方式</span>
            <select value={parseMethod} onChange={(event) => setParseMethod(event.target.value)}>
              {parseMethodOptions.map((option) => (
                <option value={option.value} key={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </article>

        <article>
          <strong>解析任务</strong>
          <button type="button" onClick={handleParseDocument} disabled={isLoading}>
            {isLoading ? "解析中" : "开始解析"}
          </button>
          {errorMessage ? <p className="error-text">{errorMessage}</p> : null}
          {result ? <p>任务 {result.task_id} 已返回，状态：{result.status}</p> : <p>提交后展示解析状态、block 类型统计和抽样预览。</p>}
        </article>
      </div>

      {result ? (
        <section className="split-panel">
          <article>
            <h2>解析状态</h2>
            <dl className="status-grid">
              <div>
                <dt>文档 ID</dt>
                <dd>{result.document_id}</dd>
              </div>
              <div>
                <dt>任务 ID</dt>
                <dd>{result.task_id}</dd>
              </div>
              <div>
                <dt>解析器</dt>
                <dd>{result.parser}</dd>
              </div>
              <div>
                <dt>解析方式</dt>
                <dd>{result.parse_method}</dd>
              </div>
              <div>
                <dt>RAG-Anything 文档</dt>
                <dd>{result.raganything_doc_id || "-"}</dd>
              </div>
              <div>
                <dt>content_list block 总数</dt>
                <dd>{result.content_block_count}</dd>
              </div>
            </dl>
          </article>

          <article>
            <h2>content_list block 统计</h2>
            <div className="block-stat-grid">
              {Object.entries(result.content_type_counts).map(([type, count]) => (
                <div className="block-stat-card" key={type}>
                  <span>{type}</span>
                  <strong>{count}</strong>
                </div>
              ))}
            </div>
          </article>
        </section>
      ) : null}

      {result ? (
        <section className="result-panel">
          <h2>抽样预览</h2>
          {result.preview_blocks.length ? (
            <div className="preview-block-list">
              {result.preview_blocks.map((block, index) => (
                <article className="preview-block" key={`${block.type}-${index}`}>
                  <strong>
                    {block.type}
                    {block.page_idx !== null && block.page_idx !== undefined ? ` | 第 ${block.page_idx + 1} 页` : ""}
                  </strong>
                  <p>{block.text}</p>
                </article>
              ))}
            </div>
          ) : (
            <p>后端未返回可展示的 preview_blocks。</p>
          )}
        </section>
      ) : null}
    </section>
  );
}
