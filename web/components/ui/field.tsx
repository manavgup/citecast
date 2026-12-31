import { forwardRef, type InputHTMLAttributes } from "react";

export const Field = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement> & { label: string }
>(function Field({ label, className, ...props }, ref) {
  return (
    <label>
      {label}
      <input
        ref={ref}
        className={className ? `field ${className}` : "field"}
        {...props}
      />
    </label>
  );
});
