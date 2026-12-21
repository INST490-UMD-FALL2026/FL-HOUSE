import { useState } from "react";
import { useWorkspace } from "../workspace";
import { notInOurFiles } from "../lib/selection";

const opened = typeof window === "undefined" ? "" : window.location.search;

export function LinkNotice() {
  const { rows } = useWorkspace();
  const [said] = useState(() => notInOurFiles(new URLSearchParams(opened), rows));
  const [shown, setShown] = useState(true);
  if (!shown || !said.length) return null;
  return (
    <div className="state link-notice" role="status">
      {said.map((line) => (
        <p key={line}>{line}</p>
      ))}
      <button type="button" className="btn sm" onClick={() => setShown(false)}>
        Close
      </button>
    </div>
  );
}
