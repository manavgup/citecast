import Link from "next/link";
import type {
  AnchorHTMLAttributes,
  ButtonHTMLAttributes,
  ReactNode,
} from "react";

export type ButtonVariant = "primary" | "secondary" | "plain";

const CLASS: Record<ButtonVariant, string> = {
  primary: "primary",
  secondary: "button",
  plain: "plain",
};

function classes(variant: ButtonVariant, extra?: string) {
  return extra ? `${CLASS[variant]} ${extra}` : CLASS[variant];
}

export function Button({
  variant = "secondary",
  className,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  return (
    <button type={type} className={classes(variant, className)} {...props} />
  );
}

export function ButtonLink({
  variant = "secondary",
  className,
  href,
  children,
  ...props
}: AnchorHTMLAttributes<HTMLAnchorElement> & {
  variant?: ButtonVariant;
  href: string;
  children: ReactNode;
}) {
  const style = classes(variant, className);
  if (href.startsWith("http://") || href.startsWith("https://"))
    return (
      <a className={style} href={href} {...props}>
        {children}
      </a>
    );
  return (
    <Link className={style} href={href} {...props}>
      {children}
    </Link>
  );
}
