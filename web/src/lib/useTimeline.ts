"use client";

import { useEffect, useRef, useState } from "react";
import { api, type TimelineEvent } from "./api";

/** The live timeline. The log lives in the database, so after a dropped or
 *  closed connection the page asks for everything after the last event it saw:
 *  nothing is missed and nothing is shown twice (spec 003, 3.2 cases 3 and 4). */
export function useTimeline(on: boolean) {
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const [expired, setExpired] = useState(false);
  const last = useRef(0);

  useEffect(() => {
    if (!on) return;
    let source: EventSource | null = null;
    let retry = 0;
    let stopped = false;

    const close = () => {
      source?.close();
      source = null;
    };
    const open = () => {
      if (stopped || source || document.hidden) return;
      source = new EventSource(`/api/timeline/stream?after=${last.current}`);
      source.onmessage = (message) => {
        const event = JSON.parse(message.data) as TimelineEvent;
        if (event.id <= last.current) return;
        last.current = event.id;
        setEvents((seen) => [...seen, event]);
      };
      source.onerror = () => {
        // The stream ended or dropped. Reopen it ourselves, from the last
        // event seen, unless the sandbox itself has ended.
        close();
        api
          .me()
          .then(() => {
            retry = window.setTimeout(open, 1000);
          })
          .catch((error) => {
            if (error.status === 401) {
              stopped = true;
              setExpired(true);
            } else {
              retry = window.setTimeout(open, 3000);
            }
          });
      };
    };
    // A hidden tab holds no connection open.
    const visibility = () => (document.hidden ? close() : open());

    open();
    document.addEventListener("visibilitychange", visibility);
    return () => {
      stopped = true;
      window.clearTimeout(retry);
      document.removeEventListener("visibilitychange", visibility);
      close();
    };
  }, [on]);

  return { events, expired };
}

/** Runs `load` shortly after `signal` last changed, so a burst of events
 *  causes one reload, not one each. */
export function useReloadOn(signal: unknown, load: () => void, on = true) {
  const latest = useRef(load);
  useEffect(() => {
    latest.current = load;
  });
  useEffect(() => {
    if (!on) return;
    const timer = window.setTimeout(() => latest.current(), 150);
    return () => window.clearTimeout(timer);
  }, [signal, on]);
}
