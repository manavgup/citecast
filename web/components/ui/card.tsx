import type { HTMLAttributes, ReactNode } from "react";

export function Card({
  className,
  children,
  ...props
}: HTMLAttributes<HTMLElement> & { children: ReactNode }) {
  return (
    <section className={className ? `card ${className}` : "card"} {...props}>
      {children}
    </section>
  );
}
