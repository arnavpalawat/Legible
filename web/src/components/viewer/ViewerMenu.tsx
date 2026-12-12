import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { cx, Icon } from "../ui";

export interface ViewerMenuItem {
  key: string;
  label: string;
  prefix?: ReactNode;
  detail?: ReactNode;
  selected?: boolean;
  onSelect: () => void;
}

interface ViewerMenuProps {
  label: string;
  items: ViewerMenuItem[];
  children?: ReactNode;
  emptyReason?: string;
  title?: string;
  className?: string;
  buttonClassName?: string;
  placement?: "below" | "left";
  style?: CSSProperties;
  showChevron?: boolean;
}

export const controlFocus =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

export const controlButton = cx(
  "inline-flex min-h-10 items-center justify-center gap-2 rounded-control",
  "border border-line bg-surface px-3 text-control font-[600] text-ink",
  "transition-colors duration-100 hover:bg-hover motion-reduce:transition-none",
  controlFocus,
);

export default function ViewerMenu({
  label,
  items,
  children,
  emptyReason,
  title,
  className,
  buttonClassName,
  placement = "below",
  style,
  showChevron = true,
}: ViewerMenuProps) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const buttons = useRef<Array<HTMLButtonElement | null>>([]);

  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState<CSSProperties>({});
  const typeahead = useRef({ text: "", time: 0 });
  const disabled = items.length === 0;

  const close = useCallback((restoreFocus = false) => {
    setOpen(false);

    if (restoreFocus) {
      trigger.current?.focus({ preventScroll: true });
    }
  }, []);

  function show(last = false) {
    if (disabled) return;

    const selected = items.findIndex((item) => item.selected);

    setActive(last ? items.length - 1 : Math.max(0, selected));
    setOpen(true);
  }

  useLayoutEffect(() => {
    if (!open) return;

    function place() {
      const button = trigger.current;
      const menu = panel.current;
      const wrapper = root.current;

      if (!button || !menu || !wrapper) return;

      const anchor = button.getBoundingClientRect();
      const bounds = wrapper.getBoundingClientRect();
      const margin = 12;
      const gap = 8;
      const width = Math.min(360, window.innerWidth - margin * 2);

      let maxHeight = Math.min(360, window.innerHeight - margin * 2);
      let x = anchor.left;
      let y = anchor.bottom + gap;

      if (placement === "left") {
        x = anchor.left - width - gap;
        y = anchor.top + anchor.height / 2 - menu.scrollHeight / 2;
      } else {
        const below = window.innerHeight - anchor.bottom - gap - margin;
        const above = anchor.top - gap - margin;

        if (below < 160 && above > below) {
          maxHeight = Math.min(maxHeight, above);
          y = anchor.top - gap - Math.min(menu.scrollHeight, maxHeight);
        } else {
          maxHeight = Math.min(maxHeight, Math.max(120, below));
        }
      }

      x = Math.max(margin, Math.min(x, window.innerWidth - width - margin));
      y = Math.max(
        margin,
        Math.min(
          y,
          window.innerHeight - Math.min(menu.scrollHeight, maxHeight) - margin,
        ),
      );

      setPosition({
        width,
        maxHeight,
        left: x - bounds.left,
        top: y - bounds.top,
      });
    }

    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);

    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, placement]);

  useLayoutEffect(() => {
    if (!open) return;

    const item = buttons.current[active];
    const menu = panel.current;

    if (!item || !menu) return;

    item.focus({ preventScroll: true });

    if (item.offsetTop < menu.scrollTop) {
      menu.scrollTop = item.offsetTop;
    } else if (
      item.offsetTop + item.offsetHeight >
      menu.scrollTop + menu.clientHeight
    ) {
      menu.scrollTop = item.offsetTop + item.offsetHeight - menu.clientHeight;
    }
  }, [open, active, position]);

  useEffect(() => {
    if (!open) return;

    function outside(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !root.current?.contains(event.target)
      ) {
        close();
      }
    }

    function escape(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape") return;

      event.preventDefault();
      event.stopPropagation();
      close(true);
    }

    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape, true);

    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape, true);
    };
  }, [close, open]);

  function onMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        setActive((i) => (i + 1) % items.length);
        break;

      case "ArrowUp":
        event.preventDefault();
        setActive((i) => (i - 1 + items.length) % items.length);
        break;

      case "Home":
        event.preventDefault();
        setActive(0);
        break;

      case "End":
        event.preventDefault();
        setActive(items.length - 1);
        break;

      case "Tab":
        // Put the trigger back in the natural tab sequence before the
        // browser performs its default forward/backward focus movement.
        close(true);
        break;

      default: {
        if (
          event.key.length !== 1 ||
          event.key === " " ||
          event.ctrlKey ||
          event.metaKey ||
          event.altKey
        ) {
          return;
        }

        event.preventDefault();

        const now = performance.now();
        const previous = typeahead.current;
        const text =
          (now - previous.time < 600 ? previous.text : "") +
          event.key.toLocaleLowerCase();

        typeahead.current = { text, time: now };

        for (let offset = 1; offset <= items.length; offset += 1) {
          const index = (active + offset) % items.length;

          if (items[index].label.toLocaleLowerCase().startsWith(text)) {
            setActive(index);
            break;
          }
        }
      }
    }
  }

  return (
    <div
      ref={root}
      className={cx("relative min-w-0", open && "z-50", className)}
      style={style}
      onBlur={(event) => {
        if (
          event.relatedTarget instanceof Node &&
          !event.currentTarget.contains(event.relatedTarget)
        ) {
          close();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-disabled={disabled || undefined}
        aria-describedby={disabled && emptyReason ? `${id}-reason` : undefined}
        title={disabled ? emptyReason : title}
        className={cx(
          buttonClassName ?? controlButton,
          disabled && "cursor-not-allowed text-ink-3 opacity-70 hover:bg-surface",
          open && "bg-hover",
        )}
        onClick={() => {
          if (open) close();
          else show();
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            show(event.key === "ArrowUp");
          }
        }}
      >
        {children ?? label}
        {showChevron && (
          <Icon.chevron
            className={cx(
              "shrink-0 text-ink-3 transition-transform duration-100 motion-reduce:transition-none",
              open && "rotate-180",
            )}
          />
        )}
      </button>

      {disabled && emptyReason && (
        <span id={`${id}-reason`} className="sr-only">
          {emptyReason}
        </span>
      )}

      {open && !disabled && (
        <div
          ref={panel}
          id={id}
          role="menu"
          aria-label={label}
          onKeyDown={onMenuKeyDown}
          className={cx(
            "absolute z-50 overflow-y-auto overscroll-contain rounded-control",
            "border border-line bg-surface p-1 text-ink shadow-xl shadow-canvas/35",
          )}
          style={position}
        >
          {items.map((item, index) => (
            <button
              key={item.key}
              ref={(element) => {
                buttons.current[index] = element;
              }}
              type="button"
              role="menuitem"
              tabIndex={index === active ? 0 : -1}
              aria-current={item.selected || undefined}
              className={cx(
                "flex min-h-10 w-full items-start gap-3 rounded-badge px-3 py-2.5",
                "text-left text-control font-[500] outline-none",
                "hover:bg-hover focus-visible:bg-accent-tint",
                "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
                item.selected && "bg-accent-tint text-accent",
              )}
              onClick={() => {
                close(true);
                item.onSelect();
              }}
            >
              {item.prefix !== undefined && (
                <span className="mt-px shrink-0 tabular-nums">
                  {item.prefix}
                </span>
              )}

              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                {item.label}
              </span>

              {item.detail !== undefined && (
                <span className="shrink-0 text-annot text-ink-2 tabular-nums">
                  {item.detail}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
