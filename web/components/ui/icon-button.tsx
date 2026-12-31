import type { ButtonHTMLAttributes, ReactNode } from "react";

/** A round control whose name is only for a screen reader, such as Play. */
export function IconButton({
  label,
  className,
  type = "button",
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string;
  children: ReactNode;
}) {
  return (
    <button
      type={type}
      className={className ? `icon-button ${className}` : "icon-button"}
      aria-label={label}
      {...props}
    >
      {children}
    </button>
  );
}
