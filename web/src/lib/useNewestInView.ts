"use client";

import { useEffect, useRef } from "react";

/** Keeps the newest message of a chat in view. Returns a ref for the box that
 *  scrolls. It moves that box only, never the page: `scrollIntoView` on the
 *  last message scrolls every ancestor, and on a phone, where the page itself
 *  scrolls, it threw the visitor down to the chat as soon as it loaded.
 *
 *  `changed` is anything that moves the end: a new message, or the composer
 *  under the thread appearing and making the box shorter. */
export function useNewestInView<T extends HTMLElement>(changed: unknown) {
  const box = useRef<T>(null);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [changed]);
  return box;
}
