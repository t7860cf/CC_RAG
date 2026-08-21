type SourceTextValue =
  | string
  | null
  | undefined
  | {
      content?: string | null;
      text?: string | null;
    };

function sourceText(value?: SourceTextValue) {
  if (!value) return "";
  if (typeof value === "string") return value.trim();
  return (value.content || value.text || "").trim();
}

export function readableSourceText(value?: SourceTextValue) {
  return sourceText(value)
    .replace(new RegExp("<" + "table\\b[\\s\\S]*?<\\/table>", "gi"), "[表格来源]")
    .replace(new RegExp("<" + "drawing\\b[^>]*\\/?>", "gi"), "[图片/绘图来源]")
    .replace(new RegExp("<" + "image\\b[^>]*\\/?>", "gi"), "[图片来源]")
    .replace(new RegExp("<" + "img\\b[^>]*\\/?>", "gi"), "[图片来源]")
    .replace(new RegExp("<" + "equation\\b[\\s\\S]*?<\\/equation>", "gi"), "[公式来源]")
    .replace(new RegExp("<\\/?" + "sup\\b[^>]*>", "gi"), "")
    .replace(/\s+/g, " ")
    .trim();
}
