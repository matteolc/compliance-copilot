import { useState } from "react";
import { Spinner } from "./Spinner";

export function ExportButton({ onRequest }: { onRequest: () => Promise<void> }) {
  const [requesting, setRequesting] = useState(false);

  return (
    <button
      type="button"
      disabled={requesting}
      onClick={async () => {
        setRequesting(true);
        await onRequest();
        setRequesting(false);
      }}
    >
      {requesting ? <Spinner size="sm" /> : "Request export"}
    </button>
  );
}
