import type { InputHTMLAttributes } from "react";

export function Field({
  label,
  className,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label>
      {label}
      <input
        className={className ? `field ${className}` : "field"}
        {...props}
      />
    </label>
  );
}
