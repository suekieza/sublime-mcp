import { useEffect, useRef, useState } from "react";
import { Check, Code, FileCode2, Upload, X, ChevronDown, ChevronRight } from "lucide-react";
import { before, after, prefix, type Decision } from "./sample";

function Python({ line }: { line: string }) {
  const tokens = line.split(
    /(#.*|"""[^"]*"""|'[^']*'|"[^"]*"|\b(?:def|import|from|class|return|try|except|as|with|raise|None|self|str|Path|OSError)\b|\w+(?=\())/g,
  );
  return (
    <>
      {tokens.map((token, i) => {
        if (i % 2 === 0) return token;
        const color = token.startsWith("#")
          ? "comment"
          : /^["']/.test(token)
            ? "string"
            : /^(str|Path|OSError|self)$/.test(token)
              ? "type"
              : /^(def|import|from|class|return|try|except|as|with|raise|None)$/.test(token)
                ? "keyword"
                : "function";
        return (
          <span className={color} key={i}>
            {token}
          </span>
        );
      })}
    </>
  );
}

export function Sample({ changed, attached }: { changed: boolean; attached: boolean }) {
  const selection = useRef<HTMLDivElement>(null);
  useEffect(() => {
    selection.current?.scrollIntoView({ block: "nearest" });
  }, [changed, attached]);
  return (
    <aside aria-label="Sample file">
      <div className="filebar">
        <strong>
          <FileCode2 />
          client.py
        </strong>{" "}
        Read-only sample
      </div>
      <div className="source">
        {[...prefix, ...(changed ? after : before)].map((line, i, lines) => (
          <div
            key={i}
            ref={i === lines.length - 1 ? selection : undefined}
            className={i < prefix.length ? "" : changed ? "changed" : attached ? "selected" : ""}
          >
            <span className="number">{i + 1}</span>
            <code>
              <Python line={line} />
            </code>
          </div>
        ))}
      </div>
      <div className="status">
        <span>
          {changed ? "Applied to sample" : attached ? "3 lines selected" : "Selection detached"}
        </span>
        Python
      </div>
    </aside>
  );
}

type ReviewProps = {
  editing: boolean;
  decision: Decision;
  onDecision: (choice: Decision) => void;
};

export function Review({ decision, onDecision, editing }: ReviewProps) {
  const [expanded, setExpanded] = useState(!["applied", "skipped"].includes(decision));
  const approved = decision === "approved";
  const active = approved || decision === "pending";
  return (
    <section className="patch" aria-label="Proposed edit">
      <button
        className="patch-title"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        <Code /> Proposed Edit
        <span>
          {decision === "pending"
            ? "1 change"
            : decision === "applied"
              ? "Applied to sample"
              : decision}
        </span>
        {expanded ? <ChevronDown /> : <ChevronRight />}
      </button>
      {expanded && (
        <div className="diff" tabIndex={0}>
          <div className="hunk">@@ -29,3 +29,5 @@ client.py</div>
          {[before, after].map((lines, side) => (
            <div key={side} className={side ? "added" : "removed"}>
              {lines.map((line, i) => (
                <div className="line" key={i}>
                  <span>{side ? "+" : "−"}</span>
                  <code>
                    <Python line={line} />
                  </code>
                </div>
              ))}
            </div>
          ))}
        </div>
      )}
      {active && !editing && (
        <div className="hint">Switch to Edit mode to approve and apply this change.</div>
      )}
      {active && (
        <div className="decisions">
          <button
            className="approve"
            disabled={!editing}
            aria-pressed={approved}
            onClick={() => onDecision(approved ? "pending" : "approved")}
          >
            <Check />
            {approved ? "Approved" : "Approve"}
          </button>
          <button
            onClick={() => {
              onDecision("skipped");
              setExpanded(false);
            }}
          >
            <X />
            Skip
          </button>
          <button
            className="apply"
            disabled={!approved || !editing}
            onClick={() => {
              onDecision("applied");
              setExpanded(false);
            }}
          >
            <Upload />
            <span>
              Apply<span className="long"> Approved</span>
              {approved && " (1)"}
            </span>
          </button>
        </div>
      )}
    </section>
  );
}
