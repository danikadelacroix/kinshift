"use client";

import { useEffect, useState } from "react";
import { ApiError, api, type Me, type Person } from "./api";

/** The people of a sandbox in the groups a list shows them in. */
export function grouped(people: Person[] | null) {
  const of = (role: string) => people?.filter((person) => person.role === role) ?? [];
  return [
    ["Caregivers", of("caregiver")],
    ["Families", of("family")],
    ["New families", of("enquirer")],
  ] as const;
}

export type Stage = "checking" | "none" | "starting" | "live";

/** The visitor's sandbox: whether there is one, its agency and clock, and the
 *  people in it. Both the sandbox screen and the owner's console start here. */
export function useSandbox() {
  const [stage, setStage] = useState<Stage>("checking");
  const [problem, setProblem] = useState<string | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [people, setPeople] = useState<Person[] | null>(null);
  const live = stage === "live";

  // Caregivers and families are there from the start. New families arrive
  // while the page is open, so a screen calls this again when one may have.
  const reloadPeople = () =>
    Promise.all([api.people("caregiver"), api.people("family"), api.people("enquirer")])
      .then(([caregivers, families, enquirers]) => setPeople([...caregivers, ...families, ...enquirers]))
      .catch(() => {});

  const enter = (found: Me) => {
    setMe(found);
    setStage("live");
    void reloadPeople();
  };

  useEffect(() => {
    api.me().then(enter, (error: ApiError) => {
      setStage("none");
      if (error.status !== 401) setProblem(error.message);
    });
  }, []);

  // The sandbox clock is the API's; keep it fresh while the tab is open.
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => api.me().then(setMe).catch(() => {}), 5000);
    return () => window.clearInterval(timer);
  }, [live]);

  async function start() {
    setStage("starting");
    setProblem(null);
    try {
      await api.startSandbox();
      enter(await api.me());
    } catch (error) {
      setProblem((error as ApiError).message);
      setStage("none");
    }
  }

  return { stage, live, me, people, reloadPeople, problem, start };
}
