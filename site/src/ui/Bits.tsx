import type { ReactNode } from "react";
import { REBUILT } from "../lib/failure";

export function State({
  children,
  error = false,
  onRetry,
  retry = "Try again",
}: {
  children: ReactNode;
  error?: boolean;
  onRetry?: () => void;
  retry?: string;
}) {

  const rebuilt = error && typeof children === "string" && children.startsWith(REBUILT);
  return (
    <div className={"state" + (error ? " error" : "")} role={error ? "alert" : "status"}>
      {children}
      {(onRetry || rebuilt) && (
        <button className="btn sm" type="button" onClick={rebuilt ? () => window.location.reload() : onRetry}>
          {rebuilt ? "Reload the page" : retry}
        </button>
      )}
    </div>
  );
}

export function Figure({
  label,
  title,
  tools,
  children,
  foot,
  className = "",
  id,
}: {
  label?: ReactNode;
  title?: ReactNode;
  tools?: ReactNode;
  children: ReactNode;
  foot?: ReactNode;
  className?: string;
  id?: string;
}) {
  return (
    <figure className={"fig " + className} id={id}>
      {(label || title || tools) && (
        <div className="fig-head">
          <div>
            {label && <p className="label">{label}</p>}
            {title && <p className="h-fig">{title}</p>}
          </div>
          {tools && <div className="fig-tools">{tools}</div>}
        </div>
      )}
      <div className="fig-body">{children}</div>
      {foot && <figcaption className="fig-foot">{foot}</figcaption>}
    </figure>
  );
}
