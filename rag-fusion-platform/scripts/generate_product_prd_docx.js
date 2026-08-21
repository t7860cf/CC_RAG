const fs = require("fs");
const path = require("path");

const {
  AlignmentType,
  BorderStyle,
  Document,
  Footer,
  Header,
  HeadingLevel,
  ImageRun,
  LevelFormat,
  PageBreak,
  PageNumber,
  Packer,
  Paragraph,
  ShadingType,
  Table,
  TableCell,
  TableLayoutType,
  TableRow,
  TextRun,
  WidthType,
} = require("docx");
const { chromium } = require("playwright");
const sharp = require("sharp");

const root = path.resolve(__dirname, "..");
const markdownPath = process.argv[2]
  ? path.resolve(process.argv[2])
  : path.join(root, "docs", "product", "rag-fusion-platform-prd-2026-07-16.md");
const outputPath = process.argv[3]
  ? path.resolve(process.argv[3])
  : markdownPath.replace(/\.md$/i, ".docx");
const assetDir = path.join(path.dirname(outputPath), "assets", "rag-fusion-platform-prd-2026-07-16");

const mermaidScript = process.env.MERMAID_SCRIPT;
const browserPath = process.env.BROWSER_PATH;

if (!mermaidScript || !fs.existsSync(mermaidScript)) {
  throw new Error("MERMAID_SCRIPT must point to mermaid.min.js");
}
if (!browserPath || !fs.existsSync(browserPath)) {
  throw new Error("BROWSER_PATH must point to a Chromium-compatible browser executable");
}

const diagramTitles = [
  "功能架构图",
  "逻辑架构图",
  "核心数据对象关系图",
  "文件上传与前置检查流程图",
  "解析预览与人工确认流程图",
  "确认入库、替换与状态收敛流程图",
  "查询规划与检索候选流程图",
  "答案生成与证据绑定流程图",
  "用户证据发布与来源入口流程图",
  "来源核验闭环图",
  "文档与任务状态机",
  "阶段四目标分解图",
];

const tocEntries = [
  ["1. 状态标记", 3],
  ["2. 产品概述", 3],
  ["3. 用户与使用场景", 5],
  ["4. 产品原则与职责边界", 5],
  ["5. 版本范围与阶段状态", 6],
  ["6. 功能架构", 7],
  ["7. 功能需求", 8],
  ["8. 逻辑架构", 13],
  ["9. 核心数据对象", 15],
  ["10. 文档上传与入库流程", 17],
  ["11. 检索、答案与证据生成流程", 20],
  ["12. 来源核验闭环", 23],
  ["13. 文档与任务状态", 24],
  ["14. 用量审计", 25],
  ["15. 非功能需求", 26],
  ["16. 当前版本验收标准", 27],
  ["17. 阶段四规划", 29],
  ["18. 风险与边界", 31],
  ["19. 发布判定", 31],
  ["20. 术语表", 32],
];

function extractMermaid(markdown) {
  const diagrams = [];
  const pattern = /```mermaid\s*\n([\s\S]*?)```/g;
  let match;
  while ((match = pattern.exec(markdown)) !== null) {
    diagrams.push(match[1].trim());
  }
  return diagrams;
}

async function renderMermaid(diagrams) {
  fs.mkdirSync(assetDir, { recursive: true });
  const browser = await chromium.launch({
    executablePath: browserPath,
    headless: true,
    args: ["--disable-gpu", "--no-sandbox", "--font-render-hinting=none"],
  });
  const page = await browser.newPage({
    viewport: { width: 4200, height: 3000 },
    deviceScaleFactor: 1.5,
  });
  await page.setContent("<!doctype html><html><head><meta charset='utf-8'></head><body></body></html>");
  await page.addScriptTag({ path: mermaidScript });
  await page.evaluate(() => {
    window.mermaid.initialize({
      startOnLoad: false,
      securityLevel: "loose",
      theme: "base",
      flowchart: { curve: "basis", htmlLabels: true, useMaxWidth: false },
      themeVariables: {
        fontFamily: "Microsoft YaHei, Arial, sans-serif",
        fontSize: "18px",
        primaryTextColor: "#17212b",
        lineColor: "#64748b",
        background: "#ffffff",
      },
    });
  });

  const rendered = [];
  try {
    for (let index = 0; index < diagrams.length; index += 1) {
      const result = await page.evaluate(
        async ({ code, id }) => window.mermaid.render(id, code),
        { code: diagrams[index], id: `ragFusionPrdDiagram${index + 1}` },
      );
      const svg = result.svg
        .replace(/<svg /, '<svg xmlns="http://www.w3.org/2000/svg" ')
        .replace(/style="max-width:[^"]*;"/g, "");
      const baseName = `diagram-${String(index + 1).padStart(2, "0")}`;
      const svgPath = path.join(assetDir, `${baseName}.svg`);
      const pngPath = path.join(assetDir, `${baseName}.png`);
      fs.writeFileSync(svgPath, svg, "utf8");

      await page.setContent(
        `<!doctype html><html><head><meta charset="utf-8"><style>` +
          `html,body{margin:0;padding:0;background:#fff}#frame{display:inline-block;padding:24px;background:#fff}` +
          `#frame svg{display:block;max-width:none!important;height:auto}` +
          `</style></head><body><div id="frame">${svg}</div></body></html>`,
      );
      await page.locator("#frame svg").evaluate((element) => {
        const bounds = element.getBoundingClientRect();
        const minimumWidth = 2400;
        if (bounds.width >= minimumWidth || bounds.width === 0) return;
        element.style.width = `${minimumWidth}px`;
        element.style.height = `${Math.round((bounds.height / bounds.width) * minimumWidth)}px`;
      });
      const frame = page.locator("#frame");
      await frame.screenshot({ path: pngPath, type: "png" });

      const metadata = await sharp(pngPath).metadata();
      rendered.push({
        svgPath,
        pngPath,
        width: metadata.width || 2400,
        height: metadata.height || 1400,
      });
      process.stdout.write(`rendered ${baseName}: ${metadata.width}x${metadata.height}\n`);
    }
  } finally {
    await browser.close();
  }
  return rendered;
}

function stripInlineMarkdown(value) {
  return value
    .replace(/\[([^\]]+)\]\([^\)]+\)/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .trim();
}

function inlineRuns(value, options = {}) {
  const runs = [];
  const text = value.replace(/\[([^\]]+)\]\([^\)]+\)/g, "$1");
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  let match;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) {
      runs.push(new TextRun({ text: text.slice(last, match.index), ...options }));
    }
    const token = match[0];
    if (token.startsWith("**")) {
      runs.push(new TextRun({ text: token.slice(2, -2), bold: true, ...options }));
    } else {
      runs.push(
        new TextRun({
          text: token.slice(1, -1),
          font: "Cascadia Mono",
          color: "0F5C55",
          shading: { type: ShadingType.CLEAR, fill: "E8F5F2" },
          ...options,
        }),
      );
    }
    last = pattern.lastIndex;
  }
  if (last < text.length) {
    runs.push(new TextRun({ text: text.slice(last), ...options }));
  }
  return runs.length ? runs : [new TextRun({ text: "", ...options })];
}

function makeTable(rows) {
  const cleanRows = rows.filter((row) => !row.every((cell) => /^:?-{3,}:?$/.test(cell.trim())));
  const columnCount = Math.max(...cleanRows.map((row) => row.length));
  const columnWidth = Math.floor(100 / columnCount);
  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    layout: TableLayoutType.FIXED,
    rows: cleanRows.map(
      (row, rowIndex) =>
        new TableRow({
          tableHeader: rowIndex === 0,
          children: Array.from({ length: columnCount }, (_, columnIndex) => {
            const value = row[columnIndex] || "";
            return new TableCell({
              width: { size: columnWidth, type: WidthType.PERCENTAGE },
              shading:
                rowIndex === 0
                  ? { type: ShadingType.CLEAR, fill: "DDEFEA" }
                  : { type: ShadingType.CLEAR, fill: rowIndex % 2 === 0 ? "F7FAF9" : "FFFFFF" },
              margins: { top: 90, bottom: 90, left: 110, right: 110 },
              children: [
                new Paragraph({
                  spacing: { after: 0, line: 260 },
                  children: inlineRuns(value, { bold: rowIndex === 0, size: 18 }),
                }),
              ],
            });
          }),
        }),
    ),
  });
}

function makeTocTable() {
  const half = Math.ceil(tocEntries.length / 2);
  const rows = [];
  for (let index = 0; index < half; index += 1) {
    const left = tocEntries[index];
    const right = tocEntries[index + half];
    const cells = [left, right].flatMap((entry) => [
      new TableCell({
        width: { size: 43, type: WidthType.PERCENTAGE },
        margins: { top: 115, bottom: 115, left: 140, right: 100 },
        shading: { type: ShadingType.CLEAR, fill: index % 2 === 0 ? "F3F8F7" : "FFFFFF" },
        children: [
          new Paragraph({
            spacing: { after: 0 },
            children: [new TextRun({ text: entry?.[0] || "", size: 22, bold: true, color: "153B35" })],
          }),
        ],
      }),
      new TableCell({
        width: { size: 7, type: WidthType.PERCENTAGE },
        margins: { top: 115, bottom: 115, left: 80, right: 120 },
        shading: { type: ShadingType.CLEAR, fill: index % 2 === 0 ? "F3F8F7" : "FFFFFF" },
        children: [
          new Paragraph({
            alignment: AlignmentType.RIGHT,
            spacing: { after: 0 },
            children: [new TextRun({ text: entry ? String(entry[1]) : "", size: 22, color: "64748B" })],
          }),
        ],
      }),
    ]);
    rows.push(new TableRow({ children: cells }));
  }
  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    layout: TableLayoutType.FIXED,
    columnWidths: [43, 7, 43, 7],
    borders: {
      top: { style: BorderStyle.SINGLE, size: 4, color: "B7C8C4" },
      bottom: { style: BorderStyle.SINGLE, size: 4, color: "B7C8C4" },
      left: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" },
      right: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" },
      insideHorizontal: { style: BorderStyle.SINGLE, size: 2, color: "DCE7E4" },
      insideVertical: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" },
    },
    rows,
  });
}

function parseTableLine(line) {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

function diagramParagraph(image, index) {
  const maxWidth = 670;
  const maxHeight = 760;
  const scale = Math.min(maxWidth / image.width, maxHeight / image.height, 1);
  const width = Math.max(260, Math.round(image.width * scale));
  const height = Math.max(120, Math.round(image.height * scale));
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 80, after: 120 },
    children: [
      new ImageRun({
        type: "png",
        data: fs.readFileSync(image.pngPath),
        transformation: { width, height },
        altText: {
          title: `图 ${index + 1} ${diagramTitles[index] || "架构与流程图"}`,
          description: diagramTitles[index] || "RAG Fusion 产品图",
          name: `rag-fusion-prd-diagram-${index + 1}`,
        },
      }),
    ],
  });
}

function buildBody(markdown, renderedDiagrams) {
  const lines = markdown.split(/\r?\n/);
  const children = [];
  let diagramIndex = 0;
  let inFence = false;
  let fenceLanguage = "";
  let fenceLines = [];
  let skippedTitle = false;

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];

    if (line.startsWith("```")) {
      if (!inFence) {
        inFence = true;
        fenceLanguage = line.slice(3).trim();
        fenceLines = [];
      } else {
        if (fenceLanguage === "mermaid") {
          children.push(diagramParagraph(renderedDiagrams[diagramIndex], diagramIndex));
          children.push(
            new Paragraph({
              alignment: AlignmentType.CENTER,
              spacing: { after: 180 },
              children: [
                new TextRun({
                  text: `图 ${diagramIndex + 1} ${diagramTitles[diagramIndex] || "架构与流程图"}`,
                  bold: true,
                  color: "475569",
                  size: 18,
                }),
              ],
            }),
          );
          diagramIndex += 1;
        } else {
          for (const codeLine of fenceLines) {
            children.push(
              new Paragraph({
                style: "CodeBlock",
                spacing: { after: 0, line: 250 },
                children: [new TextRun({ text: codeLine || " ", font: "Cascadia Mono", size: 17 })],
              }),
            );
          }
          children.push(new Paragraph({ spacing: { after: 120 } }));
        }
        inFence = false;
        fenceLanguage = "";
        fenceLines = [];
      }
      continue;
    }
    if (inFence) {
      fenceLines.push(line);
      continue;
    }

    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    if (heading) {
      if (heading[1].length === 1 && !skippedTitle) {
        skippedTitle = true;
        continue;
      }
      const level = Math.min(3, Math.max(1, heading[1].length - 1));
      let nextIndex = index + 1;
      while (nextIndex < lines.length && !lines[nextIndex].trim()) {
        nextIndex += 1;
      }
      const beginsDiagram = lines[nextIndex]?.trim() === "```mermaid";
      let previousIndex = index - 1;
      while (previousIndex >= 0 && !lines[previousIndex].trim()) {
        previousIndex -= 1;
      }
      const followsSectionHeading = /^##\s+/.test(lines[previousIndex] || "");
      const nextHeadingMatch = /^(#{1,6})\s+/.exec(lines[nextIndex] || "");
      let afterNextHeading = nextIndex + 1;
      while (afterNextHeading < lines.length && !lines[afterNextHeading].trim()) {
        afterNextHeading += 1;
      }
      const parentOfDiagram =
        heading[1].length === 2 &&
        nextHeadingMatch?.[1].length === 3 &&
        lines[afterNextHeading]?.trim() === "```mermaid";
      children.push(
        new Paragraph({
          heading: [HeadingLevel.HEADING_1, HeadingLevel.HEADING_2, HeadingLevel.HEADING_3][level - 1],
          keepNext: true,
          pageBreakBefore: parentOfDiagram || (beginsDiagram && !followsSectionHeading),
          children: [new TextRun({ text: stripInlineMarkdown(heading[2]) })],
        }),
      );
      continue;
    }

    if (line.trim().startsWith("|") && index + 1 < lines.length && lines[index + 1].trim().startsWith("|")) {
      const tableLines = [];
      while (index < lines.length && lines[index].trim().startsWith("|")) {
        tableLines.push(parseTableLine(lines[index]));
        index += 1;
      }
      index -= 1;
      children.push(makeTable(tableLines));
      children.push(new Paragraph({ spacing: { after: 120 } }));
      continue;
    }

    const bullet = /^\s*[-*]\s+(.+)$/.exec(line);
    if (bullet) {
      children.push(
        new Paragraph({
          numbering: { reference: "bullet-list", level: 0 },
          spacing: { after: 40, line: 300 },
          children: inlineRuns(bullet[1], { size: 21 }),
        }),
      );
      continue;
    }

    const numbered = /^\s*(\d+)\.\s+(.+)$/.exec(line);
    if (numbered) {
      children.push(
        new Paragraph({
          indent: { left: 420, hanging: 300 },
          spacing: { after: 40, line: 300 },
          children: [
            new TextRun({ text: `${numbered[1]}. `, bold: true, size: 21 }),
            ...inlineRuns(numbered[2], { size: 21 }),
          ],
        }),
      );
      continue;
    }

    if (line.startsWith("> ")) {
      children.push(
        new Paragraph({
          indent: { left: 280, right: 200 },
          border: { left: { style: BorderStyle.SINGLE, size: 16, color: "087569", space: 10 } },
          shading: { type: ShadingType.CLEAR, fill: "EFF8F6" },
          spacing: { before: 80, after: 120, line: 310 },
          children: inlineRuns(line.slice(2), { color: "334155", size: 21 }),
        }),
      );
      continue;
    }

    if (!line.trim()) {
      continue;
    }

    children.push(
      new Paragraph({
        spacing: { after: 95, line: 320 },
        children: inlineRuns(line, { size: 21 }),
      }),
    );
  }
  return children;
}

async function buildDocx(markdown, renderedDiagrams) {
  const body = buildBody(markdown, renderedDiagrams);
  const doc = new Document({
    creator: "RAG Fusion Project",
    title: "RAG Fusion 本地 RAG 平台产品需求文档",
    subject: "当前版本事实与阶段四规划",
    description: "RAG Fusion 本地 RAG 平台完整 PRD，包含功能架构、逻辑架构、全流程和阶段四规划。",
    keywords: "RAG Fusion, RAG, MinerU, LightRAG, PRD",
    styles: {
      default: {
        document: { run: { font: "Microsoft YaHei", size: 21, color: "17212B" } },
        heading1: {
          run: { font: "Microsoft YaHei", size: 32, bold: true, color: "0B5F56" },
          paragraph: { spacing: { before: 280, after: 140 }, outlineLevel: 0 },
        },
        heading2: {
          run: { font: "Microsoft YaHei", size: 27, bold: true, color: "153B35" },
          paragraph: { spacing: { before: 220, after: 100 }, outlineLevel: 1 },
        },
        heading3: {
          run: { font: "Microsoft YaHei", size: 23, bold: true, color: "334155" },
          paragraph: { spacing: { before: 180, after: 80 }, outlineLevel: 2 },
        },
      },
      paragraphStyles: [
        {
          id: "CodeBlock",
          name: "Code Block",
          basedOn: "Normal",
          run: { font: "Cascadia Mono", size: 17, color: "263442" },
          paragraph: {
            indent: { left: 240, right: 240 },
            shading: { type: ShadingType.CLEAR, fill: "F3F6F8" },
            spacing: { before: 0, after: 0 },
          },
        },
      ],
    },
    numbering: {
      config: [
        {
          reference: "bullet-list",
          levels: [
            {
              level: 0,
              format: LevelFormat.BULLET,
              text: "•",
              alignment: AlignmentType.LEFT,
              style: { paragraph: { indent: { left: 420, hanging: 220 } } },
            },
          ],
        },
        {
          reference: "number-list",
          levels: [
            {
              level: 0,
              format: LevelFormat.DECIMAL,
              text: "%1.",
              alignment: AlignmentType.LEFT,
              style: { paragraph: { indent: { left: 520, hanging: 300 } } },
            },
          ],
        },
      ],
    },
    sections: [
      {
        properties: {
          page: {
            size: { width: 11906, height: 16838, orientation: "portrait" },
            margin: { top: 650, right: 720, bottom: 650, left: 720, header: 320, footer: 320 },
          },
        },
        headers: {
          default: new Header({
            children: [
              new Paragraph({
                alignment: AlignmentType.RIGHT,
                border: { bottom: { style: BorderStyle.SINGLE, size: 4, color: "B7C8C4", space: 4 } },
                children: [
                  new TextRun({ text: "RAG Fusion 本地 RAG 平台  |  产品需求文档 V1.0", color: "64748B", size: 16 }),
                ],
              }),
            ],
          }),
        },
        footers: {
          default: new Footer({
            children: [
              new Paragraph({
                alignment: AlignmentType.CENTER,
                children: [
                  new TextRun({ text: "当前版本事实 + 阶段四规划   ·   ", color: "64748B", size: 16 }),
                  new TextRun({ children: [PageNumber.CURRENT], color: "64748B", size: 16 }),
                ],
              }),
            ],
          }),
        },
        children: [
          new Paragraph({ spacing: { before: 900, after: 220 } }),
          new Paragraph({
            alignment: AlignmentType.CENTER,
            children: [new TextRun({ text: "RAG Fusion", bold: true, size: 58, color: "087569" })],
          }),
          new Paragraph({
            alignment: AlignmentType.CENTER,
            spacing: { before: 120, after: 280 },
            children: [new TextRun({ text: "本地 RAG 平台产品需求文档", bold: true, size: 42, color: "17212B" })],
          }),
          new Paragraph({
            alignment: AlignmentType.CENTER,
            spacing: { after: 80 },
            children: [new TextRun({ text: "V1.0  |  当前版本事实 + 阶段四规划", size: 25, color: "475569" })],
          }),
          new Paragraph({
            alignment: AlignmentType.CENTER,
            spacing: { after: 400 },
            children: [new TextRun({ text: "基线代码：23ded66  |  2026-07-16", size: 21, color: "64748B" })],
          }),
          new Paragraph({
            alignment: AlignmentType.CENTER,
            border: {
              top: { style: BorderStyle.SINGLE, size: 18, color: "087569", space: 12 },
              bottom: { style: BorderStyle.SINGLE, size: 18, color: "087569", space: 12 },
            },
            spacing: { before: 180, after: 180 },
            children: [
              new TextRun({
                text: "阶段一、二、三已收口  |  阶段四待实施",
                bold: true,
                size: 24,
                color: "0B5F56",
              }),
            ],
          }),
          new Paragraph({ children: [new PageBreak()] }),
          new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun("目录")] }),
          makeTocTable(),
          new Paragraph({ children: [new PageBreak()] }),
          ...body,
        ],
      },
    ],
  });

  fs.writeFileSync(outputPath, await Packer.toBuffer(doc));
  process.stdout.write(`written ${outputPath}\n`);
}

async function main() {
  const markdown = fs.readFileSync(markdownPath, "utf8");
  const diagrams = extractMermaid(markdown);
  if (diagrams.length !== diagramTitles.length) {
    throw new Error(`Expected ${diagramTitles.length} Mermaid diagrams, found ${diagrams.length}`);
  }
  const rendered = await renderMermaid(diagrams);
  await buildDocx(markdown, rendered);
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
