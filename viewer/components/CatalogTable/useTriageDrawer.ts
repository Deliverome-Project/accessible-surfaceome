"use client";

import { useEffect, useRef, useState } from "react";
import { TRIAGE_API_BASE, type TriageDetailState, type TriageRun } from "./types";
import styles from "./CatalogTable.module.css";

export function useTriageDrawer() {
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);
  const [triageDetails, setTriageDetails] = useState<Record<string, TriageDetailState>>({});
  const drawerRef = useRef<HTMLElement | null>(null);

  function handleSelectSymbol(symbol: string) {
    setSelectedSymbol((prev) => (prev === symbol ? null : symbol));
    if (triageDetails[symbol]) return;
    setTriageDetails((prev) => ({ ...prev, [symbol]: { status: "loading" } }));
    fetch(`${TRIAGE_API_BASE}/v1/triage/${symbol}`, { cache: "default" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`status ${res.status}`);
        const data = (await res.json()) as { runs: TriageRun[] };
        setTriageDetails((prev) => ({
          ...prev,
          [symbol]: { status: "ready", runs: data.runs ?? [] },
        }));
      })
      .catch((err: Error) => {
        setTriageDetails((prev) => ({
          ...prev,
          [symbol]: { status: "error", message: err.message },
        }));
      });
  }

  useEffect(() => {
    if (!selectedSymbol) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelectedSymbol(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedSymbol]);

  useEffect(() => {
    if (!selectedSymbol) return;
    const onDocMouseDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (drawerRef.current && drawerRef.current.contains(target)) return;
      const tableEl = document.querySelector(`.${styles.tableScroll}`);
      if (tableEl && tableEl.contains(target)) return;
      setSelectedSymbol(null);
    };
    document.addEventListener("mousedown", onDocMouseDown);
    return () => document.removeEventListener("mousedown", onDocMouseDown);
  }, [selectedSymbol]);

  return {
    selectedSymbol,
    setSelectedSymbol,
    triageDetails,
    drawerRef,
    handleSelectSymbol,
  };
}
