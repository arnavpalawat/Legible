export default function LegibleMark(props: {
  size?: number;
  className?: string;
}) {
  const { size = 32, className } = props;

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.25"
      strokeLinecap="butt"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className={className}
    >
      {/* The outlines meet at the central edge without doubling its weight. */}
      <path
        className="text-human"
        d="M16 24H5.5A2.5 2.5 0 0 1 3 21.5v-15A2.5 2.5 0 0 1 5.5 4h8A2.5 2.5 0 0 1 16 6.5V16"
      />
      <path
        className="text-shopper"
        d="M16 8h10.5A2.5 2.5 0 0 1 29 10.5v15a2.5 2.5 0 0 1-2.5 2.5h-8a2.5 2.5 0 0 1-2.5-2.5V16"
      />
    </svg>
  );
}
