import type { FeedbackCategory, FeedbackEvent, Finding } from "../api/client";
import { Button, FeedbackMessage, StatusBadge } from "./ui";
import { formatDate } from "../utils/date";

export function FindingCard({
  finding,
  feedbackHistory,
  pending,
  feedbackError,
  feedbackSuccess,
  onFeedback,
}: {
  finding: Finding;
  feedbackHistory: FeedbackEvent[];
  pending: boolean;
  feedbackError?: string;
  feedbackSuccess?: string;
  onFeedback: (target: "suggestions" | "findings", id: number, category: FeedbackCategory) => void;
}) {
  return (
    <article className={`finding-panel${finding.ignored ? " finding-muted" : ""}`} id={`finding-${finding.id}`}>
      <header className="finding-heading">
        <div className="finding-tags">
          <StatusBadge value={finding.ignored ? "ignored" : finding.verdict} />
          <span className="claim-type">{finding.claim_type.replaceAll("_", " ")}</span>
        </div>
        <a className="file-reference" href={`#finding-${finding.id}`}>
          <span>{finding.document_path}</span><span>:{finding.document_line}</span>
        </a>
      </header>
      <div className="finding-content">
        {feedbackHistory.length > 0 && (
          <section className="feedback-history" aria-label="Recorded maintainer feedback">
            <p className="section-label">Recorded maintainer feedback</p>
            <ul>
              {feedbackHistory.map((event) => (
                <li key={event.id}>
                  {event.category.replaceAll("_", " ")} · {formatDate(event.created_at)}
                  {event.reason && <span> — {event.reason}</span>}
                </li>
              ))}
            </ul>
          </section>
        )}
        <section aria-label="Documentation claim">
          <p className="section-label">Documentation claim</p>
          <blockquote>{finding.claim_text}</blockquote>
          <p className="finding-explanation">{finding.explanation}</p>
          {finding.ignored && finding.ignore_reason && <p className="ignore-reason">Ignored: {finding.ignore_reason}</p>}
        </section>

        {finding.evidence.length > 0 ? (
          <section className="evidence-panel" aria-labelledby={`evidence-title-${finding.id}`}>
            <div className="evidence-heading">
              <div><p className="section-label">Source evidence</p><h3 id={`evidence-title-${finding.id}`}>Code references</h3></div>
              <span>{finding.evidence.length} {finding.evidence.length === 1 ? "location" : "locations"}</span>
            </div>
            <ul className="evidence-list">
              {finding.evidence.map((item, index) => (
                <li className="evidence-item" key={`${item.path}:${item.line}:${index}`}>
                  <span className="file-reference"><span>{item.path}</span><span>:{item.line}</span></span>
                  <pre><code>{item.snippet}</code></pre>
                </li>
              ))}
            </ul>
          </section>
        ) : <p className="no-evidence">No source evidence was stored for this finding.</p>}

        {finding.suggestions.filter((suggestion) => suggestion.publication_status === "published").map((suggestion) => {
          const decisions = feedbackHistory.filter((event) => event.suggestion_id === suggestion.id &&
            (event.category === "fix_accepted" || event.category === "fix_rejected"));
          const currentDecision = decisions.at(-1)?.category;
          return (
            <section className="suggestion-panel" key={suggestion.id} aria-label="Published verified suggestion">
              <div className="suggestion-copy">
                <div className="suggestion-title"><StatusBadge value="published" /><strong>Verified suggestion published</strong></div>
                <p><span>{suggestion.document_path}</span>:{suggestion.document_line} · head {suggestion.head_sha.slice(0, 8)}</p>
                {suggestion.original_text !== null && suggestion.replacement_text !== null ? (
                  <section className="correction-preview" aria-label="Verified correction preview">
                    <p className="section-label">Verified correction preview</p>
                    <div><span>Before</span><pre><code>{suggestion.original_text}</code></pre></div>
                    <div><span>After</span><pre><code>{suggestion.replacement_text}</code></pre></div>
                  </section>
                ) : <small>Preview unavailable for this historical suggestion.</small>}
                {currentDecision && <p className="current-feedback" role="status">Current decision: {currentDecision.replaceAll("_", " ")}</p>}
                <small>Feedback records your decision; it does not apply the correction. Use the suggestion on GitHub to apply it.</small>
              </div>
              <div className="feedback-actions" aria-label="Suggestion feedback">
                <Button variant="primary" disabled={pending || currentDecision === "fix_accepted"} onClick={() => onFeedback("suggestions", suggestion.id, "fix_accepted")}>
                  {currentDecision === "fix_accepted" ? "Accepted" : "Accept"}
                </Button>
                <Button disabled={pending || currentDecision === "fix_rejected"} onClick={() => onFeedback("suggestions", suggestion.id, "fix_rejected")}>
                  {currentDecision === "fix_rejected" ? "Rejected" : "Reject"}
                </Button>
              </div>
              <FeedbackMessage success={feedbackSuccess} error={feedbackError} />
            </section>
          );
        })}

        {!finding.ignored && (
          <div className="finding-actions">
            <Button variant="quiet" className="false-positive-action" disabled={pending || feedbackHistory.some((event) => event.category === "false_positive")} onClick={() => onFeedback("findings", finding.id, "false_positive")}>
              {feedbackHistory.some((event) => event.category === "false_positive") ? "False positive reported" : "Report false positive"}
            </Button>
            {finding.suggestions.every((suggestion) => suggestion.publication_status !== "published") &&
              <FeedbackMessage success={feedbackSuccess} error={feedbackError} />}
          </div>
        )}
      </div>
    </article>
  );
}
