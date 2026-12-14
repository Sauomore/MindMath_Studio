import { useMemo, useState } from "react";

export interface Series {
  label: string;
  /** [x, y] 点列；y 为 NaN 表示该点无定义，绘制时断开。 */
  points: Array<[number, number]>;
  color?: string;
  dashed?: boolean;
}

interface ChartProps {
  series: Series[];
  xLabel: string;
  yLabel: string;
  height?: number;
  /** 高亮的竖直参考线（例如事件时刻）。 */
  markers?: { x: number; label?: string }[];
  showZero?: boolean;
}

const PALETTE = ["#0f766e", "#b45309", "#4338ca", "#be123c", "#0369a1", "#7c3aed"];

const PAD = { top: 16, right: 16, bottom: 34, left: 52 };

/** 挑一个「好看」的刻度步长：1/2/5 × 10^k。 */
function niceStep(span: number, targetTicks: number): number {
  if (!Number.isFinite(span) || span <= 0) {
    return 1;
  }
  const rough = span / targetTicks;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const normalized = rough / magnitude;
  const step = normalized >= 5 ? 5 : normalized >= 2 ? 2 : 1;
  return step * magnitude;
}

function ticksFor(min: number, max: number, targetTicks: number): number[] {
  const step = niceStep(max - min, targetTicks);
  const start = Math.ceil(min / step) * step;
  const ticks: number[] = [];
  for (let value = start; value <= max + step * 1e-9; value += step) {
    // 消掉浮点累加误差（如 0.30000000000000004）
    ticks.push(Math.abs(value) < step * 1e-9 ? 0 : Number(value.toPrecision(12)));
  }
  return ticks;
}

function formatTick(value: number): string {
  if (value === 0) {
    return "0";
  }
  const magnitude = Math.abs(value);
  if (magnitude >= 1e4 || magnitude < 1e-3) {
    return value.toExponential(1);
  }
  return String(Number(value.toPrecision(4)));
}

/**
 * 极简 SVG 曲线图。
 *
 * 不引第三方图表库是刻意的：应用必须离线可用（scripts/check_offline.py 会检查），
 * 而这里需要的只是坐标轴、网格、折线和图例。
 */
export function Chart({ series, xLabel, yLabel, height = 320, markers = [], showZero = true }: ChartProps) {
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null);

  const view = useMemo(() => {
    const all = series.flatMap((item) => item.points).filter(([, y]) => Number.isFinite(y));
    if (all.length === 0) {
      return null;
    }
    let xMin = Infinity;
    let xMax = -Infinity;
    let yMin = Infinity;
    let yMax = -Infinity;
    for (const [x, y] of all) {
      xMin = Math.min(xMin, x);
      xMax = Math.max(xMax, x);
      yMin = Math.min(yMin, y);
      yMax = Math.max(yMax, y);
    }
    if (xMax - xMin < 1e-12) {
      xMax = xMin + 1;
    }
    if (yMax - yMin < 1e-12) {
      const pad = Math.max(Math.abs(yMax) * 0.1, 0.5);
      yMin -= pad;
      yMax += pad;
    }
    const yPad = (yMax - yMin) * 0.06;
    return { xMin, xMax, yMin: yMin - yPad, yMax: yMax + yPad };
  }, [series]);

  if (!view) {
    return (
      <div className="chart chart--empty">
        <span>暂无可绘制的数据</span>
      </div>
    );
  }

  const width = 720;
  const plotWidth = width - PAD.left - PAD.right;
  const plotHeight = height - PAD.top - PAD.bottom;

  const sx = (value: number) => PAD.left + ((value - view.xMin) / (view.xMax - view.xMin)) * plotWidth;
  const sy = (value: number) =>
    PAD.top + plotHeight - ((value - view.yMin) / (view.yMax - view.yMin)) * plotHeight;

  const xTicks = ticksFor(view.xMin, view.xMax, 8);
  const yTicks = ticksFor(view.yMin, view.yMax, 6);

  return (
    <div className="chart">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${yLabel} 随 ${xLabel} 变化`}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          const scale = width / rect.width;
          setHover({ x: (event.clientX - rect.left) * scale, y: (event.clientY - rect.top) * scale });
        }}
      >
        <rect x={PAD.left} y={PAD.top} width={plotWidth} height={plotHeight} className="chart__plot" />

        {yTicks.map((tick) => (
          <g key={`y-${tick}`}>
            <line x1={PAD.left} x2={PAD.left + plotWidth} y1={sy(tick)} y2={sy(tick)} className="chart__grid" />
            <text x={PAD.left - 8} y={sy(tick) + 3.5} className="chart__tick" textAnchor="end">
              {formatTick(tick)}
            </text>
          </g>
        ))}
        {xTicks.map((tick) => (
          <g key={`x-${tick}`}>
            <line x1={sx(tick)} x2={sx(tick)} y1={PAD.top} y2={PAD.top + plotHeight} className="chart__grid" />
            <text x={sx(tick)} y={PAD.top + plotHeight + 16} className="chart__tick" textAnchor="middle">
              {formatTick(tick)}
            </text>
          </g>
        ))}

        {showZero && view.yMin < 0 && view.yMax > 0 && (
          <line
            x1={PAD.left}
            x2={PAD.left + plotWidth}
            y1={sy(0)}
            y2={sy(0)}
            className="chart__axis"
          />
        )}

        {markers
          .filter((marker) => marker.x >= view.xMin && marker.x <= view.xMax)
          .map((marker, index) => (
            <line
              key={`marker-${index}`}
              x1={sx(marker.x)}
              x2={sx(marker.x)}
              y1={PAD.top}
              y2={PAD.top + plotHeight}
              className="chart__marker"
            >
              <title>{marker.label ?? `x = ${marker.x}`}</title>
            </line>
          ))}

        {series.map((item, index) => {
          const color = item.color ?? PALETTE[index % PALETTE.length];
          // 断点：NaN 处不连线，避免��造出一段不存在的曲线
          const segments: string[] = [];
          let current: string[] = [];
          for (const [x, y] of item.points) {
            if (Number.isFinite(y)) {
              current.push(`${sx(x).toFixed(2)},${sy(y).toFixed(2)}`);
            } else if (current.length > 0) {
              segments.push(`M${current.join("L")}`);
              current = [];
            }
          }
          if (current.length > 0) {
            segments.push(`M${current.join("L")}`);
          }
          return (
            <path
              key={item.label}
              d={segments.join(" ")}
              fill="none"
              stroke={color}
              strokeWidth={1.8}
              strokeLinejoin="round"
              strokeDasharray={item.dashed ? "5 4" : undefined}
            />
          );
        })}

        <line
          x1={PAD.left}
          x2={PAD.left + plotWidth}
          y1={PAD.top + plotHeight}
          y2={PAD.top + plotHeight}
          className="chart__axis"
        />
        <line x1={PAD.left} x2={PAD.left} y1={PAD.top} y2={PAD.top + plotHeight} className="chart__axis" />
        <text x={PAD.left + plotWidth / 2} y={height - 6} className="chart__label" textAnchor="middle">
          {xLabel}
        </text>
        <text
          x={12}
          y={PAD.top + plotHeight / 2}
          className="chart__label"
          textAnchor="middle"
          transform={`rotate(-90 12 ${PAD.top + plotHeight / 2})`}
        >
          {yLabel}
        </text>

        {hover && (
          <line x1={hover.x} x2={hover.x} y1={PAD.top} y2={PAD.top + plotHeight} className="chart__cursor" />
        )}
      </svg>

      {series.length > 1 && (
        <ul className="chart__legend">
          {series.map((item, index) => (
            <li key={item.label}>
              <span
                className="chart__swatch"
                style={{ background: item.color ?? PALETTE[index % PALETTE.length] }}
              />
              {item.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
