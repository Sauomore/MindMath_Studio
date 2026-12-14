import katex from "katex";
import { useMemo } from "react";

interface MathProps {
  /** LaTeX 源码（不含 $ 定界符）。 */
  tex: string;
  block?: boolean;
  className?: string;
}

/**
 * KaTeX 公式渲染。
 *
 * 两点刻意为之：
 * 1. KaTeX 通过 npm 打包进产物，**不走 CDN**——应用必须离线可用，
 *    `scripts/check_offline.py` 会检查这一点；
 * 2. 渲染失败时退化为纯文本，并把原始 LaTeX 显示出来，而不是抛异常把整页打崩。
 *    用户至少还能看到自己写了什么。
 */
export function Math({ tex, block = false, className }: MathProps) {
  const rendered = useMemo(() => {
    try {
      return {
        html: katex.renderToString(tex, {
          displayMode: block,
          throwOnError: false,
          errorColor: "#b91c1c",
          strict: "ignore",
          trust: false,
        }),
        failed: false,
      };
    } catch {
      return { html: "", failed: true };
    }
  }, [block, tex]);

  if (rendered.failed) {
    return (
      <code className={className} title="公式渲染失败，显示原始 LaTeX">
        {tex}
      </code>
    );
  }

  // KaTeX 会对输入做转义，这里的 HTML 只可能是它自己生成的标记
  return (
    <span
      className={`math${block ? " math--block" : ""}${className ? ` ${className}` : ""}`}
      dangerouslySetInnerHTML={{ __html: rendered.html }}
    />
  );
}
