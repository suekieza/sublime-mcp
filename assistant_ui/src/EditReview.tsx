import { Check, Code, Upload, X } from "lucide-react";
import type { Proposal } from "./bridge";

export function EditReview({ review, run }: { review: Proposal; run: (action: string) => void }) {
  const pending = review.index < review.total;
  const waiting = review.otherTargets?.some((target) => target.pending);
  return (
    <section className="patch live-patch" aria-label={pending ? "Proposed edit" : "Combined diff"}>
      <div className="patch-title">
        <Code /> {pending ? "Proposed Edit" : waiting ? "Review in progress" : "Combined diff"}
        {pending && (
          <span>
            {review.index + 1} of {review.total}
          </span>
        )}
        {review.approved > 0 && <span>{review.approved} approved</span>}
      </div>
      {pending && review.summary && <div className="summary">{review.summary}</div>}
      {waiting && (
        <div className="summary">Choose a pending review above to finish it before applying.</div>
      )}
      {review.canFollowUp && !pending && !waiting && (
        <div className="summary">
          {review.diff
            ? "Ask for another edit, attach a new selection, or apply everything together."
            : "The approved edits cancel each other out. Ask for another edit or discard all."}
        </div>
      )}
      <div className="diff" key={review.index} tabIndex={0}>
        {review.diff.split("\n").map((line, i) => (
          <div
            key={i}
            className={
              line.startsWith("@@") ||
              line.startsWith("--- Original / ") ||
              line.startsWith("+++ Proposed / ")
                ? "hunk"
                : line.startsWith("+")
                  ? "added"
                  : line.startsWith("-")
                    ? "removed"
                    : ""
            }
          >
            {line}
          </div>
        ))}
      </div>
      <div className="decisions">
        {pending && (
          <>
            <button className="approve" onClick={() => run("Approve")}>
              <Check />
              Approve
            </button>
            <button onClick={() => run("Skip")}>
              <X />
              Skip
            </button>
          </>
        )}
        <button disabled={review.applying} onClick={() => run("Discard")}>
          Discard all
        </button>
        {!pending && !waiting && (
          <button
            className="apply"
            disabled={review.applying || !review.approved || !review.diff}
            onClick={() => run("Apply")}
          >
            <Upload />
            {review.applying
              ? "Applying…"
              : (review.approved > 1 ? "Apply all approved" : "Apply approved") +
                " (" +
                review.approved +
                ")"}
          </button>
        )}
      </div>
    </section>
  );
}
