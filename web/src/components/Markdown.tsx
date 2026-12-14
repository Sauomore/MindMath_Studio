import { Fragment, type ReactNode, useMemo } from "react";

import { Math } from "./Math";

/**
 * 极简 Markdown 渲染器。
 *
 * 之所以不引第三方库：这里只需要「段落 + 粗体/斜体 + 行内代码 + 列表 + 数学公式」，
 * 而任何通用 Markdown 库都会带来 HTML 直通（``dangerouslySetInnerHTML``）这条路，
 * 对「预设描述来自资源文件、未来可能来自插件」的场景是多余的风险面。
 *
 * **本组件不产生任何 HTML 字符串**，全部输出 React 节点；唯一例外是行内公式，
 * 它走 KaTeX（KaTeX 自身对输入做转义）。
 */

interface MarkdownProps {
  text: string;
  className?: string;
}

type Block =
  | { kind: "paragraph"; text: string }
  | { kind: "list"; items: string[] }
  | { kind: "math"; tex: string };

const INLINE_PATTERN = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\$[^$]+\$)/g;

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const parts = text.split(INLINE_PATTERN).filter((part) => part !== "");
  return parts.map((part, index) => {
    const key = `${keyPrefix}-${index}`;
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={key}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={key}>{part.slice(1, -1)}</em>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={key}>{part.slice(1, -1)}</code>;
    }
    if (part.startsWith("$") && part.endsWith("$") && part.length > 2) {
      return <Math key={key} tex={part.slice(1, -1)} />;
    }
    return <Fragment key={key}>{part}</Fragment>;
  });
}

function parseBlocks(source: string): Block[] {
  const blocks: Block[] = [];
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  let paragraph: string[] = [];
  let list: string[] = [];
  let mathBuffer: string[] | null = null;

  const flushParagraph = () => {
    if (paragraph.length > 0) {
      blocks.push({ kind: "paragraph", text: paragraph.join(" ").trim() });
      paragraph = [];
    }
  };
  const flushList = () => {
    if (list.length > 0) {
      blocks.push({ kind: "list", items: [...list] });
      list = [];
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();

    if (mathBuffer !== null) {
      if (line.trim() === "$$") {
        blocks.push({ kind: "math", tex: mathBuffer.join("\n") });
        mathBuffer = null;
      } else {
        mathBuffer.push(line);
      }
      continue;
    }

    if (line.trim() === "$$") {
      flushParagraph();
      flushList();
      mathBuffer = [];
      continue;
    }
    if (line.trim() === "") {
      flushParagraph();
      flushList();
      continue;
    }
    if (/^\s*[-*+]\s+/.test(line)) {
      flushParagraph();
      list.push(line.replace(/^\s*[-*+]\s+/, "").trim());
      continue;
    }
    flushList();
    paragraph.push(line.trim());
  }

  // 未闭合的 $$：按普通文本处理，避免整段内容"消失"
  if (mathBuffer !== null && mathBuffer.length > 0) {
    paragraph.push(...mathBuffer);
  }
  flushParagraph();
  flushList();
  return blocks;
}

export function Markdown({ text, className }: MarkdownProps) {
  const blocks = useMemo(() => parseBlocks(text), [text]);

  return (
    <div className={`markdown${className ? ` ${className}` : ""}`}>
      {blocks.map((block, index) => {
        if (block.kind === "math") {
          return <Math key={`m-${index}`} tex={block.tex} block />;
        }
        if (block.kind === "list") {
          return (
            <ul key={`l-${index}`}>
              {block.items.map((item, itemIndex) => (
                <li key={`l-${index}-${itemIndex}`}>{renderInline(item, `l-${index}-${itemIndex}`)}</li>
              ))}
            </ul>
          );
        }
        return <p key={`p-${index}`}>{renderInline(block.text, `p-${index}`)}</p>;
      })}
    </div>
  );
}
