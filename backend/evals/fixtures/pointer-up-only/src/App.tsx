import { useState } from "react";
import { RowList } from "./RowList";

export function App() {
  const [rows, setRows] = useState([
    { id: 1, label: "Invoice 1041" },
    { id: 2, label: "Invoice 1042" },
  ]);
  return (
    <main>
      <h1>Orders</h1>
      <RowList rows={rows} onRemove={(id) => setRows(rows.filter((r) => r.id !== id))} />
    </main>
  );
}
