"use client";

import { useEffect } from "react";
import { useNodesInitialized, useReactFlow } from "@xyflow/react";

// Place inside <ReactFlow>. It zooms and centres the diagram so every box is visible, and does it AGAIN whenever the
// boxes have just been measured or the panel (the element in `containerRef`) changed size: a window resize,
// browser zoom, a layout shift. Fitting only once at the start can happen while the panel is still the wrong size,
// which leaves the boxes off-screen.
export default function AutoFit({ containerRef, padding = 0.12 }) {
  const { fitView } = useReactFlow();
  const measured = useNodesInitialized();

  // the boxes were just measured (or re-measured)
  useEffect(() => {
    if (!measured) return undefined;
    const timer = setTimeout(() => fitView({ padding, duration: 0 }), 30);
    return () => clearTimeout(timer);
  }, [measured, fitView, padding]);

  // the panel changed size
  useEffect(() => {
    const element = containerRef && containerRef.current;
    if (!element || typeof ResizeObserver === "undefined") return undefined;
    let timer;
    const observer = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(() => fitView({ padding, duration: 0 }), 60);
    });
    observer.observe(element);
    return () => { clearTimeout(timer); observer.disconnect(); };
  }, [containerRef, fitView, padding]);

  return null;
}
