import { useMemo, useState } from "react";
import { PageHeader } from "../components/ui";

type ConfigOptions = {
  docs: string[];
  source: string[];
  inlineMin: "breaking" | "misleading" | "cosmetic";
  maxInlineComments: number;
  ignoredClaims: string;
};

const initial: ConfigOptions = {
  docs: [], source: [], inlineMin: "breaking", maxInlineComments: 5, ignoredClaims: "",
};

function patterns(value: string) {
  return value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
}

function renderConfig(options: ConfigOptions): string {
  const docs = patterns(options.docs.join("\n"));
  const source = patterns(options.source.join("\n"));
  const ignores = options.ignoredClaims.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const lines = ["version: 1", "docs:"];
  if (!docs.length) lines.push("  exclude: []");
  else lines.push("  exclude:", ...docs.map((value) => `    - ${JSON.stringify(value)}`));
  lines.push("source:");
  if (!source.length) lines.push("  exclude: []");
  else lines.push("  exclude:", ...source.map((value) => `    - ${JSON.stringify(value)}`));
  lines.push("findings:");
  if (!ignores.length) lines.push("  ignore: []");
  else lines.push("  ignore:");
  for (const item of ignores) {
    const [claimId, ...reasonParts] = item.split("=");
    lines.push(`    - claim_id: ${JSON.stringify(claimId.trim())}`);
    lines.push(`      reason: ${JSON.stringify(reasonParts.join("=").trim())}`);
  }
  lines.push("severity:", `  inline_min: ${options.inlineMin}`, `  max_inline_comments: ${options.maxInlineComments}`);
  return `${lines.join("\n")}\n`;
}

function validate(options: ConfigOptions): string | null {
  for (const pattern of [...options.docs, ...options.source]) {
    if (!pattern || pattern.length > 512 || pattern.includes("\\") || pattern.includes(":") || pattern.includes("\0") ||
      pattern.startsWith("/") || pattern.split("/").some((part) => part === "." || part === "..")) {
      return "Use repository-relative glob patterns without drive letters, backslashes, or traversal segments.";
    }
  }
  if (!Number.isInteger(options.maxInlineComments) || options.maxInlineComments < 0 || options.maxInlineComments > 50) {
    return "Inline comment limit must be an integer from 0 to 50.";
  }
  const seen = new Set<string>();
  for (const item of options.ignoredClaims.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)) {
    const [claimId, ...reasonParts] = item.split("=");
    const reason = reasonParts.join("=").trim();
    if (!/^[a-fA-F0-9]{16}$/.test(claimId.trim()) || !reason || reason.length > 500) {
      return "Each ignore rule must use a 16-character claim ID, '=', and a reason of at most 500 characters.";
    }
    if (seen.has(claimId.toLowerCase())) return "Each claim ID can appear in only one ignore rule.";
    seen.add(claimId.toLowerCase());
  }
  return null;
}

export function SettingsPage() {
  const [options, setOptions] = useState(initial);
  const [notice, setNotice] = useState("");
  const error = validate(options);
  const preview = useMemo(() => renderConfig(options), [options]);
  const update = <K extends keyof ConfigOptions>(key: K, value: ConfigOptions[K]) => {
    setOptions((current) => ({ ...current, [key]: value }));
    setNotice("");
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([preview], { type: "text/yaml;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = ".docdrift.yml";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
    setNotice("Configuration downloaded. Add it to the repository root and commit it to apply these settings.");
  };
  const copyConfig = async () => {
    try {
      await navigator.clipboard.writeText(preview);
      setNotice("Configuration copied. Add it to the repository root and commit it to apply these settings.");
    } catch {
      setNotice("Clipboard access was unavailable; use Download .docdrift.yml.");
    }
  };

  return (
    <>
      <PageHeader eyebrow="Repository configuration" title="Settings" description="Build a validated .docdrift.yml file for a repository." />
      <section className="surface-panel settings-editor" aria-label="Repository configuration editor">
        <p className="settings-source-note">Repository rules remain version-controlled in the repository. This page creates a file for you; it does not change GitHub or save settings to the server.</p>
        <label>Documentation exclusions <span>One repository-relative glob per line</span>
          <textarea value={options.docs.join("\n")} onChange={(event) => update("docs", patterns(event.target.value))} placeholder="docs/generated/**" />
        </label>
        <label>Source exclusions <span>Excluded files are not indexed for evidence</span>
          <textarea value={options.source.join("\n")} onChange={(event) => update("source", patterns(event.target.value))} placeholder="src/generated/**" />
        </label>
        <div className="settings-grid">
          <label>Minimum inline severity
            <select value={options.inlineMin} onChange={(event) => update("inlineMin", event.target.value as ConfigOptions["inlineMin"])}>
              <option value="breaking">Breaking</option><option value="misleading">Misleading</option><option value="cosmetic">Cosmetic</option>
            </select>
          </label>
          <label>Maximum inline comments (0–50)
            <input type="number" min={0} max={50} step={1} value={options.maxInlineComments} onChange={(event) => update("maxInlineComments", Number(event.target.value))} />
          </label>
        </div>
        <label>Ignored claim IDs <span>One “16-character-claim-id=reason” per line</span>
          <textarea value={options.ignoredClaims} onChange={(event) => update("ignoredClaims", event.target.value)} placeholder="abcdef0123456789=Generated documentation reviewed by the team" />
        </label>
        {error && <p className="settings-error" role="alert">{error}</p>}
        {notice && <p className="settings-success" role="status">{notice}</p>}
        <div className="settings-actions">
          <button className="button button-primary" disabled={Boolean(error)} onClick={() => void copyConfig()}>Copy configuration</button>
          <button className="button button-secondary" disabled={Boolean(error)} onClick={download}>Download .docdrift.yml</button>
        </div>
        <label>Generated .docdrift.yml
          <textarea className="settings-preview" readOnly value={preview} aria-label="Generated .docdrift.yml" />
        </label>
      </section>
    </>
  );
}
