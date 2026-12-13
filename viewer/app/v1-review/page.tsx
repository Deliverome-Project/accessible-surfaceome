import type { Metadata } from "next";
import { Shell } from "../../components/Shell/Shell";
import { L1Review } from "../../components/L1Review/L1Review";
import styles from "./page.module.css";

const V1_REVIEW_TITLE = "Deliverome v1 Surfaceome Library — 3D Viewer";
const V1_REVIEW_DESCRIPTION =
  "Inspect all 3,345 epitope-tagged constructs across 2,439 human genes (including 23 pure-ectodomain giant truncations), isoforms, and orthologs in 3D, review tag sites and refold models, and leave feedback before synthesis.";

export const metadata: Metadata = {
  title: V1_REVIEW_TITLE,
  description: V1_REVIEW_DESCRIPTION,
  alternates: { canonical: "/v1-review/" },
  openGraph: {
    type: "website",
    siteName: "Surfaceome — Deliverome",
    title: V1_REVIEW_TITLE,
    description: V1_REVIEW_DESCRIPTION,
    url: "https://surfaceome.deliverome.org/v1-review/",
    locale: "en_US",
    images: [
      {
        url: "/assets/og-v1-review.png",
        width: 2400,
        height: 1260,
        alt: "Deliverome v1 surfaceome ORF library — interactive 3D structure viewer showing an epitope-tagged GLUT4 construct",
        type: "image/png",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: V1_REVIEW_TITLE,
    description: V1_REVIEW_DESCRIPTION,
    images: ["/assets/og-v1-review.png"],
  },
  robots: { index: true, follow: true },
};

/**
 * /v1-review/ — the surfaceome library v1 review page. Browse the library by rung
 * and membrane-protein class, step through members, and record "looks good / no" or
 * an alternative tag site. The design data comes from /v1/l1-design; reviews go to
 * /v1/l1-review (construct IDs remain l1-p…).
 */
export default function V1ReviewPage() {
  return (
    <Shell>
      <section className={styles.page}>
        <header className={styles.head}>
          <div className={styles.headMain}>
            <h1 className={`h-data ${styles.title}`}>v1 library review</h1>
          </div>
          <a
            href="https://deliverome.org/review/v1-library/"
            target="_blank"
            rel="noopener noreferrer"
            className={styles.briefLink}
          >
            <svg
              className={styles.briefIcon}
              width="15"
              height="15"
              viewBox="0 0 16 16"
              fill="none"
              aria-hidden="true"
            >
              <path
                d="M4 2.25h5.5L13 5.75v8a.75.75 0 0 1-.75.75h-8.5A.75.75 0 0 1 3 13.75V3A.75.75 0 0 1 3.75 2.25H4Z"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinejoin="round"
              />
              <path
                d="M9.25 2.5v3.5H12.75M5.5 8.5h5M5.5 11h3.5"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span>Read full v1 design brief &amp; comment</span>
            <span className={styles.briefArrow} aria-hidden="true">↗</span>
          </a>
        </header>
        <L1Review />
      </section>
    </Shell>
  );
}
