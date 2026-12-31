import { forwardRef, type ButtonHTMLAttributes } from "react";
import { Spinner } from "./Spinner";
import styles from "./Button.module.css";

type Base = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost";
  busy?: boolean;
};

// An icon-only button has no visible text, so its name must come from aria-label (design §7).
type Props = (Base & { size?: "default" }) | (Base & { size: "icon"; "aria-label": string });

export const Button = forwardRef<HTMLButtonElement, Props>(function Button(
  { variant = "secondary", size = "default", busy = false, className, type = "button", children, ...rest },
  ref,
) {
  const classes = [styles.button, styles[variant], size === "icon" && styles.icon, className].filter(Boolean).join(" ");
  return (
    <button ref={ref} type={type} className={classes} aria-busy={busy || undefined} {...rest}>
      {busy && <Spinner />}
      {children}
    </button>
  );
});
