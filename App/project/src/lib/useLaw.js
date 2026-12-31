import { useEffect, useState } from "react";
import corpus from "../data/corpus.json";
import updates from "../data/updates.json";
import { apiFetch } from "./api";

/*
 * The server keeps the law current by itself, so what it says now beats what was
 * true when this site was built. The built-in copy fills the page until the
 * server answers, and stands in if it never does.
 */
const BUILT_IN = { ...corpus, changes: updates, checked: null, newsChecked: null };
let request = null;

const load = () => {
  request ??= apiFetch("/changes").catch(() => {
    request = null;
    return null;
  });
  return request;
};

export const useLaw = () => {
  const [law, setLaw] = useState(BUILT_IN);
  useEffect(() => {
    let current = true;
    load().then((live) => {
      if (current && live?.changes?.length) setLaw({ ...BUILT_IN, ...live });
    });
    return () => {
      current = false;
    };
  }, []);
  return law;
};
