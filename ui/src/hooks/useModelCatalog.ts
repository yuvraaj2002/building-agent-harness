import { useEffect, useState } from "react";
import { getModelCatalog } from "../api/client";
import { STATIC_MODEL_CATALOG, type ModelCatalog } from "../config";

export function useModelCatalog(): ModelCatalog {
  const [catalog, setCatalog] = useState(STATIC_MODEL_CATALOG);
  useEffect(() => {
    const controller = new AbortController();
    getModelCatalog(controller.signal).then(
      result => { if (!controller.signal.aborted) setCatalog(result); },
      () => { /* Keep the static catalog when discovery is offline. */ },
    );
    return () => controller.abort();
  }, []);
  return catalog;
}
