import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { SearchCatalog } from "./SearchCatalog";
import {
  flatToc,
  neutralizeOrphanFences,
  slugify,
  splitIntoSections,
  type LoadedGroup,
  type LoadedPrompt,
} from "./promptLoader";
import styles from "./page.module.css";

function extractText(children: React.ReactNode): string {
  if (typeof children === "string") return children;
  if (typeof children === "number") return String(children);
  if (Array.isArray(children)) return children.map(extractText).join("");
  if (children && typeof children === "object" && "props" in children) {
    return extractText(
      (children as { props: { children?: React.ReactNode } }).props.children
    );
  }
  return "";
}

/** react-markdown component map — adds slug ids to headings so TOC anchors
 *  work. Each prompt block prefixes its own id namespace so anchors from
 *  multiple prompts on the same page don't collide. */
function makeMarkdownComponents(idPrefix: string) {
  return {
    h1: ({
      children,
      ...props
    }: { children?: React.ReactNode } & React.HTMLAttributes<HTMLHeadingElement>) => {
      const id = `${idPrefix}--${slugify(extractText(children))}`;
      return (
        <h1 id={id} className={styles.mdH1} {...props}>
          {children}
        </h1>
      );
    },
    h2: ({
      children,
      ...props
    }: { children?: React.ReactNode } & React.HTMLAttributes<HTMLHeadingElement>) => {
      const id = `${idPrefix}--${slugify(extractText(children))}`;
      return (
        <h2 id={id} className={styles.mdH2} {...props}>
          {children}
        </h2>
      );
    },
    h3: ({
      children,
      ...props
    }: { children?: React.ReactNode } & React.HTMLAttributes<HTMLHeadingElement>) => {
      const id = `${idPrefix}--${slugify(extractText(children))}`;
      return (
        <h3 id={id} className={styles.mdH3} {...props}>
          {children}
        </h3>
      );
    },
  };
}

function PromptCard({
  prompt: p,
  groupLabel,
  collapsible,
}: {
  prompt: LoadedPrompt;
  groupLabel: string;
  collapsible: boolean;
}) {
  const cardInner = (
    <>
      <div className={styles.promptLayout}>
        <div className={styles.promptBody}>
          {(() => {
            const { preamble, sections } = splitIntoSections(p.body, p.toc);
            // No top-level headings → render the body flat (rare;
            // e.g. a prompt that's all prose).
            if (sections.length === 0) {
              return (
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={makeMarkdownComponents(p.id)}
                >
                  {neutralizeOrphanFences(p.body)}
                </ReactMarkdown>
              );
            }
            return (
              <>
                {preamble.trim() ? (
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={makeMarkdownComponents(p.id)}
                  >
                    {neutralizeOrphanFences(preamble)}
                  </ReactMarkdown>
                ) : null}
                {sections.map((s) => (
                  // Collapsed by default so the prompt opens as a
                  // compact list of section headings; the flat TOC
                  // link + SectionAutoOpen expand the one you jump to.
                  // The anchor id lives on the <summary> so TOC links
                  // resolve and SectionAutoOpen can open the parent.
                  <details key={s.slug} className={styles.promptSection}>
                    <summary
                      id={`${p.id}--${s.slug}`}
                      className={styles.promptSectionSummary}
                    >
                      {s.title}
                    </summary>
                    <div className={styles.promptSectionBody}>
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={makeMarkdownComponents(p.id)}
                      >
                        {/* Drop the heading line itself — the
                            <summary> already shows the title. */}
                        {neutralizeOrphanFences(
                          s.markdown.replace(/^[^\n]*\n?/, ""),
                        )}
                      </ReactMarkdown>
                    </div>
                  </details>
                ))}
              </>
            );
          })()}
        </div>

        {(() => {
          const top = flatToc(p.toc);
          if (top.length < 2) return null;
          return (
            <aside className={styles.toc} aria-label="Table of contents">
              <p className={styles.tocLabel}>On this page</p>
              <ol className={styles.tocList}>
                {top.map((item) => (
                  <li
                    key={item.slug}
                    className={styles.tocItem}
                    data-level={item.level}
                  >
                    <a
                      href={`#${p.id}--${item.slug}`}
                      className={styles.tocLink}
                    >
                      {item.text}
                    </a>
                  </li>
                ))}
              </ol>
            </aside>
          );
        })()}
      </div>
    </>
  );

  const cardMeta = (
    <p className={styles.promptMeta}>
      <code className={styles.inlineCode}>{p.source_path}</code>
      <span className={styles.metaSep}> · </span>
      {p.size_bytes.toLocaleString()} bytes
      <span className={styles.metaSep}> · </span>
      {p.body.split("\n").length.toLocaleString()} lines
    </p>
  );

  if (collapsible) {
    return (
      <details key={p.id} id={p.id} className={styles.promptBlock}>
        <summary className={styles.promptCardSummary}>
          <span className={styles.promptCardTitle}>{p.label}</span>
        </summary>
        <div className={styles.promptCardBody}>
          {p.blurb ? <p className={styles.promptBlurb}>{p.blurb}</p> : null}
          {cardMeta}
          {cardInner}
        </div>
      </details>
    );
  }

  return (
    <article key={p.id} id={p.id} className={styles.promptBlock}>
      <header className={styles.promptHeader}>
        {/* Don't repeat the group title as the card title for a
            single-prompt group whose prompt shares the group
            name (e.g. "Surface accessibility triage"). */}
        {p.label === groupLabel ? null : (
          <h3 className={`${styles.promptH2}`}>{p.label}</h3>
        )}
        {p.blurb ? <p className={styles.promptBlurb}>{p.blurb}</p> : null}
        {cardMeta}
      </header>
      {cardInner}
    </article>
  );
}

export function PromptGroupSection({ group }: { group: LoadedGroup }) {
  // For a multi-prompt group (triage's 6 system + variant +
  // task-template prompts, plan_trim_select's abstract-triage +
  // A1/A2 prompts, the 9 block builders, the synthesizer's
  // system + task-template), collapse each prompt CARD so the
  // group reads as a scannable stack of sub-prompt titles you
  // pop open — matches the section-level collapse below.
  // Single-prompt groups render open. `data-collapsible`
  // switches the wrapper.
  const collapsible = group.prompts.length > 1;

  return (
    <div id={`group-${group.id}`} className={styles.groupAnchor}>
      <header className={styles.groupHeader}>
        <h2 className={`h-section ${styles.groupH2}`}>{group.label}</h2>
        <p className={styles.groupDescription}>{group.description}</p>
      </header>

      {/* The plan_trim_select agents issue the searches; document the
          search surface (deterministic sweeps + LLM-planned modes)
          here so the reader can interpret what the prompts below work
          from. Only under this group — the builder/synthesizer groups
          don't issue searches. */}
      {group.id === "deep-dive-phase-1" ? <SearchCatalog /> : null}

      {group.prompts.map((p) => (
        <PromptCard
          key={p.id}
          prompt={p}
          groupLabel={group.label}
          collapsible={collapsible}
        />
      ))}
    </div>
  );
}
