/** 极简图标集：内联 SVG，不引入图标库（离线与体积考量，§9.6）。 */

const PATHS = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  table: "M3 4h18v16H3zM3 9h18M3 14h18M9 4v16M15 4v16",
  function: "M4 20c4 0 4-16 8-16M4 12h10",
  play: "M8 5l11 7-11 7z",
  chart: "M4 20V9M10 20V4M16 20v-7M22 20H2",
  robot: "M5 9h14v10H5zM9 5h6M12 5v4M9 13v2M15 13v2",
  file: "M6 3h8l4 4v14H6zM14 3v4h4",
  gear: "M12 8a4 4 0 100 8 4 4 0 000-8zM12 2v3M12 19v3M2 12h3M19 12h3",
} as const;

export type IconName = keyof typeof PATHS;

interface IconProps {
  name: IconName;
  size?: number;
}

export function Icon({ name, size = 16 }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
